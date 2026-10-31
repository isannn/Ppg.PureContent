"""Map-reduce summarization pipeline for cataloged items (FR-005).

Sections of transcript chunks -> per-section summaries -> item summary.
Resume: sections already present in `summaries` are not recomputed.
"""

from __future__ import annotations

import logging
import re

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
