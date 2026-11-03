from __future__ import annotations

import pytest

from purecontent.extract import subtitles
from purecontent.extract.chunker import Cue, chunk_cues
from purecontent.extract.subtitles import (
    SubtitleError,
    Track,
    dedup_auto,
    fetch_subs,
    parse_json3,
    parse_srv3,
    parse_vtt,
    pick_track,
)


# --- pick_track ------------------------------------------------------------


def _info(manual: dict | None = None, auto: dict | None = None) -> dict:
    return {
        "subtitles": manual or {},
        "automatic_captions": auto or {},
    }


def _fmt(ext: str) -> dict:
    return {"url": f"http://x/track.{ext}", "ext": ext}


def test_pick_manual_ru_first() -> None:
    info = _info(
        manual={"ru": [_fmt("vtt")], "en": [_fmt("vtt")]},
        auto={"ru": [_fmt("vtt")]},
    )
    track = pick_track(info)
    assert track and track.origin == "manual" and track.lang == "ru"


def test_pick_manual_en_before_auto_ru() -> None:
    info = _info(manual={"en": [_fmt("vtt")]}, auto={"ru": [_fmt("vtt")]})
    track = pick_track(info)
    assert track and track.origin == "manual" and track.lang == "en"


def test_pick_auto_ru_then_auto_en() -> None:
    info = _info(auto={"en": [_fmt("vtt")], "ru-RU": [_fmt("vtt")]})
    track = pick_track(info)
    assert track and track.origin == "auto" and track.lang == "ru-RU"


def test_pick_skips_service_tracks() -> None:
    info = _info(manual={"ru.live_chat": [_fmt("vtt")], "en-orig": [_fmt("vtt")]})
    assert pick_track(info) is None


def test_pick_format_priority() -> None:
    info = _info(manual={"en": [_fmt("srv3"), _fmt("json3"), _fmt("vtt")]})
    track = pick_track(info)
    assert track and track.ext == "vtt"
    info2 = _info(manual={"en": [_fmt("json3"), _fmt("srv3")]})
    assert pick_track(info2).ext == "srv3"


def test_pick_none_when_empty() -> None:
    assert pick_track(_info()) is None
    assert pick_track({}) is None


# --- parse_vtt -------------------------------------------------------------


def test_parse_vtt_basic() -> None:
    vtt = """WEBVTT
Kind: captions
Language: ru

00:00:01.000 --> 00:00:03.000
первый кусок

00:00:03.000 --> 00:00:05.500 align:start position:0%
второй <b>кусок</b> &amp; ещё
"""
    cues = parse_vtt(vtt)
    assert len(cues) == 2
    assert cues[0] == Cue(1000, 3000, "первый кусок")
    assert cues[1].start_ms == 3000 and cues[1].end_ms == 5500
    assert cues[1].text == "второй кусок & ещё"


def test_parse_vtt_strips_inline_timestamps_and_c_tags() -> None:
    vtt = """WEBVTT

00:00:01.000 --> 00:00:02.000
<00:00:01.080><c> hello</c><00:00:01.500><c> world</c>
"""
    cues = parse_vtt(vtt)
    assert cues[0].text == "hello world"


def test_parse_vtt_mm_ss_timings() -> None:
    cues = parse_vtt("WEBVTT\n\n00:01.500 --> 00:02.000\nhi\n")
    assert cues[0].start_ms == 1500


# --- dedup_auto ------------------------------------------------------------


def test_dedup_auto_rolling() -> None:
    cues = [
        Cue(0, 500, "this is"),
        Cue(500, 1000, "this is a test"),
        Cue(1000, 1500, "this is a test of dedup"),
    ]
    out = dedup_auto(cues)
    assert [c.text for c in out] == ["this is", "a test", "of dedup"]
    assert out[2].end_ms == 1500


def test_dedup_auto_exact_repeat_dropped() -> None:
    cues = [Cue(0, 100, "same words"), Cue(100, 200, "same words")]
    out = dedup_auto(cues)
    assert len(out) == 1


def test_dedup_auto_empty() -> None:
    assert dedup_auto([]) == []


# --- json3 / srv3 ----------------------------------------------------------


def test_parse_json3() -> None:
    payload = '{"events":[{"tStartMs":1000,"dDurationMs":2000,"segs":[{"utf8":"hello "},{"utf8":"world"}]}]}'
    cues = parse_json3(payload)
    assert cues == [Cue(1000, 3000, "hello world")]


def test_parse_srv3() -> None:
    xml = '<timedtext><body><p><text start="1.0" dur="2.5">hi &amp; bye</text></p></body></timedtext>'
    cues = parse_srv3(xml)
    assert cues == [Cue(1000, 3500, "hi & bye")]


# --- chunk_cues ------------------------------------------------------------


def _cues(n: int, sec: int = 10, word_len: int = 5) -> list[Cue]:
    return [
        Cue(i * sec * 1000, (i + 1) * sec * 1000, "w" * word_len)
        for i in range(n)
    ]


def test_chunk_cues_time_window() -> None:
    chunks = chunk_cues(_cues(20, sec=10), max_sec=30)
    # 10s cues, 30s window -> 3 cues per chunk -> 7 chunks (last = 2 cues)
    assert len(chunks) == 7
    assert chunks[0].t_start_ms == 0 and chunks[0].t_end_ms == 30000
    assert chunks[-1].seq == 6


