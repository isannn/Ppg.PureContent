"""Book chapter extraction: text layer + TOC -> chapter chunks (FR-007).

Per format: pdf via pypdf outline, epub via OPF spine, fb2 via
<section> elements. Scanned PDFs without a text layer are flagged
needs_ocr (OCR itself is out of scope).
"""

from __future__ import annotations

import logging
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .. import db
from ..config import Config

log = logging.getLogger(__name__)

MIN_TEXT_CHARS = 100  # below this the document counts as having no text layer
_FB2_NS = {"fb": "http://www.gribuser.ru/xml/fictionbook/2.0"}
_OPF_NS = "http://www.idpf.org/2007/opf"
_CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
_PAGE_NUM_RE = re.compile(r"^\s*\d{1,4}\s*$")
_WS_RE = re.compile(r"[ \t]+")
_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


class ChaptersError(RuntimeError):
    """Per-item extraction failure."""


class NeedsOcr(RuntimeError):
    """Document has no usable text layer (scanned PDF etc.)."""


@dataclass(frozen=True)
class Chapter:
    heading: str | None
    text: str
    meta: dict[str, Any] = field(default_factory=dict)


def clean_page_text(text: str) -> str:
    """Drop page-number lines, collapse horizontal whitespace (FT-4)."""
    lines = [
        _WS_RE.sub(" ", ln).strip()
        for ln in text.splitlines()
        if not _PAGE_NUM_RE.match(ln.strip())
    ]
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


# --- pdf -------------------------------------------------------------------


def _outline_flat(outline: Any, reader: Any) -> list[tuple[str, int]]:
    """Flatten pypdf outline into (title, page_index) pairs."""
    flat: list[tuple[str, int]] = []
    for node in outline if isinstance(outline, list) else [outline]:
        if isinstance(node, list):
            flat.extend(_outline_flat(node, reader))
        else:
            try:
                flat.append(
                    (node.title, reader.get_destination_page_number(node))
                )
            except Exception:
                continue
    return flat


def chapters_pdf(path: Path) -> list[Chapter]:
    """PDF chapters via outline; no outline -> one chapter (FT-3)."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise ChaptersError(f"pdf open failed: {exc}") from exc
    n_pages = len(reader.pages)
    if n_pages == 0:
        raise ChaptersError("pdf has no pages")
    try:
        outline = _outline_flat(reader.outline, reader)
    except Exception:
        outline = []
    if not outline:
        outline = [(None, 0)]
    chapters: list[Chapter] = []
    for i, (title, start) in enumerate(outline):
        end = outline[i + 1][1] if i + 1 < len(outline) else n_pages
        texts = []
        for p in range(max(0, start), min(end, n_pages)):
            try:
                texts.append(reader.pages[p].extract_text() or "")
            except Exception:
                continue
        body = clean_page_text(" ".join(texts))
        chapters.append(
            Chapter(
                heading=title,
                text=body,
                meta={"page_start": start, "page_end": end - 1},
            )
        )
    if sum(len(c.text) for c in chapters) < MIN_TEXT_CHARS:
        raise NeedsOcr("pdf has no text layer")
    return [c for c in chapters if c.text]


# --- epub ------------------------------------------------------------------


class _TextHTML(HTMLParser):
    """Collect text nodes from xhtml."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _xhtml_text(raw: bytes) -> str:
    parser = _TextHTML()
    parser.feed(raw.decode("utf-8", errors="replace"))
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def _opf_path(zf: zipfile.ZipFile) -> str:
    try:
        container = ET.fromstring(zf.read("META-INF/container.xml"))
        rootfile = container.find(
            f".//{{{_CONTAINER_NS}}}rootfile"
        )
        return rootfile.get("full-path")
    except Exception:
        name = next(
            (n for n in zf.namelist() if n.lower().endswith(".opf")), None
        )
        if not name:
            raise ChaptersError("epub: no OPF found")
        return name


def chapters_epub(path: Path) -> list[Chapter]:
    """epub spine documents -> chapters (FT-3)."""
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ChaptersError(f"epub open failed: {exc}") from exc
    with zf:
        opf_path = _opf_path(zf)
        opf_dir = str(Path(opf_path).parent).replace("\\", "/")
        opf = ET.fromstring(zf.read(opf_path))
        manifest = {
            n.get("id"): n.get("href")
            for n in opf.iter(f"{{{_OPF_NS}}}item")
        }
        spine = [
            n.get("idref")
            for n in opf.iter(f"{{{_OPF_NS}}}itemref")
        ]
        chapters: list[Chapter] = []
        for idref in spine:
            href = manifest.get(idref)
            if not href:
                continue
            full = f"{opf_dir}/{href}" if opf_dir != "." else href
            try:
                body = _xhtml_text(zf.read(full))
            except KeyError:
                continue
            if body:
                chapters.append(
                    Chapter(heading=Path(href).stem, text=body, meta={})
                )
    if not chapters:
        raise ChaptersError("epub: empty spine")
    return chapters


# --- fb2 -------------------------------------------------------------------


