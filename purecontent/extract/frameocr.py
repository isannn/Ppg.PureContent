"""Frame OCR: text extraction from video keyframes via OCR_CMD (FR-014).

Reuses the FR-013 external-command pattern — recognized text is
stored on the media row itself (`media.meta.ocr_text`), item gets
a `meta.frame_ocr` summary. Side stage like frames: item.status
is not touched.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import db
from ..config import Config
from .ocr import OcrError, run_ocr_cmd

log = logging.getLogger(__name__)

_PROGRESS_EVERY = 10


@dataclass(frozen=True)
class FrameOcrResult:
    item_id: int
    outcome: str  # ok | failed | skipped
    frames_done: int = 0
    frames_error: int = 0


def extract_item_frameocr(
    conn, item: dict[str, Any], config: Config, force: bool = False
) -> FrameOcrResult:
    """OCR all frames of one item; never raises (per-item failure)."""
    item_id = item["id"]
    if not config.ocr_cmd:
        return FrameOcrResult(item_id, "skipped", 0, 0)
    frames = db.frames_for_item(conn, item_id, force=force)
    if not frames:
        return FrameOcrResult(item_id, "skipped", 0, 0)
    done = err = 0
    for i, frame in enumerate(frames):
        path = Path(config.media_dir) / frame["path"]
        try:
            if not path.is_file():
                raise OcrError("missing file")
            text = run_ocr_cmd(
                config.ocr_cmd, path, config.ocr_timeout_sec
            ).strip()
            if not text:
                raise OcrError("empty")
            db.set_media_ocr(conn, frame["id"], text=text)
            done += 1
        except Exception as exc:
            db.set_media_ocr(conn, frame["id"], error=str(exc)[:200])
            err += 1
        if (i + 1) % _PROGRESS_EVERY == 0:
            log.info(
                "item %s: frameocr %d/%d", item_id, i + 1, len(frames)
            )
    db.patch_item_meta(
        conn, item_id,
        {"frame_ocr": {"frames_done": done, "frames_error": err}},
    )
    log.info("item %s: frameocr done=%d error=%d", item_id, done, err)
    return FrameOcrResult(item_id, "ok" if done else "failed", done, err)


def run_frameocr(
    conn,
    config: Config,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """OCR frames of all eligible items; returns run stats (FT-1/6)."""
    stats = {"items_done": 0, "items_failed": 0, "items_skipped": 0,
             "frames_done": 0, "frames_error": 0}
    if not config.ocr_cmd:
        log.info("OCR_CMD is not set — skipping frameocr stage")
        print("frameocr: skipped (OCR_CMD is not set)")
        return stats
    items = db.items_for_frameocr(conn, item_id, source_id, limit, force)
    if not items:
        log.info("no items eligible for frame ocr")
        return stats
    for item in items:
        log.info("frameocr item %s: %s", item["id"], item.get("title"))
        result = extract_item_frameocr(conn, item, config, force)
        if result.outcome == "skipped":
            stats["items_skipped"] += 1
        elif result.outcome == "ok":
            stats["items_done"] += 1
            print(f"{item['id']}\tok\tframes={result.frames_done} errors={result.frames_error}")
        else:
            stats["items_failed"] += 1
            print(f"{item['id']}\tfailed\tframes_done={result.frames_done} errors={result.frames_error}")
        stats["frames_done"] += result.frames_done
        stats["frames_error"] += result.frames_error
    return stats
