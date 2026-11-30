"""FR-033: ASR-ahead-of-Supadata ordering in extract_item."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from purecontent.config import Config
from purecontent.extract.chunker import Cue
from purecontent.extract import transcripts as tr
from purecontent.extract.subtitles import SubtitleError, Track


def _config(**kw) -> Config:
    base = dict(
        pg_conn=None,
        pc_proxy=None,
        media_dir=Path("media"),
        ollama_url="",
        llm_model=None,
        llm_base_url="",
        llm_api_key=None,
        log_level="INFO",
        transcriber_cmd=None,
        transcriber_timeout_sec=10,
        ffmpeg_bin="ffmpeg",
        subscope_conn=None,
        ocr_cmd=None,
        ocr_timeout_sec=120,
        yt_min_interval=0.0,
        yt_max_retries=3,
        yt_backoff_sec=30.0,
        yt_retry_after_hours=1.0,
        subscope_media_dir=None,
    )
    base.update(kw)
    return Config(**base)


def _item() -> dict:
    return {"id": 42, "ext_id": "x", "meta": {}}


def _stub_db(monkeypatch, chunks=3):
    monkeypatch.setattr(tr.db, "set_item_extracting", lambda *a, **k: None)
    monkeypatch.setattr(
        tr.db, "replace_transcript_chunks", lambda *a, **k: chunks
    )
    monkeypatch.setattr(
        tr.db, "fail_item",
        lambda *a, **k: pytest.fail("item must not fail"),
    )


def _raise_429(*a, **k):
    raise SubtitleError("HTTP Error 429: Too Many Requests")


def test_subs_fail_goes_to_asr_not_supadata(monkeypatch, tmp_path) -> None:
    cfg = _config(
        media_dir=tmp_path, transcriber_cmd="tc", supadata_key="k"
    )
    _stub_db(monkeypatch)
    monkeypatch.setattr(tr, "fetch_subs", _raise_429)
    monkeypatch.setattr(
        tr, "_transcriber_path",
        lambda item, config: (
            [Cue(0, 500, "x"), Cue(500, 900, "y"), Cue(900, 1500, "z")],
            "whisper", "ru", 0.9,
        ),
    )
    supadata_calls = []
    monkeypatch.setattr(
        tr, "fetch_supadata", lambda *a, **k: supadata_calls.append(1)
    )
    res = tr.extract_item(MagicMock(), _item(), cfg)
    assert res.outcome == "ok" and res.origin == "whisper"
    assert supadata_calls == []  # quota untouched


def test_asr_fail_then_supadata(monkeypatch, tmp_path) -> None:
    cfg = _config(
        media_dir=tmp_path, transcriber_cmd="tc", supadata_key="k"
    )
    _stub_db(monkeypatch)
    monkeypatch.setattr(tr, "fetch_subs", _raise_429)
    monkeypatch.setattr(
        tr, "_transcriber_path",
        lambda *a, **k: (_ for _ in ()).throw(
            tr.ExtractError("transcriber died")
        ),
    )
    monkeypatch.setattr(
        tr, "fetch_supadata",
        lambda *a, **k: (
            [Cue(0, 500, "s")], Track("supadata", "en", "", "json")
        ),
    )
    res = tr.extract_item(MagicMock(), _item(), cfg)
    assert res.outcome == "ok" and res.origin == "supadata"


def test_no_asr_no_supadata_still_fails(monkeypatch, tmp_path) -> None:
    cfg = _config(media_dir=tmp_path)  # nothing configured
    monkeypatch.setattr(tr.db, "set_item_extracting", lambda *a, **k: None)
    monkeypatch.setattr(tr.db, "fail_item", lambda *a, **k: None)
    monkeypatch.setattr(tr, "fetch_subs", _raise_429)
    res = tr.extract_item(MagicMock(), _item(), cfg)
    assert res.outcome == "failed" and "429" in res.error


def test_fetch_subs_allow_supadata_false(monkeypatch, tmp_path) -> None:
    # quota not burned when the caller reserves Supadata as last resort
    from purecontent.extract import subtitles as subs

    cfg = _config(media_dir=tmp_path, supadata_key="k")
    track = Track("auto", "en", "https://tt", "vtt")
    monkeypatch.setattr(subs, "get_video_info", lambda *a, **k: {"id": "x"})
    monkeypatch.setattr(subs, "pick_track", lambda info: track)
    monkeypatch.setattr(subs, "fetch_track_text", _raise_429)
    called = []
    monkeypatch.setattr(
        subs, "fetch_supadata", lambda *a, **k: called.append(1) or None
    )
    with pytest.raises(SubtitleError):
        subs.fetch_subs("https://youtu.be/x", None, cfg, allow_supadata=False)
    assert called == []
