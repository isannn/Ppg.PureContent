"""OCR for scanned books: pdf pages -> images -> external OCR (FR-013).

Mirrors the FR-003 transcriber pattern: PureContent renders pages
to PNGs via PyMuPDF, the OCR engine is an external command from
`OCR_CMD` ({image}/{out} placeholders, like PC_TRANSCRIBER_CMD).
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import db
from ..config import Config
from .chapters import MIN_TEXT_CHARS

log = logging.getLogger(__name__)

OCR_DPI = 200
_PROGRESS_EVERY = 10


class OcrError(RuntimeError):
    """Clean per-item OCR failure."""


@dataclass(frozen=True)
class OcrResult:
    item_id: int
    outcome: str  # ok | failed | skipped
    pages: int = 0
    error: str | None = None


def render_pages(pdf_path: Path, out_dir: Path, dpi: int = OCR_DPI) -> list[Path]:
    """Render pdf pages to page-NNNN.png; reuse existing files (FT-5)."""
    import pymupdf

    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as exc:
        raise OcrError(f"pdf open failed: {exc}") from exc
    pages: list[Path] = []
    with doc:
        for i, page in enumerate(doc):
            out = out_dir / f"page-{i:04d}.png"
            if not out.exists():
                try:
                    page.get_pixmap(dpi=dpi).save(str(out))
                except Exception as exc:
                    raise OcrError(f"render page {i} failed: {exc}") from exc
            pages.append(out)
    if not pages:
        raise OcrError("pdf has no pages")
    return pages


def run_ocr_cmd(cmd_tpl: str, image: Path, timeout: int = 120) -> str:
    """Run OCR_CMD template for one page; returns recognized text (FT-4).

    {image} -> page png. If the template has {out}, the engine is
    expected to write `<out>.txt` (tesseract-style) or `<out>`
    itself; otherwise stdout is captured.
    """
    out_base = image.with_suffix("")
    use_out = "{out}" in cmd_tpl
    cmd_str = cmd_tpl.format(image=str(image), out=str(out_base))
    argv = cmd_str if os.name == "nt" else shlex.split(cmd_str)
    proc = subprocess.run(
        argv,
        capture_output=True, text=True, timeout=timeout,
    )
    if proc.returncode != 0:
        raise OcrError(
            f"ocr cmd rc={proc.returncode}: {(proc.stderr or '').strip()[:200]}"
        )
    if use_out:
        for candidate in (out_base.with_suffix(".txt"), out_base):
            if candidate.exists():
                return candidate.read_text(encoding="utf-8", errors="replace")
        raise OcrError("ocr cmd produced no output file")
    return proc.stdout or ""


def extract_item_ocr(conn, item: dict[str, Any], config: Config) -> OcrResult:
    """OCR one needs_ocr book item; never raises (per-item failure)."""
    item_id = item["id"]
    pdf_path = Path(item["path"])
    if not config.ocr_cmd:
        return OcrResult(item_id, "skipped", error="OCR_CMD is not set")
    db.set_item_extracting(conn, item_id)
    ocr_dir = Path(config.media_dir) / "items" / str(item_id) / "ocr"
    try:
        pages = render_pages(pdf_path, ocr_dir)
    except OcrError as exc:
        db.fail_item_extract(conn, item_id, "extract", str(exc))
        return OcrResult(item_id, "failed", error=str(exc))
    texts: list[str] = []
    errors: list[str] = []
    for i, page_png in enumerate(pages):
        try:
            texts.append(run_ocr_cmd(config.ocr_cmd, page_png, config.ocr_timeout_sec))
        except (OcrError, subprocess.TimeoutExpired) as exc:
            errors.append(f"page {i}: {exc}")
        if (i + 1) % _PROGRESS_EVERY == 0:
            log.info("item %s: ocr %d/%d pages", item_id, i + 1, len(pages))
    body = "\n".join(t for t in texts if t).strip()
    if len(body) < MIN_TEXT_CHARS:
        err = f"no text recognized ({len(errors)} page errors)"
        db.fail_item_extract(conn, item_id, "extract", err)
        return OcrResult(item_id, "failed", pages=len(pages), error=err)
    rows = [{
        "seq": 0,
        "heading": item.get("title"),
        "text": body,
        "meta": {"page_start": 0, "page_end": len(pages) - 1},
    }]
    db.replace_chapter_chunks(
        conn, item_id, rows, "extracted",
        {"extract": {
            "format": ".pdf", "ocr": True, "pages": len(pages),
            "errors": errors[:20],
        }},
    )
    log.info("item %s: ocr ok — %d pages, %d chars", item_id, len(pages), len(body))
    return OcrResult(item_id, "ok", len(pages))


def run_ocr(
    conn,
    config: Config,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """OCR all eligible items; returns run stats (FT-2/FT-6)."""
    stats = {"items_done": 0, "items_failed": 0, "items_skipped": 0, "pages_total": 0}
    if not config.ocr_cmd:
        log.info("OCR_CMD is not set — skipping ocr stage")
        print("ocr: skipped (OCR_CMD is not set)")
        return stats
    items = db.items_for_ocr(conn, item_id, source_id, limit, force)
    if not items:
        log.info("no items eligible for ocr")
        return stats
    for item in items:
        log.info("ocr item %s: %s", item["id"], item.get("title"))
        result = extract_item_ocr(conn, item, config)
        if result.outcome == "skipped":
            stats["items_skipped"] += 1
        elif result.outcome == "failed":
            stats["items_failed"] += 1
            print(f"{item['id']}\tfailed\t{result.error}")
        else:
            stats["items_done"] += 1
            stats["pages_total"] += result.pages
            print(f"{item['id']}\tok\tpages={result.pages}")
    return stats
