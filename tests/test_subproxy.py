"""FR-031: CF-worker subtitle proxy — parsing, ordering, ban-path wiring."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from purecontent.config import Config
from purecontent.extract.chunker import Cue
from purecontent.extract import subtitles as subs
from purecontent.extract.subtitles import (
    SubtitleError,
    Track,
    fetch_subproxy,
    fetch_subs,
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


_VTT = (
    "WEBVTT\n\n"
    "00:00:01.000 --> 00:00:03.000\nhello\n\n"
    "00:00:03.000 --> 00:00:05.000\nworld\n"
)


# --- fetch_subproxy (AC-1) ---------------------------------------------------


def test_fetch_subproxy_parses_track(monkeypatch) -> None:
    monkeypatch.setattr(subs, "_subproxy_get", lambda *a, **k: _VTT)
    track = Track("manual", "en", "https://www.youtube.com/api/timedtext?v=x", "vtt")
    cues, out = fetch_subproxy(track, "https://w.test")
    assert cues == [Cue(1000, 3000, "hello"), Cue(3000, 5000, "world")]
    assert out.via == "subproxy" and out.origin == "manual"


def test_fetch_subproxy_encodes_url(monkeypatch) -> None:
    seen = []
    def grab(url, proxy=None):
        seen.append(url)
        return _VTT
    monkeypatch.setattr(subs, "_subproxy_get", grab)
    track = Track("auto", "en", "https://www.youtube.com/api/timedtext?v=a&fmt=vtt", "vtt")
    fetch_subproxy(track, "https://w.test")
    assert seen[0].startswith("https://w.test?u=")
    assert "timedtext" in seen[0] and "&" not in seen[0].split("?u=", 1)[1]


def test_fetch_subproxy_auto_dedups(monkeypatch) -> None:
    dup_vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:02.000\nsame line\n\n"
        "00:00:01.500 --> 00:00:03.000\nsame line\n"
    )
    monkeypatch.setattr(subs, "_subproxy_get", lambda *a, **k: dup_vtt)
    track = Track("auto", "en", "https://tt", "vtt")
    cues, _ = fetch_subproxy(track, "https://w.test")
    assert len(cues) == 1 and cues[0].text == "same line"


def test_fetch_subproxy_error_returns_none(monkeypatch) -> None:
    monkeypatch.setattr(subs, "_subproxy_get", lambda *a, **k: None)
    assert fetch_subproxy(Track("auto", "en", "u", "vtt"), "https://w.test") is None


def test_subproxy_get_passes_proxy(monkeypatch) -> None:
    cmds = []
    class R:
        returncode = 0
        stdout = b"body"
        stderr = b""
    def run(cmd, **k):
        cmds.append(cmd)
        return R()
    monkeypatch.setattr(subs.subprocess, "run", run)
    out = subs._subproxy_get("https://w.test/?u=x", "socks5://127.0.0.1:12334")
    assert out == "body"
    assert cmds[0][0] == "curl.exe"
    i = cmds[0].index("--socks5-hostname")
    assert cmds[0][i + 1] == "127.0.0.1:12334"


def test_subproxy_get_no_proxy(monkeypatch) -> None:
    cmds = []
    class R:
        returncode = 0
        stdout = b"body"
        stderr = b""
    monkeypatch.setattr(
        subs.subprocess, "run", lambda cmd, **k: cmds.append(cmd) or R()
    )
    subs._subproxy_get("https://w.test/?u=x", None)
    assert "--socks5-hostname" not in cmds[0]


# --- ordering in fetch_subs (AC-2) -------------------------------------------


def test_429_goes_to_subproxy_before_supadata(monkeypatch) -> None:
    # timedtext 429 after successful pick -> worker first, supadata untouched.
    track = Track("auto", "en", "https://tt", "vtt")
    monkeypatch.setattr(subs, "get_video_info", lambda *a, **k: {"id": "x"})
    monkeypatch.setattr(subs, "pick_track", lambda info: track)
    monkeypatch.setattr(
        subs, "fetch_track_text",
        lambda *a, **k: (_ for _ in ()).throw(SubtitleError("HTTP Error 429")),
    )
    called = []
    monkeypatch.setattr(
        subs, "fetch_subproxy",
        lambda t, base, proxy=None: called.append("worker")
        or ([Cue(0, 500, "w")], Track("auto", "en", "u", "vtt", via="subproxy")),
    )
    monkeypatch.setattr(
        subs, "fetch_supadata",
        lambda *a, **k: called.append("supadata") or None,
    )
    cfg = _config(subproxy_url="https://w.test", supadata_key="k")
    cues, out = fetch_subs("https://youtu.be/x", None, cfg)
    assert called == ["worker"] and out.via == "subproxy"


def test_subproxy_miss_falls_to_supadata(monkeypatch) -> None:
    track = Track("auto", "en", "https://tt", "vtt")
    monkeypatch.setattr(subs, "get_video_info", lambda *a, **k: {"id": "x"})
    monkeypatch.setattr(subs, "pick_track", lambda info: track)
    monkeypatch.setattr(
        subs, "fetch_track_text",
        lambda *a, **k: (_ for _ in ()).throw(SubtitleError("HTTP Error 429")),
    )
    monkeypatch.setattr(subs, "fetch_subproxy", lambda *a, **k: None)
    monkeypatch.setattr(
        subs, "fetch_supadata",
        lambda *a, **k: ([Cue(0, 500, "s")], Track("supadata", "en", "", "json")),
    )
    cfg = _config(subproxy_url="https://w.test", supadata_key="k")
    cues, out = fetch_subs("https://youtu.be/x", None, cfg)
    assert out.origin == "supadata"


# --- active ban uses the worker (AC-3) ---------------------------------------


def test_active_ban_uses_subproxy_url(monkeypatch, tmp_path) -> None:
    cfg = _config(media_dir=tmp_path, subproxy_url="https://w.test")
    subs._mark_cdn_ban(cfg)
    track = Track("auto", "en", "https://tt", "vtt")
    monkeypatch.setattr(subs, "get_video_info", lambda *a, **k: {"id": "x"})
    monkeypatch.setattr(subs, "pick_track", lambda info: track)
    monkeypatch.setattr(
        subs, "fetch_track_text",
        lambda *a, **k: pytest.fail("download must not be attempted"),
    )
    monkeypatch.setattr(
        subs, "fetch_subproxy",
        lambda t, base, proxy=None: ([Cue(0, 500, "w")], Track("auto", "en", "u", "vtt", via="subproxy")),
    )
    cues, out = fetch_subs("https://youtu.be/x", None, cfg)
    assert out.via == "subproxy"
