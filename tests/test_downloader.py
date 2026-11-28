"""FR-032: browser-TLS ranged downloader — chunk loop + format resolve."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from purecontent.extract import downloader as dl
from purecontent.extract.downloader import (
    DownloadError,
    download_url,
    resolve_format,
)


def _resp(content: bytes, status: int = 206, headers: dict | None = None):
    r = MagicMock()
    r.content = content
    r.status_code = status
    r.headers = headers or {}
    r.raise_for_status = MagicMock(
        side_effect=None if status < 400 else Exception(f"HTTP {status}")
    )
    return r


def test_download_url_writes_full_file(monkeypatch, tmp_path) -> None:
    body = b"x" * (dl.CHUNK_BYTES + 100)
    total = len(body)

    def fake_req(url, headers, start, end, proxies):
        if (start, end) == (0, 0):
            return _resp(b"", headers={"Content-Range": f"bytes 0-0/{total}"})
        return _resp(body[start : end + 1])

    monkeypatch.setattr(dl, "_req_range", fake_req)
    dest = download_url("https://gv/x", {}, tmp_path / "video.mp4", None)
    assert dest.read_bytes() == body


def test_download_url_short_raises(monkeypatch, tmp_path) -> None:
    def fake_req(url, headers, start, end, proxies):
        if (start, end) == (0, 0):
            return _resp(b"", headers={"Content-Range": "bytes 0-0/999999"})
        return _resp(b"short")

    monkeypatch.setattr(dl, "_req_range", fake_req)
    with pytest.raises(DownloadError, match="short download"):
        download_url("https://gv/x", {}, tmp_path / "video.mp4", None)


def test_download_url_chunk_retries_then_fails(monkeypatch, tmp_path) -> None:
    calls = []

    def fake_req(url, headers, start, end, proxies):
        calls.append(1)
        if (start, end) == (0, 0):
            return _resp(b"", headers={"Content-Range": "bytes 0-0/10"})
        raise OSError("conn reset")

    monkeypatch.setattr(dl, "_req_range", fake_req)
    monkeypatch.setattr(dl.time, "sleep", lambda *_: None)
    with pytest.raises(DownloadError, match="chunk"):
        download_url("https://gv/x", {}, tmp_path / "video.mp4", None)
    assert calls == [1] * (1 + dl.CHUNK_RETRIES)  # probe + retries


def test_download_url_unknown_size(monkeypatch, tmp_path) -> None:
    # no Content-Range on probe -> stream until server returns less.
    body = b"y" * 100

    def fake_req(url, headers, start, end, proxies):
        if start == 0 and end == 0:
            return _resp(b"")
        if start < len(body):
            return _resp(body[start:])
        return _resp(b"")

    monkeypatch.setattr(dl, "_req_range", fake_req)
    dest = download_url("https://gv/x", {}, tmp_path / "audio.webm", None)
    assert dest.read_bytes() == body


class _FakeYDL:
    info = {}

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        return self.info


def test_resolve_format_picks_worst_http(monkeypatch) -> None:
    _FakeYDL.info = {
        "formats": [
            {"url": "https://m3u8/man", "protocol": "m3u8_native", "vcodec": "h264", "tbr": 50},
            {"url": "https://gv/low", "protocol": "https", "vcodec": "h264", "tbr": 100,
             "ext": "mp4", "http_headers": {"X": "1"}},
            {"url": "https://gv/high", "protocol": "https", "vcodec": "h264", "tbr": 900},
        ]
    }
    monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", _FakeYDL)
    cdn, headers, ext = resolve_format("https://yt/v", "worstvideo/worst", "socks5://p")
    assert cdn == "https://gv/low" and headers == {"X": "1"} and ext == "mp4"


def test_resolve_format_bestaudio(monkeypatch) -> None:
    _FakeYDL.info = {
        "formats": [
            {"url": "https://gv/a1", "protocol": "https", "vcodec": "none", "acodec": "opus", "abr": 50},
            {"url": "https://gv/a2", "protocol": "https", "vcodec": "none", "acodec": "opus", "abr": 130},
            {"url": "https://gv/v1", "protocol": "https", "vcodec": "h264", "tbr": 900},
        ]
    }
    monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", _FakeYDL)
    cdn, _, _ = resolve_format("https://yt/v", "bestaudio", None)
    assert cdn == "https://gv/a2"


def test_resolve_format_no_http_raises(monkeypatch) -> None:
    _FakeYDL.info = {"formats": [{"url": "https://m3u8/x", "protocol": "m3u8_native"}]}
    monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", _FakeYDL)
    with pytest.raises(DownloadError, match="no direct-http"):
        resolve_format("https://yt/v", "worst", None)
