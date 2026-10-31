"""Keyframe extraction from cataloged videos (FR-004).

Video is downloaded at lowest quality (frames only need readability),
then two detectors produce timestamps: ffmpeg scene-detect plus a
fixed interval fallback for static content. Frames are stored under
media/items/<id>/frames/ and registered in the media table.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path
from typing import Any

import yt_dlp

log = logging.getLogger(__name__)

SCENE_THRESHOLD = 0.3       # select='gt(scene,TH)' sensitivity
FRAME_INTERVAL_SEC = 300    # fallback sampling step for static content
MIN_GAP_SEC = 5             # merge: times closer than this collapse (earlier wins)
MAX_WIDTH = 1280            # frames are for screen reading, not cinema
JPEG_Q = 4                  # ffmpeg -q:v (lower = better)
VIDEO_TEMPLATE = "video.%(ext)s"
VIDEO_FORMAT = "worstvideo/worst"
SOCKET_TIMEOUT_SEC = 30

_PTS_RE = re.compile(r"pts_time:([\d.]+)")
_DURATION_RE = re.compile(
    r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)"
)


class FramesError(RuntimeError):
    """Clean user-facing frame extraction failure."""


def download_video(
    url: str, item_id: int, proxy: str | None, media_dir: Path
) -> Path:
    """Download the lowest-quality video (reused when already on disk)."""
    out_dir = media_dir / "items" / str(item_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(out_dir.glob("video.*"))
    if existing:
        log.info("reusing video file %s", existing[0])
        return existing[0]
    opts: dict[str, Any] = {
        "format": VIDEO_FORMAT,
        "outtmpl": str(out_dir / VIDEO_TEMPLATE),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": SOCKET_TIMEOUT_SEC,
        "overwrites": True,
    }
    if proxy:
        opts["proxy"] = proxy
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        raise FramesError(f"video download failed: {exc}") from exc
    produced = sorted(out_dir.glob("video.*"))
    if not produced:
        raise FramesError("video download produced no file")
    log.info("video downloaded: %s", produced[0])
    return produced[0]


def _run_ffmpeg(args: list[str], ffmpeg_bin: str) -> str:
    """Run ffmpeg, return combined stderr+stdout. Raises FramesError."""
    try:
        proc = subprocess.run(
            [ffmpeg_bin, *args],
            capture_output=True,
            text=True,
            timeout=600,
        )
    except FileNotFoundError as exc:
        raise FramesError(f"ffmpeg not found: {ffmpeg_bin}") from exc
    except subprocess.TimeoutExpired as exc:
        raise FramesError("ffmpeg timed out") from exc
    output = (proc.stderr or "") + (proc.stdout or "")
    if proc.returncode != 0:
        tail = output.strip().splitlines()
        raise FramesError(
            f"ffmpeg exited {proc.returncode}: {tail[-1] if tail else ''}"
        )
    return output


def scene_timestamps(video: Path, ffmpeg_bin: str) -> list[int]:
    """Scene-change times in ms via ffmpeg select=gt(scene,TH)+showinfo."""
    output = _run_ffmpeg(
        [
            "-hide_banner",
            "-i", str(video),
            "-vf", f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
            "-f", "null", "-",
        ],
        ffmpeg_bin,
    )
    return sorted({int(float(m) * 1000) for m in _PTS_RE.findall(output)})


def probe_duration_ms(video: Path, ffmpeg_bin: str) -> int | None:
    """Container duration via 'ffmpeg -i' stderr (no ffprobe needed)."""
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-i", str(video)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    match = _DURATION_RE.search(proc.stderr or "")
    if not match:
        return None
    h, m, s = match.groups()
    return int((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)


def interval_timestamps(duration_ms: int, step_sec: int = FRAME_INTERVAL_SEC) -> list[int]:
    """Even sampling: one frame every step_sec over the duration."""
    step_ms = step_sec * 1000
    return list(range(0, duration_ms, step_ms))


def merge_times(
    scene_ms: list[int], interval_ms: list[int], min_gap_sec: int = MIN_GAP_SEC
) -> list[int]:
    """Merge both detectors' times, dropping times within min_gap of kept ones."""
    gap_ms = min_gap_sec * 1000
    out: list[int] = []
    for t in sorted(set(scene_ms) | set(interval_ms)):
        if out and t - out[-1] < gap_ms:
            continue
        out.append(t)
    return out


def extract_frames(
    video: Path,
    times_ms: list[int],
    frames_dir: Path,
    ffmpeg_bin: str,
) -> list[dict[str, Any]]:
    """Extract one jpeg per timestamp; returns media-row payloads."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for seq, t in enumerate(times_ms):
        name = f"f{seq:05d}_t{t}.jpg"
        path = frames_dir / name
        _run_ffmpeg(
            [
                "-y",
                "-ss", f"{t / 1000:.3f}",
                "-i", str(video),
                "-frames:v", "1",
                "-vf", f"scale='min({MAX_WIDTH},iw)':-2",
                "-q:v", str(JPEG_Q),
                str(path),
            ],
            ffmpeg_bin,
        )
        rows.append(
            {
                "t_ms": t,
                "path": path.name,
                "size_bytes": path.stat().st_size if path.exists() else None,
            }
        )
    return rows