def chapters_fb2(path: Path) -> list[Chapter]:
    """fb2 <section> elements -> chapters (FT-3)."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ChaptersError(f"fb2 read failed: {exc}") from exc
    if path.name.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(path) as zf:
                name = next(
                    (n for n in zf.namelist() if n.lower().endswith(".fb2")), None
                )
                if not name:
                    raise ChaptersError("fb2.zip without .fb2")
                raw = zf.read(name)
        except zipfile.BadZipFile as exc:
            raise ChaptersError(f"fb2 zip failed: {exc}") from exc
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ChaptersError(f"fb2 parse failed: {exc}") from exc

    def section_text(section: ET.Element) -> str:
        parts = [
            "".join(p.itertext()).strip()
            for p in section.iter(f"{{{_FB2_NS['fb']}}}p")
        ]
        return re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()

    def section_title(section: ET.Element) -> str | None:
        node = section.find(f"fb:title", _FB2_NS)
        if node is None:
            return None
        return " ".join("".join(node.itertext()).split()) or None

    body = root.find("fb:body", _FB2_NS)
    if body is None:
        raise ChaptersError("fb2: no body")
    sections = [
        s for s in body if s.tag == f"{{{_FB2_NS['fb']}}}section"
    ]
    if not sections:
        text = section_text(body)
        if not text:
            raise ChaptersError("fb2: no text")
        return [Chapter(heading=None, text=text)]
    chapters = [
        Chapter(heading=section_title(s), text=section_text(s), meta={})
        for s in sections
    ]
    out = [c for c in chapters if c.text]
    if not out:
        raise ChaptersError("fb2: sections empty")
    return out


_CHAPTER_BY_EXT = {
    ".pdf": chapters_pdf,
    ".epub": chapters_epub,
    ".fb2": chapters_fb2,
}


def extract_chapters(path: Path, ext: str) -> list[Chapter]:
    """Dispatch chapter extraction by file extension."""
    parser = _CHAPTER_BY_EXT.get(ext.lower())
    if parser is None:
        raise ChaptersError(f"unsupported format: {ext}")
    return parser(path)


# --- orchestration ----------------------------------------------------------


@dataclass(frozen=True)
class ChapterResult:
    item_id: int
    outcome: str  # ok | failed | needs_ocr | skipped
    chunks: int = 0
    error: str | None = None


def extract_item_chapters(conn, item: dict[str, Any], config: Config) -> ChapterResult:
    """Extract one book item's chapters; never raises (per-item failure)."""
    item_id = item["id"]
    ext = (item.get("meta") or {}).get("ext", "")
    path = Path(item["path"])
    if ext in (".mobi", ".djvu"):
        log.info("item %s: unsupported format %s — skipped", item_id, ext)
        return ChapterResult(item_id, "skipped", error=f"unsupported {ext}")
    db.set_item_extracting(conn, item_id)
    try:
        chapters = extract_chapters(path, ext)
        rows = [
            {"seq": i, "heading": c.heading, "text": c.text, "meta": c.meta}
            for i, c in enumerate(chapters)
        ]
        db.replace_chapter_chunks(
            conn, item_id, rows, "extracted",
            {"extract": {"format": ext, "chapters": len(rows)}},
        )
        log.info("item %s: %d chapters via %s", item_id, len(rows), ext)
        return ChapterResult(item_id, "ok", len(rows))
    except NeedsOcr:
        db.replace_chapter_chunks(
            conn, item_id, [], "needs_ocr",
            {"extract": {"format": ext, "note": "no text layer"}},
        )
        log.info("item %s: no text layer -> needs_ocr", item_id)
        return ChapterResult(item_id, "needs_ocr")
    except Exception as exc:
        db.fail_item_extract(conn, item_id, "extract", str(exc))
        return ChapterResult(item_id, "failed", error=str(exc))


def run_chapters(
    conn,
    config: Config,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """Extract chapters for all eligible book items; returns run stats."""
    items = db.items_for_chapters(
        conn, item_id, source_id, limit, force,
        auto_process=config.auto_process,
    )
    stats = {
        "items_done": 0, "items_failed": 0,
        "items_needs_ocr": 0, "items_skipped": 0, "chunks_total": 0,
    }
    if not items:
        log.info("no items eligible for chapter extraction")
        return stats
    for item in items:
        log.info("chapters item %s: %s", item["id"], item.get("title"))
        result = extract_item_chapters(conn, item, config)
        if result.outcome == "skipped":
            stats["items_skipped"] += 1
            print(f"{item['id']}\tskipped\t{result.error}")
            continue
        if result.outcome == "needs_ocr":
            stats["items_needs_ocr"] += 1
            print(f"{item['id']}\tneeds_ocr")
            continue
        if result.outcome == "failed":
            stats["items_failed"] += 1
            log.error("item %s failed: %s", item["id"], result.error)
            print(f"{item['id']}\tfailed\t{result.error}")
            continue
        stats["items_done"] += 1
        stats["chunks_total"] += result.chunks
        print(f"{result.item_id}\tok\tchapters={result.chunks}")
    return stats
