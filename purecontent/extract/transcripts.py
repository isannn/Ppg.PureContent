"""Transcript extraction orchestration for video items (FR-003).

Per item: subtitle path first, whisper fallback through the configured
external transcriber (PC_TRANSCRIBER_CMD) when no tracks exist (FT-5).
Item lifecycle: new -> extracting -> extracted | failed.
"""

from __future__ import annotations

import logging
import re
import shlex
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yt_dlp

from .. import db
from ..config import Config
from .chunker import Cue, chunk_cues
from .subtitles import Track, fetch_subs

log = logging.getLogger(__name__)

AUDIO_TEMPLATE = "audio.%(ext)s"
_BLOCK_RE = re.compile(
    r"^\[(?P<sh>\d+):(?P<sm>\d{2}):(?P<ss>\d{2}(?:[.,]\d{3})?)"
    r"\s*-->\s*"
    r"(?P<eh>\d+):(?P<em>\d{2}):(?P<es>\d{2}(?:[.,]\d{3})?)\]\s*(?P<text>.*)$"
)


class ExtractError(RuntimeError):
    """Clean user-facing extraction failure (single item or config)."""


@dataclass(frozen=True)
class ItemResult:
    item_id: int
    outcome: str  # ok | failed
    chunks: int = 0
    origin: str | None = None  # manual | auto | whisper
    no_subs: bool = False  # subtitle path found nothing -> fallback was needed
    error: str | None = None


def video_url(item: dict[str, Any]) -> str:
    """Canonical video URL for a catalog item."""
    url = (item.get("meta") or {}).get("webpage_url")
    if url:
        return url
    return f"https://www.youtube.com/watch?v={item['ext_id']}"


