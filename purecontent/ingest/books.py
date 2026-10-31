"""Book library scan: filesystem roots -> catalog items (FR-006).

Walks registered roots for pdf/epub/fb2/djvu/mobi files, extracts
best-effort metadata, hashes contents for dedup, inserts book items
incrementally (existing ext_ids are skipped like FR-002).
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterator

log = logging.getLogger(__name__)

BOOK_EXTS = {".pdf", ".epub", ".fb2", ".djvu", ".mobi"}
HASH_CHUNK = 1 << 20      # 1 MiB streaming reads
PROGRESS_EVERY = 200

_ISBN_RE = re.compile(r"97[89][\d\- ]{9,14}\d")
_AUTHOR_TITLE_RE = re.compile(r"^(.{2,80}?)\s+-\s+(.{2,200})$")
_TITLE_AUTHOR_RE = re.compile(r"^(.{2,200}?)\s*\((.{2,80}?)\)\s*$")

_OPF_NS = {
    "dc": "http://purl.org/dc/elements/1.1/",
    "opf": "http://www.idpf.org/2007/opf",
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
}
_FB2_NS = {"fb": "http://www.gribuser.ru/xml/fictionbook/2.0"}


class BookError(RuntimeError):
    """Per-file scan failure — counted in files_error, never fatal."""


def canonical_root(path: str) -> str:
    """Normalize a root path for sources.ref (FT-1)."""
    return os.path.normpath(os.path.abspath(path))


def scan_files(root: Path) -> Iterator[Path]:
    """Yield book files under root, sorted, filtered by extension."""
    seen = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if Path(name).suffix.lower() in BOOK_EXTS:
                seen += 1
                if seen % PROGRESS_EVERY == 0:
                    log.info("scan progress: %d files", seen)
                yield Path(dirpath) / name


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(HASH_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def isbn_of(text: str | None) -> str | None:
    """First plausible ISBN-13 in text (97x prefix, 13 digits)."""
    if not text:
        return None
    for match in _ISBN_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) == 13:
            return digits
    return None


def meta_filename(path: Path) -> dict[str, Any]:
    """Filename heuristics: 'Author - Title', 'Title (Author)', else name."""
    stem = re.sub(r"[_]+", " ", path.stem).strip()
    meta: dict[str, Any] = {"title": stem, "author": None, "lang": None,
                            "isbn": isbn_of(stem), "pages": None}
    m = _AUTHOR_TITLE_RE.match(stem)
    if m:
        meta["author"], meta["title"] = m.group(1).strip(), m.group(2).strip()
        return meta
    m = _TITLE_AUTHOR_RE.match(stem)
    if m:
        meta["title"], meta["author"] = m.group(1).strip(), m.group(2).strip()
    return meta


def _dc_text(root: ET.Element, tag: str) -> str | None:
    node = root.find(f".//dc:{tag}", _OPF_NS)
    return node.text.strip() if node is not None and node.text else None


def meta_epub(path: Path) -> dict[str, Any]:
    """epub = zip with OPF package doc holding Dublin Core metadata."""
    try:
        with zipfile.ZipFile(path) as zf:
            opf_name = next(
                (n for n in zf.namelist() if n.lower().endswith(".opf")), None
            )
            if not opf_name:
                raise BookError("epub has no .opf")
            root = ET.fromstring(zf.read(opf_name))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise BookError(f"epub parse failed: {exc}") from exc
    ident = _dc_text(root, "identifier")
    title = _dc_text(root, "title")
    return {
        "title": title,
        "author": _dc_text(root, "creator"),
        "lang": _dc_text(root, "language"),
        "isbn": isbn_of(ident) or isbn_of(title),
        "pages": None,
    }


def meta_fb2(path: Path) -> dict[str, Any]:
    """fb2 metadata from FictionBook xml (also handles .fb2 inside zip)."""
    try:
        if path.suffix.lower() == ".zip" or path.name.lower().endswith(".fb2.zip"):
            with zipfile.ZipFile(path) as zf:
                name = next(
                    (n for n in zf.namelist() if n.lower().endswith(".fb2")), None
                )
                if not name:
                    raise BookError("fb2.zip without .fb2 inside")
                raw = zf.read(name)
        else:
            raw = path.read_bytes()
        root = ET.fromstring(raw)
    except (zipfile.BadZipFile, OSError, ET.ParseError) as exc:
        raise BookError(f"fb2 parse failed: {exc}") from exc

    def fb(tag: str) -> str | None:
        node = root.find(f".//fb:{tag}", _FB2_NS)
        return node.text.strip() if node is not None and node.text else None

    first = fb("first-name") or ""
    last = fb("last-name") or ""
    author = f"{first} {last}".strip() or None
    title = fb("book-title")
    return {
        "title": title,
        "author": author,
        "lang": fb("lang"),
        "isbn": isbn_of(title),
        "pages": None,
    }


def meta_pdf(path: Path) -> dict[str, Any]:
    """PDF docinfo title/author + page count via pypdf."""
    try:
        from pypdf import PdfReader  # lazy: needed only for pdf files

        reader = PdfReader(str(path))
        info = reader.metadata or {}
        title = info.get("/Title") or None
        return {
            "title": title.strip() if title else None,
            "author": (info.get("/Author") or "").strip() or None,
            "lang": None,
            "isbn": isbn_of(title),
            "pages": len(reader.pages),
        }
    except Exception as exc:
        raise BookError(f"pdf parse failed: {exc}") from exc


_META_BY_EXT = {
    ".epub": meta_epub,
    ".fb2": meta_fb2,
    ".pdf": meta_pdf,
}


def build_item(path: Path, root: Path) -> dict[str, Any]:
    """Assemble the catalog row payload for one book file."""
    ext = path.suffix.lower()
    size = path.stat().st_size
    if size == 0:
        raise BookError("empty file")
    sha = sha256_of(path)
    fallback = meta_filename(path)
    try:
        extractor = _META_BY_EXT.get(ext)
        embedded = extractor(path) if extractor else {}
    except BookError:
        raise
    except Exception as exc:
        raise BookError(str(exc)) from exc
    meta = {key: embedded.get(key) or fallback.get(key)
            for key in ("title", "author", "lang", "isbn", "pages")}
    return {
        "ext_id": str(path.relative_to(root)),
        "title": meta["title"],
        "author": meta["author"],
        "lang": meta["lang"],
        "pages": meta["pages"],
        "path": str(path),
        "size_bytes": size,
        "sha256": sha,
        "meta": {"isbn": meta["isbn"], "ext": ext},
    }


# --- orchestration ----------------------------------------------------------


def scan_root(conn, source: dict[str, Any]) -> dict[str, int]:
    """Walk one book_dir source and insert new book items.

    Returns run stats: files_seen, items_new, files_error.
    """
    from .. import db  # deferred: keeps helpers importable without psycopg use

    root = Path(source["ref"])
    if not root.is_dir():
        raise BookError(f"root is not a directory: {root}")
    existing = db.existing_ext_ids(conn, source["id"])
    known_hashes = db.sha256_map(conn)
    stats = {"files_seen": 0, "items_new": 0, "files_error": 0}
    pending: list[dict[str, Any]] = []

    for path in scan_files(root):
        stats["files_seen"] += 1
        ext_id = str(path.relative_to(root))
        if ext_id in existing:
            continue
        try:
            item = build_item(path, root)
        except BookError as exc:
            stats["files_error"] += 1
            log.warning("skipped %s: %s", path, exc)
            continue
        dup_of = known_hashes.get(item["sha256"])
        if dup_of:
            item["meta"]["duplicate_of"] = dup_of
        pending.append(item)
        if len(pending) >= 500:
            stats["items_new"] += db.insert_book_items(conn, source["id"], pending)
            pending.clear()
    if pending:
        stats["items_new"] += db.insert_book_items(conn, source["id"], pending)
    return stats


def run_scan(conn, config, root_id: int | None = None) -> dict[str, int]:
    """Scan all enabled book_dir roots (or one by id); runs audit per root."""
    from .. import db

    if root_id is not None:
        rows = conn.execute(
            "SELECT id, ref, title FROM sources WHERE id = %s AND kind = 'book_dir'",
            (root_id,),
        ).fetchall()
        if not rows:
            raise BookError(f"book_dir source {root_id} not found")
    else:
        rows = conn.execute(
            "SELECT id, ref, title FROM sources "
            "WHERE enabled AND kind = 'book_dir' ORDER BY id"
        ).fetchall()
    totals = {"files_seen": 0, "items_new": 0, "files_error": 0}
    if not rows:
        log.info("no enabled book_dir sources")
        return totals
    for sid, ref, title in rows:
        run_id = db.run_start(conn, "ingest", sid)
        try:
            stats = scan_root(conn, {"id": sid, "ref": ref})
            db.run_finish(conn, run_id, "ok", stats)
            conn.execute(
                "UPDATE sources SET last_seen_at = now() WHERE id = %s", (sid,)
            )
            conn.commit()
            log.info("scan %s: %s", ref, stats)
            print(f"{sid}\t{ref}\tfiles={stats['files_seen']}"
                  f"\tnew={stats['items_new']}\terrors={stats['files_error']}")
            for key in totals:
                totals[key] += stats[key]
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            log.error("scan %s failed: %s", ref, exc)
            print(f"{sid}\t{ref}\tfailed\t{exc}")
    return totals
