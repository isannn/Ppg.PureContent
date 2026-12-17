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
from .subtitles import SubtitleError, Track, fetch_subs, fetch_supadata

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
    from .downloader import DownloadError, download_url, resolve_format

    try:
        # Browser-TLS path (FR-032) — throttled fingerprints crawl.
        def _fast() -> None:
            cdn, headers, ext = resolve_format(url, "bestaudio", config.pc_proxy)
            download_url(cdn, headers, out_dir / f"audio.{ext}", config.pc_proxy)

        call_with_retry(_fast, config, "audio download")
        produced = [
            q for q in sorted(out_dir.glob("audio.*"))
            if q.suffix not in (".part", ".ytdl")
        ]
        if produced:
            log.info("audio downloaded: %s", produced[0])
            return produced[0]
    except DownloadError as exc:
        log.warning("fast download failed (%s), falling back to yt-dlp", exc)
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
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            call_with_retry(lambda: ydl.download([url]), config, "audio download")
    except Exception as exc:
        raise ExtractError(f"audio download failed: {exc}") from exc
    produced = [
        q for q in sorted(out_dir.glob("audio.*"))
        if q.suffix not in (".part", ".ytdl")
    ]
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


_PROBE_LANG_RE = re.compile(
    r"language:\s*(?P<lang>[a-z]{2,3})\s*\((?:(?P<prob>\d+)%|n/a)\)",
    re.IGNORECASE,
)


def parse_probe_language(txt: str) -> tuple[str | None, float | None]:
    """Parse 'language: en (97%)' from a TranscribiroNova .txt header (FR-029).

    Returns (lang_code, prob) — prob is None when the header says 'n/a'
    (gigaam models don't detect language) or 'language:' is absent.
    """
    m = _PROBE_LANG_RE.search(txt[:2000])
    if not m:
        return None, None
    prob = int(m.group("prob")) / 100 if m.group("prob") else None
    return m.group("lang").lower(), prob


def select_transcriber_cmd(
    lang: str | None, prob: float | None, config: Config
) -> str:
    """Pick the transcriber cmd for the probed language (FR-029).

    Low-confidence probes (prob below threshold or unknown) fall through
    to the '*' entry; missing entries fall back to PC_TRANSCRIBER_CMD.
    """
    confident = lang if prob is not None and prob >= config.transcribe_probe_min_prob else None
    cmd = (
        config.transcriber_cmds.get(confident or "")
        or config.transcriber_cmds.get("*")
        or config.transcriber_cmd
    )
    if not cmd:
        raise ExtractError("no subtitles and transcriber not configured")
    return cmd


def _cut_sample(audio: Path, seconds: int, ffmpeg_bin: str, out_dir: Path) -> Path:
    """Cut a mono 16kHz wav sample from the start of an audio file (FR-029)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    sample = out_dir / "sample.wav"
    proc = subprocess.run(
        [
            ffmpeg_bin, "-y", "-i", str(audio),
            "-t", str(seconds), "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(sample),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0 or not sample.exists():
        tail = (proc.stderr or "").strip().splitlines()
        raise ExtractError(
            f"ffmpeg sample cut failed: {tail[-1] if tail else 'no output'}"
        )
    return sample


def _transcriber_path(
    item: dict[str, Any], config: Config
) -> tuple[list[Cue], str, str | None, float | None]:
    """Whisper fallback: download audio, optional lang probe, transcribe (FT-5, FR-029)."""
    if not config.transcribe_probe_cmd and not config.transcriber_cmd:
        raise ExtractError("no subtitles and transcriber not configured")
    url = video_url(item)
    audio = download_audio(url, item["id"], config, config.media_dir)
    out_dir = audio.parent / "transcriber_out"
    lang = prob = None
    if config.transcribe_probe_cmd:
        try:
            sample = _cut_sample(
                audio, config.transcribe_probe_seconds, config.ffmpeg_bin, out_dir
            )
            probe_txt = run_transcriber(
                config.transcribe_probe_cmd,
                sample,
                out_dir / "probe",
                config.transcriber_timeout_sec,
            )
            lang, prob = parse_probe_language(
                probe_txt.read_text(encoding="utf-8")
            )
            log.info("item %s probe: lang=%s prob=%s", item["id"], lang, prob)
        except Exception as exc:
            log.warning(
                "item %s: lang probe failed (%s), using default cmd", item["id"], exc
            )
        cmd = select_transcriber_cmd(lang, prob, config)
    elif config.transcriber_cmd:
        cmd = config.transcriber_cmd
    else:
        raise ExtractError("no subtitles and transcriber not configured")
    txt_path = run_transcriber(
        cmd, audio, out_dir, config.transcriber_timeout_sec
    )
    cues = parse_transcriber_txt(txt_path.read_text(encoding="utf-8"))
    if not cues:
        raise ExtractError("transcriber output parsed to zero cues")
    return cues, "whisper", lang, prob


def extract_item(conn, item: dict[str, Any], config: Config) -> ItemResult:
    """Extract one item's transcript into chunks.

    Never raises for a per-item failure: the item is marked 'failed' and
    an ItemResult(outcome='failed') is returned (FT-7).
    """
    item_id = item["id"]
    url = video_url(item)
    db.set_item_extracting(conn, item_id)
    try:
        asr_ready = bool(config.transcribe_probe_cmd or config.transcriber_cmd)
        subs = None
        subs_err: SubtitleError | None = None
        try:
            # ASR configured -> Supadata stays the outside last resort
            # (FR-033): the local transcriber goes ahead of the paid quota.
            subs = fetch_subs(
                url, config.pc_proxy, config, allow_supadata=not asr_ready
            )
        except SubtitleError as exc:
            subs_err = exc
        no_subs = subs is None
        probed_lang = probed_prob = None
        if no_subs:
            if subs_err is not None and not asr_ready:
                raise subs_err
            try:
                cues, origin, probed_lang, probed_prob = _transcriber_path(
                    item, config
                )
                track: Track | None = None
            except Exception:
                if not (asr_ready and config.supadata_key):
                    raise
                log.info(
                    "item %s: ASR failed, supadata last resort", item_id
                )
                via = fetch_supadata(
                    url, config.supadata_key, config.supadata_url
                )
                if via is None:
                    raise
                cues, track = via
                origin = track.origin
        else:
            cues, track = subs
            origin = track.origin
        chunk_rows = chunk_cues(cues)
        meta_patch = {
            "transcript": {
                "origin": origin,
                "via": track.via if track else None,
                "lang": track.lang if track else probed_lang,
                "lang_prob": probed_prob,
                "ext": track.ext if track else None,
                "chunks": len(chunk_rows),
            }
        }
        written = db.replace_transcript_chunks(
            conn, item_id, (asdict(c) for c in chunk_rows),
            lang=track.lang if track else probed_lang,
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
        auto_process=config.auto_process,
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
