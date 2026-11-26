from __future__ import annotations

import pytest

from purecontent.cli import _is_watch_later_source, build_parser
from purecontent.ingest import drain
from purecontent.ingest.drain import (
    DrainError,
    build_edit_payload,
    is_absent_response,
    remove_video,
)


# --- payload / response helpers ---------------------------------------------


def test_build_edit_payload() -> None:
    p = build_edit_payload("vid42")
    assert p["playlistId"] == "WL"
    assert p["actions"] == [
        {"action": "ACTION_REMOVE_VIDEO_BY_VIDEO_ID", "removedVideoId": "vid42"}
    ]
    assert p["context"]["client"]["clientName"] == "WEB"


def test_is_absent_response() -> None:
    assert is_absent_response(400, '{"error":{"status":"FAILED_PRECONDITION"}}')
    assert is_absent_response(400, "Video not in playlist")
    assert not is_absent_response(400, "bad request")
    assert not is_absent_response(500, "FAILED_PRECONDITION")
    assert not is_absent_response(None, "")


# --- remove_video (faked ydl) -------------------------------------------------


class _Resp:
    def __init__(self, status: int = 200, body: bytes = b"") -> None:
        self.status = status
        self.reason = "reason"
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *a: object) -> None:
        return None


class _FakeYdl:
    def __init__(self, outcome) -> None:
        self.outcome = outcome

    def urlopen(self, req):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _http_error(status: int, body: bytes):
    from yt_dlp.networking import exceptions as net_exc

    resp = _Resp(status, body)
    return net_exc.HTTPError(resp)


def test_remove_video_ok() -> None:
    ydl = _FakeYdl(_Resp(200, b"{}"))
    assert remove_video(ydl, "vid1", "sid") == "removed"


def test_remove_video_already_absent() -> None:
    ydl = _FakeYdl(_http_error(400, b'{"status":"FAILED_PRECONDITION"}'))
    assert remove_video(ydl, "vid1", "sid") == "already_absent"


def test_remove_video_http_error() -> None:
    ydl = _FakeYdl(_http_error(500, b"boom"))
    with pytest.raises(DrainError, match="HTTP 500"):
        remove_video(ydl, "vid1", "sid")


def test_remove_video_transport_error() -> None:
    ydl = _FakeYdl(OSError("conn reset"))
    with pytest.raises(DrainError, match="edit_playlist failed"):
        remove_video(ydl, "vid1", "sid")


# --- run_drain (db + ytcookies + YoutubeDL mocked) -----------------------------


def _items(*ids: str) -> list[dict]:
    return [
        {"id": i + 1, "ext_id": e, "title": e, "status": "summarized",
         "meta": {}, "source_id": 9}
        for i, e in enumerate(ids)
    ]


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch):
    state = {"items": [], "patches": []}
    monkeypatch.setattr(drain.db, "items_for_drain",
                        lambda conn, *a, **kw: state["items"])
    monkeypatch.setattr(
        drain.db, "patch_item_meta",
        lambda conn, item_id, patch: state["patches"].append((item_id, patch)),
    )
    return state


def _config():
    from purecontent.config import Config
    from pathlib import Path

    return Config(
        pg_conn=None, pc_proxy=None, media_dir=Path("m"), ollama_url="",
        llm_model=None, llm_base_url="", llm_api_key=None, log_level="INFO",
        transcriber_cmd=None, transcriber_timeout_sec=0, ffmpeg_bin="ffmpeg",
        subscope_conn=None, ocr_cmd=None, ocr_timeout_sec=0,
        yt_min_interval=0, yt_max_retries=0, yt_backoff_sec=0,
        yt_retry_after_hours=0, subscope_media_dir=None,
        yt_cookies_file="x.txt",
    )


def test_run_drain_dry_lists(fake_db, capsys) -> None:
    fake_db["items"] = _items("v1", "v2")
    stats = drain.run_drain(None, _config(), dry=True)
    out = capsys.readouterr().out
    assert "v1" in out and "v2" in out
    assert stats["eligible"] == 2 and stats["removed"] == 0
    assert fake_db["patches"] == []


def test_run_drain_empty(fake_db) -> None:
    assert drain.run_drain(None, _config())["eligible"] == 0


def test_run_drain_removes(fake_db, monkeypatch) -> None:
    fake_db["items"] = _items("v1", "v2")
    monkeypatch.setattr(drain, "load_cookiejar", lambda cfg: object())
    monkeypatch.setattr(drain, "find_sapisid", lambda jar: "sid")
    monkeypatch.setattr(drain, "remove_video", lambda ydl, vid, sid: "removed")
    import yt_dlp

    class FakeYdl:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): return None

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYdl)
    stats = drain.run_drain(None, _config())
    assert stats == {"eligible": 2, "removed": 2, "already_absent": 0, "failed": 0}
    assert len(fake_db["patches"]) == 2
    assert fake_db["patches"][0][1]["playlist"]["removed"] is True


