"""Map-reduce summarization pipeline for cataloged items (FR-005).

Sections of transcript chunks -> per-section summaries -> item summary.
Resume: sections already present in `summaries` are not recomputed.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from .. import db
from ..config import Config
from .llm import SummarizeError, chat_complete

log = logging.getLogger(__name__)

SECTION_CHARS = 12000  # max chars of chunk text per section window

_MUSIC_RE = re.compile(r"\[(music|музыка|аплодисменты|applause)\]", re.I)
_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_WS_RE = re.compile(r"\s+")
_HYPHEN_RE = re.compile(r"(\w)-\s*\n\s*(\w)")

SECTION_SYSTEM = (
    "Ты конспектируешь секцию лекции/видео. Выдай плотный конспект "
    "тезисами: ключевые мысли, термины, имена, числа. Без вступлений "
    "и воды. Язык ответа: {lang}."
)
SECTION_USER = "Секция транскрипта:\n\n{text}"

ITEM_SYSTEM = (
    "Ты делаешь итоговую выжимку видео по конспектам его секций. "
    "Структура ответа: заголовок, 5-10 главных тезисов, ключевые "
    "термины, вывод. Язык ответа: {lang}."
)
ITEM_USER = "Конспекты секций:\n\n{text}"


def clean_text(text: str) -> str:
    """Strip transcript artifacts before prompting (FT-4).

    Idempotent on clean text: removes [music]-style markers, leftover
    tags, de-hyphenates line breaks, collapses whitespace.
    """
    text = _TAG_RE.sub(" ", text)
    text = _MUSIC_RE.sub(" ", text)
    text = text.replace("♪", " ")
    text = _HYPHEN_RE.sub(r"\1\2", text)
    return _WS_RE.sub(" ", text).strip()


def section_chunks(texts: list[str], max_chars: int = SECTION_CHARS) -> list[str]:
    """Greedily group consecutive cleaned chunk texts into sections."""
    sections: list[str] = []
    current: list[str] = []
    chars = 0
    for text in texts:
        body = clean_text(text)
        if not body:
            continue
        add = len(body) + (1 if current else 0)
        if current and chars + add > max_chars:
            sections.append(" ".join(current))
            current, chars = [], 0
            add = len(body)
        current.append(body)
        chars += add
    if current:
        sections.append(" ".join(current))
    return sections


def missing_seqs(n_sections: int, existing: set[int]) -> list[int]:
    """Section seqs not yet summarized — the resume diff (FT-2)."""
    return [seq for seq in range(n_sections) if seq not in existing]


def section_prompt(section_text: str, lang: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SECTION_SYSTEM.format(lang=lang)},
        {"role": "user", "content": SECTION_USER.format(text=section_text)},
    ]


def item_prompt(sections_text: str, lang: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": ITEM_SYSTEM.format(lang=lang)},
        {"role": "user", "content": ITEM_USER.format(text=sections_text)},
    ]


def prompt_text(messages: list[dict[str, str]]) -> str:
    """Prompt payload persisted in summaries.prompt for reproducibility."""
    return "\n\n".join(f"[{m['role']}] {m['content']}" for m in messages)


# --- orchestration ----------------------------------------------------------


@dataclass(frozen=True)
class SummaryResult:
    item_id: int
    outcome: str  # ok | failed
    sections: int = 0
    error: str | None = None


def summarize_item(
    conn, item: dict[str, Any], config: Config, force: bool = False
) -> SummaryResult:
    """Summarize one item via map-reduce; never raises (per-item failure)."""
    item_id = item["id"]
    lang = item.get("lang") or "ru"
    model = config.llm_model
    try:
        if force:
            db.delete_item_summaries(conn, item_id)
        chunks = db.get_content_chunks(
            conn, item_id, db._CHUNK_KIND_FOR[item["kind"]]
        )
        sections = section_chunks([c["text"] for c in chunks])
        if not sections:
            raise SummarizeError("no transcript text to summarize")
        done_seqs = db.existing_section_seqs(conn, item_id)
        todo = missing_seqs(len(sections), done_seqs)
        log.info(
            "item %s: %d sections, %d to summarize (resume)",
            item_id, len(sections), len(todo),
        )
        for seq in todo:
            msgs = section_prompt(sections[seq], lang)
            text = chat_complete(
                config.llm_base_url, config.llm_api_key, model, msgs
            )
            db.insert_summary(
                conn, item_id, "section", seq, model, prompt_text(msgs), text
            )
            log.info("item %s: section %d/%d done", item_id, seq + 1, len(sections))
        item_msgs = item_prompt(
            "\n\n".join(db.get_section_texts(conn, item_id)), lang
        )
        item_text = chat_complete(
            config.llm_base_url, config.llm_api_key, model, item_msgs
        )
        db.insert_summary(
            conn, item_id, "item", 0, model, prompt_text(item_msgs), item_text
        )
        db.mark_item_summarized(
            conn, item_id,
            {"summary": {"model": model, "sections": len(sections)}},
        )
        log.info("item %s: summarized (%d sections)", item_id, len(sections))
        return SummaryResult(item_id, "ok", len(sections))
    except Exception as exc:
        db.patch_item_meta(conn, item_id, {"summary": {"error": str(exc)}})
        return SummaryResult(item_id, "failed", error=str(exc))


def run_summarize(
    conn,
    config: Config,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
    kind: str = "video",
) -> dict[str, int]:
    """Summarize all eligible items; returns run stats."""
    if not config.llm_model:
        raise SummarizeError("LLM_MODEL is not set — configure it in .env")
    items = db.items_for_summarize(
        conn, item_id, source_id, limit, force, kind=kind,
        auto_process=config.auto_process,
    )
    stats = {"items_done": 0, "items_failed": 0, "sections_total": 0}
    if not items:
        log.info("no items eligible for summarization")
        return stats
    for item in items:
        log.info("summarize item %s: %s", item["id"], item.get("title"))
        result = summarize_item(conn, item, config, force)
        if result.outcome == "failed":
            stats["items_failed"] += 1
            log.error("item %s failed: %s", item["id"], result.error)
            print(f"{item['id']}\tfailed\t{result.error}")
            continue
        stats["items_done"] += 1
        stats["sections_total"] += result.sections
        print(f"{result.item_id}\tok\tsections={result.sections}")
    return stats
