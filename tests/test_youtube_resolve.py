from __future__ import annotations

import pytest
import yt_dlp

from purecontent.ingest import youtube
from purecontent.ingest.youtube import (
    ResolvedItem,
    ResolveError,
    classify_url,
    filter_new,
    is_short,
    map_entry,
    resolve_source,
)


class FakeYoutubeDL:
    """YoutubeDL stand-in: returns a canned info dict per extract_info call."""

    info: dict = {}

    def __init__(self, opts: dict) -> None:
        self.opts = opts

    def __enter__(self) -> "FakeYoutubeDL":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def extract_info(self, url: str, download: bool = False) -> dict:
        return self.info


@pytest.fixture(autouse=True)
def fake_ydl(monkeypatch: pytest.MonkeyPatch) -> type[FakeYoutubeDL]:
    FakeYoutubeDL.info = {}
    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", FakeYoutubeDL)
    return FakeYoutubeDL


# --- classify_url -----------------------------------------------------------

@pytest.mark.parametrize(
    "url,kind",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "yt_video"),
        ("https://youtu.be/dQw4w9WgXcQ", "yt_video"),
        ("https://www.youtube.com/playlist?list=PLabc123", "yt_playlist"),
        ("https://www.youtube.com/watch?v=x&list=PLabc123", "yt_playlist"),
        ("https://www.youtube.com/@somehandle", "yt_channel"),
        ("https://www.youtube.com/@somehandle/videos", "yt_channel"),
        ("https://www.youtube.com/channel/UCxxxxxxxx", "yt_channel"),
        ("https://www.youtube.com/c/channelname", "yt_channel"),
        ("https://www.youtube.com/user/username", "yt_channel"),
    ],
)
def test_classify_url(url: str, kind: str) -> None:
    assert classify_url(url) == kind


def test_classify_url_shorts_rejected() -> None:
    with pytest.raises(ResolveError, match="shorts"):
        classify_url("https://www.youtube.com/shorts/abc123")


def test_classify_url_non_youtube_rejected() -> None:
    with pytest.raises(ResolveError, match="not a YouTube"):
        classify_url("https://vimeo.com/12345")


def test_classify_url_unknown_youtube_rejected() -> None:
    with pytest.raises(ResolveError, match="cannot classify"):
        classify_url("https://www.youtube.com/about")


# --- is_short / filter_new / map_entry ---------------------------------------

def test_is_short_by_url() -> None:
    assert is_short({"webpage_url": "https://www.youtube.com/shorts/x", "duration": 500})


def test_is_short_by_duration() -> None:
    assert is_short({"id": "a", "duration": 42})
    assert is_short({"id": "a", "duration": 60})
    assert not is_short({"id": "a", "duration": 61})
    assert not is_short({"id": "a"})  # duration unknown -> keep


def _item(ext_id: str) -> ResolvedItem:
    return ResolvedItem(ext_id, "t", "a", 100, None, None, {})


def test_filter_new_skips_existing_and_dupes() -> None:
    items = [_item("a"), _item("b"), _item("b"), _item("c")]
    assert [i.ext_id for i in filter_new(items, {"a"})] == ["b", "c"]


def test_map_entry_fields() -> None:
    entry = {
        "id": "vid1",
        "title": "Lecture",
        "channel": "Chan",
        "duration": 3721.7,
        "upload_date": "20261015",
        "language": "ru",
        "webpage_url": "https://www.youtube.com/watch?v=vid1",
        "channel_id": "UC1",
    }
    item = map_entry(entry, playlist_id="PL9")
    assert item.ext_id == "vid1"
    assert item.author == "Chan"
    assert item.duration_sec == 3721
    assert item.published_at is not None and item.published_at.year == 2026
    assert item.lang == "ru"
    assert item.meta["playlist_id"] == "PL9"
    assert item.meta["channel_id"] == "UC1"


def test_map_entry_flat_missing_date() -> None:
    item = map_entry({"id": "x", "title": "t"})
    assert item.published_at is None
    assert item.duration_sec is None


# --- resolve_source (yt_dlp mocked) ------------------------------------------

