"""FR-030: Supadata subtitle fallback — response parsing and fetch_subs wiring."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from purecontent.config import Config
from purecontent.extract.chunker import Cue
from purecontent.extract import subtitles as subs
from purecontent.extract.subtitles import (
    SubtitleError,
    Track,
    fetch_subs,
    fetch_supadata,
)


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


def _supadata_response(segments, lang="en"):
    body = json.dumps({"lang": lang, "content": segments}).encode()
    resp = MagicMock()
    resp.read.return_value = body
    resp.__enter__ = lambda s: s
    resp.__exit__ = MagicMock(return_value=False)
    return resp


# --- parsing (AC-1) ----------------------------------------------------------


def test_fetch_supadata_parses_segments(monkeypatch) -> None:
    resp = _supadata_response(
        [
            {"text": "hello world", "offset": 1000, "duration": 2000},
            {"text": "second part", "offset": 3000, "duration": 1500},
        ]
    )
    monkeypatch.setattr(
        subs.urllib.request, "urlopen", lambda *a, **k: resp
    )
    cues, track = fetch_supadata("https://youtu.be/x", "k", "https://api.test/t")
    assert cues == [
        Cue(1000, 3000, "hello world"),
        Cue(3000, 4500, "second part"),
    ]
    assert track.origin == "supadata" and track.lang == "en"


def test_fetch_supadata_empty(monkeypatch) -> None:
    resp = _supadata_response([])
    monkeypatch.setattr(subs.urllib.request, "urlopen", lambda *a, **k: resp)
    assert fetch_supadata("https://youtu.be/x", "k", "https://api.test/t") is None


def test_fetch_supadata_error(monkeypatch) -> None:
    def boom(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(subs.urllib.request, "urlopen", boom)
    assert fetch_supadata("https://youtu.be/x", "k", "https://api.test/t") is None


# --- fallback wiring (AC-2/AC-3) ---------------------------------------------


def test_fetch_subs_falls_back_to_supadata(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        subs, "get_video_info",
        lambda *a, **k: (_ for _ in ()).throw(SubtitleError("HTTP Error 429")),
    )
    monkeypatch.setattr(
        subs, "fetch_supadata",
        lambda *a, **k: ([Cue(0, 1000, "x")], Track("supadata", "en", "", "json")),
    )
    cfg = _config(media_dir=tmp_path, supadata_key="k")
    cues, track = fetch_subs("https://youtu.be/x", None, cfg)
    assert track.origin == "supadata" and cues == [Cue(0, 1000, "x")]


def test_fetch_subs_supadata_miss_reraises(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        subs, "get_video_info",
        lambda *a, **k: (_ for _ in ()).throw(SubtitleError("HTTP Error 429")),
    )
    monkeypatch.setattr(subs, "fetch_supadata", lambda *a, **k: None)
    cfg = _config(media_dir=tmp_path, supadata_key="k")
    with pytest.raises(SubtitleError, match="429"):
        fetch_subs("https://youtu.be/x", None, cfg)


def test_fetch_subs_no_key_no_fallback(monkeypatch, tmp_path) -> None:
    calls = []
    monkeypatch.setattr(
        subs, "get_video_info",
        lambda *a, **k: (_ for _ in ()).throw(SubtitleError("HTTP Error 429")),
    )
    monkeypatch.setattr(
        subs, "fetch_supadata", lambda *a, **k: calls.append(1) or None
    )
    with pytest.raises(SubtitleError, match="429"):
        fetch_subs("https://youtu.be/x", None, _config(media_dir=tmp_path))
    assert calls == []


# --- CDN ban marker (short-circuit) ------------------------------------------


def test_429_marks_cdn_ban(monkeypatch, tmp_path) -> None:
    cfg = _config(media_dir=tmp_path, supadata_key="k")
    monkeypatch.setattr(
        subs, "get_video_info",
        lambda *a, **k: (_ for _ in ()).throw(SubtitleError("HTTP Error 429")),
    )
    monkeypatch.setattr(subs, "fetch_supadata", lambda *a, **k: None)
    with pytest.raises(SubtitleError):
        fetch_subs("https://youtu.be/x", None, cfg)
    assert (tmp_path / "yt_cdn_ban.json").exists()
    assert subs._cdn_ban_active(cfg)


def test_active_ban_skips_track_download(monkeypatch, tmp_path) -> None:
    # Ban short-circuits the track *download* only: metadata + track pick
    # still run — the picked timedtext URL feeds the CF-worker path (FR-031).
    cfg = _config(media_dir=tmp_path, supadata_key="k")
    subs._mark_cdn_ban(cfg)
    track = Track("auto", "en", "https://tt/t", "vtt")
    monkeypatch.setattr(subs, "get_video_info", lambda *a, **k: {"id": "x"})
    monkeypatch.setattr(subs, "pick_track", lambda info: track)
    monkeypatch.setattr(
        subs, "fetch_track_text",
        lambda *a, **k: pytest.fail("download must not be attempted"),
    )
    monkeypatch.setattr(
        subs, "fetch_supadata",
        lambda *a, **k: ([Cue(0, 500, "s")], Track("supadata", "en", "", "json")),
    )
    cues, track = fetch_subs("https://youtu.be/x", None, cfg)
    assert track.origin == "supadata"


def test_active_ban_no_track_returns_none(monkeypatch, tmp_path) -> None:
    # Active ban + video without ru/en subs -> whisper path, like normal.
    cfg = _config(media_dir=tmp_path)
    subs._mark_cdn_ban(cfg)
    monkeypatch.setattr(subs, "get_video_info", lambda *a, **k: {"id": "x"})
    monkeypatch.setattr(subs, "pick_track", lambda info: None)
    assert fetch_subs("https://youtu.be/x", None, cfg) is None


def test_active_ban_no_fallbacks_fails_fast(monkeypatch, tmp_path) -> None:
    cfg = _config(media_dir=tmp_path)
    subs._mark_cdn_ban(cfg)
    track = Track("auto", "en", "https://tt/t", "vtt")
    monkeypatch.setattr(subs, "get_video_info", lambda *a, **k: {"id": "x"})
    monkeypatch.setattr(subs, "pick_track", lambda info: track)
    monkeypatch.setattr(
        subs, "fetch_track_text",
        lambda *a, **k: pytest.fail("download must not be attempted"),
    )
    with pytest.raises(SubtitleError, match="CDN banned"):
        fetch_subs("https://youtu.be/x", None, cfg)


def test_expired_ban_allows_youtube(monkeypatch, tmp_path) -> None:
    import json, time
    cfg = _config(media_dir=tmp_path)
    (tmp_path / "yt_cdn_ban.json").write_text(
        json.dumps({"until": time.time() - 10})
    )
    monkeypatch.setattr(
        subs, "get_video_info", lambda *a, **k: {"id": "x"}
    )
    monkeypatch.setattr(subs, "pick_track", lambda info: None)
    assert fetch_subs("https://youtu.be/x", None, cfg) is None