def test_run_drain_marks_already_absent(fake_db, monkeypatch) -> None:
    fake_db["items"] = _items("v1")
    monkeypatch.setattr(drain, "load_cookiejar", lambda cfg: object())
    monkeypatch.setattr(drain, "find_sapisid", lambda jar: "sid")
    monkeypatch.setattr(
        drain, "remove_video", lambda ydl, vid, sid: "already_absent")
    import yt_dlp
    monkeypatch.setattr(yt_dlp, "YoutubeDL", lambda *a, **k: _ctx())
    stats = drain.run_drain(None, _config())
    assert stats["already_absent"] == 1
    assert fake_db["patches"][0][1]["playlist"]["already_absent"] is True


def _ctx():
    class C:
        def __enter__(self): return self
        def __exit__(self, *a): return None
    return C()


def test_run_drain_per_item_failure(fake_db, monkeypatch) -> None:
    fake_db["items"] = _items("v1", "v2")
    monkeypatch.setattr(drain, "load_cookiejar", lambda cfg: object())
    monkeypatch.setattr(drain, "find_sapisid", lambda jar: "sid")
    seq = {"n": 0}

    def fake_remove(ydl, vid, sid):
        seq["n"] += 1
        if seq["n"] == 1:
            raise DrainError("HTTP 500")
        return "removed"

    monkeypatch.setattr(drain, "remove_video", fake_remove)
    import yt_dlp
    monkeypatch.setattr(yt_dlp, "YoutubeDL", lambda *a, **k: _ctx())
    stats = drain.run_drain(None, _config())
    assert stats["failed"] == 1 and stats["removed"] == 1
    playlists = [p[1]["playlist"] for p in fake_db["patches"]]
    assert any("error" in pl for pl in playlists)
    assert any(pl.get("removed") is True for pl in playlists)


def test_run_drain_no_sapisid(fake_db, monkeypatch) -> None:
    fake_db["items"] = _items("v1")
    monkeypatch.setattr(drain, "load_cookiejar", lambda cfg: object())
    monkeypatch.setattr(drain, "find_sapisid", lambda jar: None)
    with pytest.raises(DrainError, match="SAPISID"):
        drain.run_drain(None, _config())


# --- sources set / WL validation ---------------------------------------------


def test_is_watch_later_source() -> None:
    assert _is_watch_later_source(
        {"kind": "yt_playlist", "ref": "https://www.youtube.com/playlist?list=WL"})
    assert not _is_watch_later_source(
        {"kind": "yt_playlist", "ref": "https://www.youtube.com/playlist?list=PLx"})
    assert not _is_watch_later_source(
        {"kind": "yt_channel", "ref": "https://www.youtube.com/playlist?list=WL"})


def test_parser_drain() -> None:
    args = build_parser().parse_args(["drain", "--source", "3", "--limit", "5", "--dry"])
    assert args.command == "drain"
    assert args.source_id == 3 and args.limit == 5 and args.dry


def test_parser_sources_set_flags() -> None:
    args = build_parser().parse_args(["sources", "set", "3", "--drain", "on"])
    assert args.drain == "on" and args.frames is None
    args = build_parser().parse_args(
        ["sources", "set", "3", "--frames", "on", "--drain", "off"])
    assert args.frames == "on" and args.drain == "off"


def test_sources_set_requires_flag(monkeypatch) -> None:
    from purecontent import cli

    monkeypatch.setattr(cli.db, "get_source", lambda c, i: {"id": 1})
    with pytest.raises(RuntimeError, match="nothing to set"):
        cli._sources_set(None, 1, None, None)


def test_sources_set_drain_rejects_non_wl(monkeypatch) -> None:
    from purecontent import cli

    monkeypatch.setattr(
        cli.db, "get_source",
        lambda c, i: {"id": 1, "kind": "yt_playlist",
                      "ref": "https://www.youtube.com/playlist?list=PLx"})
    with pytest.raises(RuntimeError, match="Watch-Later"):
        cli._sources_set(None, 1, None, "on")


def test_sources_set_drain_ok(monkeypatch) -> None:
    from purecontent import cli

    monkeypatch.setattr(
        cli.db, "get_source",
        lambda c, i: {"id": 1, "kind": "yt_playlist",
                      "ref": "https://www.youtube.com/playlist?list=WL"})
    seen = {}
    monkeypatch.setattr(
        cli.db, "set_source_drain",
        lambda c, i, on: seen.update(id=i, on=on) or True)
    cli._sources_set(None, 1, None, "on")
    assert seen == {"id": 1, "on": True}