def test_resolve_video(fake_ydl: type[FakeYoutubeDL]) -> None:
    fake_ydl.info = {
        "id": "dQw4w9WgXcQ",
        "title": "Never Gonna",
        "uploader": "Rick",
        "duration": 213,
        "upload_date": "20091025",
    }
    src = resolve_source("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert src.kind == "yt_video"
    assert src.ref == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert src.title == "Never Gonna"
    assert len(src.items) == 1 and src.items[0].ext_id == "dQw4w9WgXcQ"
    assert src.items[0].duration_sec == 213


def test_resolve_playlist_filters_shorts(fake_ydl: type[FakeYoutubeDL]) -> None:
    fake_ydl.info = {
        "_type": "playlist",
        "id": "PLabc",
        "title": "Course",
        "entries": [
            {"id": "v1", "title": "A", "duration": 600},
            {"id": "v2", "title": "short", "duration": 30},
            {"id": "v3", "title": "B", "duration": None},
            {"id": "v4", "url": "https://www.youtube.com/shorts/v4", "duration": 900},
        ],
    }
    src = resolve_source("https://www.youtube.com/playlist?list=PLabc")
    assert src.kind == "yt_playlist"
    assert src.ref == "https://www.youtube.com/playlist?list=PLabc"
    assert [i.ext_id for i in src.items] == ["v1", "v3"]
    assert src.skipped_shorts == 2
    assert all(i.meta["playlist_id"] == "PLabc" for i in src.items)


def test_resolve_channel_picks_videos_tab(fake_ydl: type[FakeYoutubeDL]) -> None:
    fake_ydl.info = {
        "id": "UC1",
        "title": "MyChan",
        "channel_url": "https://www.youtube.com/channel/UC1",
        "channel_id": "UC1",
        "entries": [
            {"id": "videos", "entries": [{"id": "v1", "duration": 100}]},
            {"id": "shorts", "entries": [{"id": "s1", "duration": 10}]},
        ],
    }
    src = resolve_source("https://www.youtube.com/@mychan")
    assert src.kind == "yt_channel"
    assert src.ref == "https://www.youtube.com/channel/UC1"
    assert [i.ext_id for i in src.items] == ["v1"]
    assert src.skipped_shorts == 0


def test_resolve_channel_normalizes_to_videos_url(
    fake_ydl: type[FakeYoutubeDL], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        FakeYoutubeDL, "extract_info",
        lambda self, url, download=False: (seen.append(url), {"entries": []})[1],
    )
    resolve_source("https://www.youtube.com/@chan/shorts")
    assert seen == ["https://www.youtube.com/@chan/videos"]


def test_resolve_download_error_wrapped(
    fake_ydl: type[FakeYoutubeDL], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: FakeYoutubeDL, url: str, download: bool = False) -> dict:
        raise yt_dlp.utils.DownloadError("HTTP 404\nUnable to download webpage")

    monkeypatch.setattr(FakeYoutubeDL, "extract_info", boom)
    with pytest.raises(ResolveError):
        resolve_source("https://www.youtube.com/watch?v=missing")


def test_proxy_passed_to_ydl(
    fake_ydl: type[FakeYoutubeDL], monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {}

    class Spy(FakeYoutubeDL):
        def __init__(self, opts: dict) -> None:
            super().__init__(opts)
            captured.update(opts)

    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", Spy)
    resolve_source(
        "https://www.youtube.com/watch?v=x", proxy="socks5://127.0.0.1:12334"
    )
    assert captured["proxy"] == "socks5://127.0.0.1:12334"
    assert captured["extract_flat"] == "in_playlist"
    assert captured["skip_download"] is True


def test_cookies_passed_to_ydl(
    fake_ydl: type[FakeYoutubeDL], monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {}

    class Spy(FakeYoutubeDL):
        def __init__(self, opts: dict) -> None:
            super().__init__(opts)
            captured.update(opts)

    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", Spy)
    cookies = {"cookiefile": "D:/secrets/yt.txt"}
    resolve_source("https://www.youtube.com/watch?v=x", cookies=cookies)
    assert captured["cookiefile"] == "D:/secrets/yt.txt"


# --- sources CLI (parser level, no network/DB) ---------------------------------

from purecontent.cli import build_parser  # noqa: E402


def test_sources_subcommands_parse() -> None:
    args = build_parser().parse_args(["sources", "add", "https://youtu.be/x"])
    assert args.command == "sources"
    assert args.sources_cmd == "add"
    assert args.url == "https://youtu.be/x"
    assert build_parser().parse_args(["sources", "list"]).sources_cmd == "list"
    assert build_parser().parse_args(["sources", "sync"]).source_id is None
    assert build_parser().parse_args(["sources", "sync", "5"]).source_id == 5


def test_sources_bare_requires_subcommand() -> None:
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["sources"])
    assert exc.value.code != 0