def download_audio(url: str, item_id: int, config: Config, media_dir: Path) -> Path:
    """Download the audio track only (bestaudio) into media/items/<id>/."""
    from .throttle import call_with_retry

    out_dir = media_dir / "items" / str(item_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    opts: dict[str, Any] = {
        "format": "bestaudio",
        "outtmpl": str(out_dir / AUDIO_TEMPLATE),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
        "overwrites": True,
    }
    if config.pc_proxy:
        opts["proxy"] = config.pc_proxy
    from ..ytcookies import cookie_opts

    opts.update(cookie_opts(config))
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            call_with_retry(lambda: ydl.download([url]), config, "audio download")
    except Exception as exc:
        raise ExtractError(f"audio download failed: {exc}") from exc
    produced = sorted(out_dir.glob("audio.*"))
    if not produced:
        raise ExtractError("audio download produced no file")
    log.info("audio downloaded: %s", produced[0])
    return produced[0]


def run_transcriber(
    cmd_template: str, audio_path: Path, out_dir: Path, timeout_sec: int
) -> Path:
    """Run the external transcriber CLI over an audio file.

    ``{audio}`` and ``{out}`` placeholders in the template are substituted;
    returns the produced .txt path.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    parts = [
        part.replace("{audio}", str(audio_path)).replace("{out}", str(out_dir))
        for part in shlex.split(cmd_template, posix=False)
    ]
    log.info("running transcriber: %s", " ".join(parts))
    try:
        proc = subprocess.run(
            parts,
            timeout=timeout_sec,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise ExtractError(f"transcriber timed out after {timeout_sec}s") from exc
    except OSError as exc:
        raise ExtractError(f"transcriber failed to start: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise ExtractError(
            f"transcriber exited {proc.returncode}: {tail[-1] if tail else ''}"
        )
    txts = sorted(out_dir.glob("*.txt"), key=lambda p: p.stat().st_mtime)
    if not txts:
        raise ExtractError("transcriber produced no .txt output")
    return txts[-1]


def _hms_ms(hours: str, minutes: str, seconds: str) -> int:
    sec = float(seconds.replace(",", "."))
    return int((int(hours) * 3600 + int(minutes) * 60 + sec) * 1000)


def parse_transcriber_txt(text: str) -> list[Cue]:
    """Parse TranscribiroNova .txt blocks '[hh:mm:ss --> hh:mm:ss] ...' into cues."""
    cues: list[Cue] = []
    start = end = 0
    lines: list[str] = []

    def flush() -> None:
        nonlocal lines
        body = " ".join(lines).strip()
        if body:
            cues.append(Cue(start, end, body))
        lines = []

    for line in text.splitlines():
        block = _BLOCK_RE.match(line.strip())
        if block:
            flush()
            start = _hms_ms(block.group("sh"), block.group("sm"), block.group("ss"))
            end = _hms_ms(block.group("eh"), block.group("em"), block.group("es"))
            lines = [block.group("text").strip()]
        elif lines:
            lines.append(line.strip())
    flush()
    return cues


def _transcriber_path(
    item: dict[str, Any], config: Config
) -> tuple[list[Cue], str]:
    """Whisper fallback: download audio, transcribe, parse (FT-5)."""
    if not config.transcriber_cmd:
        raise ExtractError("no subtitles and transcriber not configured")
    url = video_url(item)
    audio = download_audio(url, item["id"], config, config.media_dir)
    txt_path = run_transcriber(
        config.transcriber_cmd,
        audio,
        audio.parent / "transcriber_out",
        config.transcriber_timeout_sec,
    )
    cues = parse_transcriber_txt(txt_path.read_text(encoding="utf-8"))
    if not cues:
        raise ExtractError("transcriber output parsed to zero cues")
    return cues, "whisper"


def extract_item(conn, item: dict[str, Any], config: Config) -> ItemResult:
    """Extract one item's transcript into chunks.

    Never raises for a per-item failure: the item is marked 'failed' and
    an ItemResult(outcome='failed') is returned (FT-7).
    """
    item_id = item["id"]
    url = video_url(item)
    db.set_item_extracting(conn, item_id)
    try:
        subs = fetch_subs(url, config.pc_proxy, config)
        no_subs = subs is None
        if no_subs:
            cues, origin = _transcriber_path(item, config)
            track: Track | None = None
        else:
            cues, track = subs
            origin = track.origin
        chunk_rows = chunk_cues(cues)
        meta_patch = {
            "transcript": {
                "origin": origin,
                "lang": track.lang if track else None,
                "ext": track.ext if track else None,
                "chunks": len(chunk_rows),
            }
        }
        written = db.replace_transcript_chunks(
            conn, item_id, (asdict(c) for c in chunk_rows),
            lang=track.lang if track else None,
            meta_patch=meta_patch,
        )
        log.info("item %s: %d chunks via %s", item_id, written, origin)
        return ItemResult(item_id, "ok", written, origin, no_subs)
    except Exception as exc:
        db.fail_item(conn, item_id, str(exc))
        no_subs = "no subtitles" in str(exc)
        return ItemResult(item_id, "failed", no_subs=no_subs, error=str(exc))


def run_extract(
    conn,
    config: Config,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """Extract transcripts for all eligible items; returns run stats."""
    items = db.items_for_extract(
        conn, item_id, source_id, limit, force,
        retry_after_hours=config.yt_retry_after_hours,
    )
    stats = {"items_done": 0, "items_failed": 0, "items_no_subs": 0, "chunks_total": 0}
    if not items:
        log.info("no items eligible for extraction")
        return stats
    for item in items:
        log.info("extract item %s: %s", item["id"], video_url(item))
        result = extract_item(conn, item, config)
        if result.no_subs:
            stats["items_no_subs"] += 1
        if result.outcome == "failed":
            stats["items_failed"] += 1
            log.error("item %s failed: %s", item["id"], result.error)
            print(f"{item['id']}\tfailed\t{result.error}")
            continue
        stats["items_done"] += 1
        stats["chunks_total"] += result.chunks
        print(f"{result.item_id}\tok\tchunks={result.chunks}\t{result.origin}")
    return stats
