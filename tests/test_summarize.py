from __future__ import annotations

import json
import urllib.error

import pytest

from purecontent.summarize import llm, summarize
from purecontent.summarize.llm import SummarizeError, chat_complete
from purecontent.summarize.summarize import (
    clean_text,
    item_prompt,
    missing_seqs,
    prompt_text,
    section_chunks,
    section_prompt,
)


# --- clean_text ------------------------------------------------------------


def test_clean_text_music_and_tags() -> None:
    assert clean_text("hello <c>world</c> [Music] ♪ bye") == "hello world bye"


def test_clean_text_hyphenation() -> None:
    assert clean_text("транс-\nформер") == "трансформер"
    assert clean_text("multi-\n  word") == "multiword"


def test_clean_text_whitespace() -> None:
    assert clean_text("a   lot\n\t of   space") == "a lot of space"


def test_clean_text_idempotent() -> None:
    clean = "просто чистый текст без мусора"
    assert clean_text(clean) == clean


# --- section_chunks --------------------------------------------------------


def test_section_chunks_windows() -> None:
    texts = ["x" * 100] * 30  # 3000 chars total
    sections = section_chunks(texts, max_chars=1000)
    assert len(sections) == 4  # 9+9+9+3 chunks (100 chars + 1 space)
    assert all(len(s) <= 1100 for s in sections)


def test_section_chunks_oversized_single() -> None:
    sections = section_chunks(["x" * 5000], max_chars=100)
    assert len(sections) == 1


def test_section_chunks_cleans_and_skips_empty() -> None:
    sections = section_chunks(["  ♪  ", "real text"], max_chars=5000)
    assert sections == ["real text"]


def test_section_chunks_empty() -> None:
    assert section_chunks([]) == []


# --- missing_seqs ----------------------------------------------------------


def test_missing_seqs_resume() -> None:
    assert missing_seqs(5, {0, 1, 3}) == [2, 4]
    assert missing_seqs(3, {0, 1, 2}) == []
    assert missing_seqs(2, set()) == [0, 1]


# --- prompts ---------------------------------------------------------------


def test_section_prompt_lang() -> None:
    msgs = section_prompt("text body", "ru")
    assert msgs[0]["role"] == "system" and "ru" in msgs[0]["content"]
    assert msgs[1]["role"] == "user" and "text body" in msgs[1]["content"]


def test_item_prompt() -> None:
    msgs = item_prompt("section summaries", "en")
    assert "en" in msgs[0]["content"]
    assert "section summaries" in msgs[1]["content"]


def test_prompt_text_full() -> None:
    msgs = section_prompt("body", "ru")
    rendered = prompt_text(msgs)
    assert "[system]" in rendered and "[user]" in rendered
    assert "body" in rendered


# --- chat_complete (urllib mocked) -----------------------------------------


class FakeResp:
    def __init__(self, data: dict) -> None:
        self._data = json.dumps(data).encode()

    def __enter__(self) -> "FakeResp":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._data


def _ok_payload(text: str = "summary") -> dict:
    return {"choices": [{"message": {"content": text}}]}


def test_chat_complete_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode())
        return FakeResp(_ok_payload("the answer"))

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    out = chat_complete("http://x/v1/", "k", "m", [{"role": "user", "content": "hi"}])
    assert out == "the answer"
    assert captured["url"] == "http://x/v1/chat/completions"
    assert captured["body"]["model"] == "m"


def test_chat_complete_no_model() -> None:
    with pytest.raises(SummarizeError, match="LLM_MODEL"):
        chat_complete("http://x", None, "", [])


def test_chat_complete_4xx_no_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def fail(req, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, None)

    monkeypatch.setattr(llm.urllib.request, "urlopen", fail)
    with pytest.raises(SummarizeError, match="HTTP 400"):
        chat_complete("http://x", None, "m", [])
    assert len(calls) == 1


def test_chat_complete_5xx_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def flaky(req, timeout=None):
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.HTTPError(req.full_url, 500, "err", {}, None)
        return FakeResp(_ok_payload("ok"))

    monkeypatch.setattr(llm.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None)
    assert chat_complete("http://x", None, "m", []) == "ok"
    assert len(calls) == 2


def test_chat_complete_url_error_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def down(req, timeout=None):
        calls.append(1)
        raise urllib.error.URLError("conn refused")

    monkeypatch.setattr(llm.urllib.request, "urlopen", down)
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None)
    with pytest.raises(SummarizeError, match="request failed"):
        chat_complete("http://x", None, "m", [])
    assert len(calls) == 1 + llm.MAX_RETRIES


def test_chat_complete_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    delays = []
    calls = []

    def down(req, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 502, "err", {}, None)

    monkeypatch.setattr(llm.urllib.request, "urlopen", down)
    monkeypatch.setattr(llm.time, "sleep", delays.append)
    with pytest.raises(SummarizeError, match="HTTP 502"):
        chat_complete("http://x", None, "m", [])
    assert delays == [llm.RETRY_DELAY_SEC * i for i in (1, 2, 3)]


# --- CLI parser (task-15) --------------------------------------------------


def test_parser_summarize() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(
        ["summarize", "--source", "2", "--limit", "3", "--force"]
    )
    assert args.command == "summarize"
    assert args.source_id == 2 and args.limit == 3 and args.force


def test_parser_summarize_item() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(["summarize", "--item", "5"])
    assert args.item_id == 5 and not args.force
