from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from purecontent.extract import frames
from purecontent.extract.frames import (
    FramesError,
    extract_frames,
    interval_timestamps,
    merge_times,
    probe_duration_ms,
    scene_timestamps,
)


# --- merge_times -----------------------------------------------------------


def test_merge_times_unions_sorted() -> None:
    out = merge_times([100_000, 50_000], [0, 300_000])
    assert out == [0, 50_000, 100_000, 300_000]


def test_merge_times_gap_collapse_earlier_wins() -> None:
    out = merge_times([10_000], [12_000], min_gap_sec=5)
    assert out == [10_000]


def test_merge_times_gap_boundary() -> None:
    out = merge_times([10_000], [15_000], min_gap_sec=5)
    assert out == [10_000, 15_000]  # exactly min_gap apart -> kept


def test_merge_times_dedup() -> None:
    out = merge_times([5_000], [5_000])
    assert out == [5_000]


def test_merge_times_empty() -> None:
    assert merge_times([], []) == []


# --- interval_timestamps ---------------------------------------------------


def test_interval_timestamps() -> None:
    assert interval_timestamps(900_000, 300) == [0, 300_000, 600_000]
    assert interval_timestamps(100_000, 300) == [0]


# --- scene_timestamps (ffmpeg mocked) --------------------------------------


SHOWINFO_OUT = """
[Parsed_showinfo_1 @ 0x1] n: 0 pts: 10 pts_time:10.080 ...
[Parsed_showinfo_1 @ 0x1] n: 1 pts: 900 pts_time:90.000 ...
other stderr noise pts_time:5.5
"""


def test_scene_timestamps_parses_pts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(frames, "_run_ffmpeg", lambda a, b: SHOWINFO_OUT)
    times = scene_timestamps(Path("v.webm"), "ffmpeg")
    assert times == [5500, 10_080, 90_000]


def test_scene_timestamps_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(frames, "_run_ffmpeg", lambda a, b: "no markers")
    assert scene_timestamps(Path("v.webm"), "ffmpeg") == []


# --- probe_duration_ms -----------------------------------------------------


def test_probe_duration_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = subprocess.CompletedProcess(
        [], 1, "", "Duration: 01:23:45.67, start: 0.0"
    )
    monkeypatch.setattr(frames.subprocess, "run", lambda *a, **k: fake)
    assert probe_duration_ms(Path("v.webm"), "ffmpeg") == 5_025_670


def test_probe_duration_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = subprocess.CompletedProcess([], 1, "", "no duration line")
    monkeypatch.setattr(frames.subprocess, "run", lambda *a, **k: fake)
    assert probe_duration_ms(Path("v.webm"), "ffmpeg") is None


# --- extract_frames (ffmpeg mocked) ----------------------------------------


def test_extract_frames_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fake_run(args: list[str], ffmpeg_bin: str) -> str:
        Path(args[-1]).write_bytes(b"jpegdata")
        return ""

    monkeypatch.setattr(frames, "_run_ffmpeg", fake_run)
    rows = extract_frames(
        tmp_path / "v.webm", [0, 60_000], tmp_path / "frames", "ffmpeg"
    )
    assert len(rows) == 2
    assert rows[0]["t_ms"] == 0
    assert rows[0]["path"].endswith(".jpg")
    assert rows[0]["size_bytes"] == 8
    assert (tmp_path / "frames" / rows[1]["path"]).exists()


def test_extract_frames_ffmpeg_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(args: list[str], ffmpeg_bin: str) -> str:
        raise FramesError("ffmpeg died")

    monkeypatch.setattr(frames, "_run_ffmpeg", boom)
    with pytest.raises(FramesError):
        extract_frames(Path("v"), [0], Path("out"), "ffmpeg")


# --- download_video (yt_dlp mocked) ----------------------------------------


def test_download_video_reuses_existing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    item_dir = tmp_path / "items" / "7"
    item_dir.mkdir(parents=True)
    vid = item_dir / "video.webm"
    vid.write_bytes(b"x")
    cfg = MagicMock(pc_proxy=None, yt_min_interval=0.0,
                    yt_max_retries=0, yt_backoff_sec=0.0)
    out = frames.download_video("u", 7, cfg, tmp_path)
    assert out == vid


def test_download_video_produces_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class FakeYDL:
        def __init__(self, opts: dict) -> None:
            self.opts = opts

        def __enter__(self) -> "FakeYDL":
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def download(self, urls: list[str]) -> None:
            Path(self.opts["outtmpl"] % {"ext": "mp4"}).write_bytes(b"v")

        def extract_info(self, url: str, download: bool = False) -> dict:
            return {}

    monkeypatch.setattr(frames.yt_dlp, "YoutubeDL", FakeYDL)
    cfg = MagicMock(pc_proxy="socks5://x", yt_min_interval=0.0,
                    yt_max_retries=0, yt_backoff_sec=0.0)
    out = frames.download_video("u", 8, cfg, tmp_path)
    assert out.name == "video.mp4"
    assert out.read_bytes() == b"v"


# --- CLI parser (task-12) --------------------------------------------------


def test_parser_extract_frames() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(
        ["extract", "frames", "--source", "2", "--limit", "5", "--force"]
    )
    assert args.command == "extract" and args.extract_cmd == "frames"
    assert args.source_id == 2 and args.limit == 5 and args.force


def test_parser_extract_frames_item() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(["extract", "frames", "--item", "9"])
    assert args.item_id == 9 and not args.force


def test_parser_sources_set() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(["sources", "set", "3", "--frames", "on"])
    assert args.sources_cmd == "set" and args.source_id == 3
    assert args.frames == "on"


def test_parser_sources_set_off() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(["sources", "set", "3", "--frames", "off"])
    assert args.frames == "off"