def test_chunk_cues_char_window() -> None:
    cues = [Cue(i * 1000, (i + 1) * 1000, "x" * 100) for i in range(10)]
    chunks = chunk_cues(cues, max_chars=250, max_sec=10_000)
    # 100 chars each + space -> 2 cues per chunk
    assert all(len(c.text) <= 250 for c in chunks)
    assert len(chunks) == 5


def test_chunk_cues_oversized_single_cue() -> None:
    cues = [Cue(0, 1000, "x" * 5000)]
    chunks = chunk_cues(cues, max_chars=100)
    assert len(chunks) == 1 and len(chunks[0].text) == 5000


def test_chunk_cues_skips_empty() -> None:
    cues = [Cue(0, 500, "  "), Cue(500, 1000, "real")]
    chunks = chunk_cues(cues)
    assert chunks[0].text == "real" and chunks[0].t_start_ms == 500


# --- fetch_subs (yt_dlp mocked) --------------------------------------------


class FakeResp:
    def __init__(self, body: str) -> None:
        self._body = body

    def __enter__(self) -> "FakeResp":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body.encode()


class FakeYDL:
    info: dict = {}
    body: str = ""
    last_url: str | None = None

    def __init__(self, opts: dict) -> None:
        self.opts = opts

    def __enter__(self) -> "FakeYDL":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def extract_info(self, url: str, download: bool = False) -> dict:
        return FakeYDL.info

    def urlopen(self, url: str) -> FakeResp:
        FakeYDL.last_url = url
        return FakeResp(FakeYDL.body)


@pytest.fixture(autouse=True)
def _mock_ydl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subtitles.yt_dlp, "YoutubeDL", FakeYDL)
    FakeYDL.info = {}
    FakeYDL.body = ""
    FakeYDL.last_url = None


def test_fetch_subs_manual_path() -> None:
    FakeYDL.info = _info(manual={"ru": [_fmt("vtt")]})
    FakeYDL.body = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nпривет\n"
    out = fetch_subs("https://www.youtube.com/watch?v=x", None)
    assert out is not None
    cues, track = out
    assert track.origin == "manual" and track.lang == "ru"
    assert cues[0].text == "привет"
    assert FakeYDL.last_url == "http://x/track.vtt"


def test_fetch_subs_auto_dedup() -> None:
    FakeYDL.info = _info(auto={"en": [_fmt("vtt")]})
    FakeYDL.body = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:01.000\nhello\n\n"
        "00:00:01.000 --> 00:00:02.000\nhello world\n"
    )
    cues, track = fetch_subs("https://youtu.be/x", "socks5://x")
    assert track.origin == "auto"
    assert [c.text for c in cues] == ["hello", "world"]


def test_fetch_subs_none_when_no_tracks() -> None:
    FakeYDL.info = _info()
    assert fetch_subs("https://youtu.be/x", None) is None


def test_fetch_subs_error_on_empty_parse() -> None:
    FakeYDL.info = _info(manual={"en": [_fmt("vtt")]})
    FakeYDL.body = "WEBVTT\n\n\n"
    with pytest.raises(SubtitleError, match="zero cues"):
        fetch_subs("https://youtu.be/x", None)


# --- transcriber txt / command (task-8) ------------------------------------


def test_parse_transcriber_txt_speakers() -> None:
    from purecontent.extract.transcripts import parse_transcriber_txt

    txt = (
        "# transcript: file.mp4\n"
        "[00:00:01 --> 00:00:04] SPEAKER_00 привет мир\n"
        "[00:00:04 --> 00:00:07] SPEAKER_01 второй блок\n"
        "продолжение строки\n"
    )
    cues = parse_transcriber_txt(txt)
    assert len(cues) == 2
    assert cues[0] == Cue(1000, 4000, "SPEAKER_00 привет мир")
    assert cues[1].text == "SPEAKER_01 второй блок продолжение строки"
    assert cues[1].end_ms == 7000


def test_parse_transcriber_txt_no_speaker() -> None:
    from purecontent.extract.transcripts import parse_transcriber_txt

    cues = parse_transcriber_txt("[00:00:01 --> 00:00:02] plain text\n")
    assert cues == [Cue(1000, 2000, "plain text")]


def test_video_url_prefers_meta() -> None:
    from purecontent.extract.transcripts import video_url

    item = {"ext_id": "abc", "meta": {"webpage_url": "https://youtu.be/abc"}}
    assert video_url(item) == "https://youtu.be/abc"
    item2 = {"ext_id": "abc", "meta": {}}
    assert video_url(item2) == "https://www.youtube.com/watch?v=abc"


def test_transcriber_path_not_configured(tmp_path) -> None:
    from purecontent.config import Config
    from purecontent.extract.transcripts import ExtractError, _transcriber_path

    config = Config(
        pg_conn=None,
        pc_proxy=None,
        media_dir=tmp_path,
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
    item = {"id": 1, "ext_id": "x", "meta": {}}
    # fails before any audio download when the transcriber is not configured
    with pytest.raises(ExtractError, match="not configured"):
        _transcriber_path(item, config)


# --- CLI parser (task-9) ---------------------------------------------------


def test_parser_extract_transcripts() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(
        ["extract", "transcripts", "--source", "3", "--limit", "10", "--force"]
    )
    assert args.command == "extract"
    assert args.extract_cmd == "transcripts"
    assert args.source_id == 3 and args.limit == 10 and args.force


def test_parser_extract_transcripts_item() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(["extract", "transcripts", "--item", "7"])
    assert args.item_id == 7 and not args.force and args.limit is None


def test_parser_extract_requires_subcommand() -> None:
    from purecontent.cli import build_parser

    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["extract"])
    assert exc.value.code != 0
