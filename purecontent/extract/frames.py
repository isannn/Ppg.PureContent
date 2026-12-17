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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp

from .. import db
from ..config import Config
from .transcripts import video_url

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
    url: str, item_id: int, config: Config, media_dir: Path
) -> Path:
    """Download the lowest-quality video (reused when already on disk)."""
    from .throttle import call_with_retry

    out_dir = media_dir / "items" / str(item_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = [
        p for p in sorted(out_dir.glob("video.*"))
        if p.suffix not in (".part", ".ytdl")
    ]
    if existing:
        log.info("reusing video file %s", existing[0])
        return existing[0]
    from .downloader import DownloadError, download_url, resolve_format

    try:
        # Browser-TLS path (FR-032): googlevideo throttles OpenSSL
        # fingerprints to ~25 KB/s; chrome impersonation runs at MB/s.
        def _fast() -> None:
            cdn, headers, ext = resolve_format(url, VIDEO_FORMAT, config.pc_proxy)
            download_url(cdn, headers, out_dir / f"video.{ext}", config.pc_proxy)

        call_with_retry(_fast, config, "video download")
        produced = [
            p for p in sorted(out_dir.glob("video.*"))
            if p.suffix not in (".part", ".ytdl")
        ]
        if produced:
            log.info("video downloaded: %s", produced[0])
            return produced[0]
    except DownloadError as exc:
        log.warning("fast download failed (%s), falling back to yt-dlp", exc)
    opts: dict[str, Any] = {
        "format": VIDEO_FORMAT,
        "outtmpl": str(out_dir / VIDEO_TEMPLATE),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": SOCKET_TIMEOUT_SEC,
        "overwrites": True,
    }
    if config.pc_proxy:
        opts["proxy"] = config.pc_proxy
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            call_with_retry(lambda: ydl.download([url]), config, "video download")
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


# --- orchestration ----------------------------------------------------------


@dataclass(frozen=True)
class FrameResult:
    item_id: int
    outcome: str  # ok | failed
    frames: int = 0
    error: str | None = None


def extract_item_frames(
    conn, item: dict[str, Any], config: Config, force: bool = False
) -> FrameResult:
    """Extract keyframes for one item; never raises (per-item failure)."""
    item_id = item["id"]
    item_dir = config.media_dir / "items" / str(item_id)
    frames_dir = item_dir / "frames"
    try:
        video = download_video(
            video_url(item), item_id, config, config.media_dir
        )
        duration_ms = (item.get("duration_sec") or 0) * 1000
        if not duration_ms:
            duration_ms = probe_duration_ms(video, config.ffmpeg_bin) or 0
        scene = scene_timestamps(video, config.ffmpeg_bin)
        interval = interval_timestamps(duration_ms) if duration_ms else []
        times = merge_times(scene, interval)
        if not times:
            raise FramesError("no frame timestamps detected")
        if force and frames_dir.exists():
            for old in frames_dir.glob("*.jpg"):
                old.unlink()
        rows = extract_frames(video, times, frames_dir, config.ffmpeg_bin)
        for row in rows:  # store path relative to MEDIA_DIR
            row["path"] = str(Path("items") / str(item_id) / "frames" / row["path"])
        meta_patch = {
            "frames": {
                "frames": len(rows),
                "detector": "scene+interval",
                "video": str(video.relative_to(config.media_dir)),
            }
        }
        db.replace_media_frames(conn, item_id, rows, meta_patch)
        log.info("item %s: %d frames from %d scene/%d interval hits",
                 item_id, len(rows), len(scene), len(interval))
        return FrameResult(item_id, "ok", len(rows))
    except Exception as exc:
        db.fail_item_frames(conn, item_id, str(exc))
        return FrameResult(item_id, "failed", error=str(exc))


def run_frames(
    conn,
    config: Config,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """Extract keyframes for all eligible items; returns run stats."""
    items = db.items_for_frames(
        conn, item_id, source_id, limit, force,
        retry_after_hours=config.yt_retry_after_hours,
        auto_process=config.auto_process,
    )
    stats = {"items_done": 0, "items_failed": 0, "frames_total": 0}
    if not items:
        log.info("no items eligible for frame extraction")
        return stats
    for item in items:
        log.info("frames item %s: %s", item["id"], video_url(item))
        result = extract_item_frames(conn, item, config, force)
        if result.outcome == "failed":
            stats["items_failed"] += 1
            log.error("item %s failed: %s", item["id"], result.error)
            print(f"{item['id']}\tfailed\t{result.error}")
            continue
        stats["items_done"] += 1
        stats["frames_total"] += result.frames
        print(f"{result.item_id}\tok\tframes={result.frames}")
    return stats
