from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from purecontent.ingest.books import (
    BookError,
    build_item,
    canonical_root,
    isbn_of,
    meta_epub,
    meta_fb2,
    meta_filename,
    scan_files,
    sha256_of,
)


# --- fixtures --------------------------------------------------------------


def _epub(path: Path, title="T", author="A", lang="en", ident="9781234567890") -> Path:
    opf = f"""<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <metadata><dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>
  <dc:language>{lang}</dc:language><dc:identifier>{ident}</dc:identifier></metadata>
</package>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("content.opf", opf)
        zf.writestr("text/ch1.xhtml", "<html/>")
    return path


def _fb2(path: Path, title="Книга", first="Иван", last="Иванов", lang="ru") -> Path:
    xml = f"""<?xml version="1.0"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">
  <description><title-info>
    <author><first-name>{first}</first-name><last-name>{last}</last-name></author>
    <book-title>{title}</book-title><lang>{lang}</lang>
  </title-info></description><body/></FictionBook>"""
    path.write_text(xml, encoding="utf-8")
    return path


# --- primitives ------------------------------------------------------------


def test_canonical_root(tmp_path: Path) -> None:
    assert canonical_root(str(tmp_path) + "/") == str(tmp_path)


def test_sha256_of(tmp_path: Path) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(b"hello")
    assert sha256_of(f) == (
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    )


def test_isbn_of() -> None:
    assert isbn_of("book 978-5-17-123456-7 x") == "9785171234567"
    assert isbn_of("no isbn here") is None
    assert isbn_of(None) is None


def test_meta_filename_author_title(tmp_path: Path) -> None:
    meta = meta_filename(tmp_path / "Бугаенко - Elegant Objects.pdf")
    assert meta["author"] == "Бугаенко" and meta["title"] == "Elegant Objects"


def test_meta_filename_title_author(tmp_path: Path) -> None:
    meta = meta_filename(tmp_path / "Clean Code (Martin).epub")
    assert meta["title"] == "Clean Code" and meta["author"] == "Martin"


def test_meta_filename_plain(tmp_path: Path) -> None:
    meta = meta_filename(tmp_path / "some_book_v2.mobi")
    assert meta["title"] == "some book v2" and meta["author"] is None


# --- format parsers --------------------------------------------------------


def test_meta_epub(tmp_path: Path) -> None:
    path = _epub(tmp_path / "b.epub", title="My Book", author="Smith", lang="en")
    meta = meta_epub(path)
    assert meta["title"] == "My Book"
    assert meta["author"] == "Smith"
    assert meta["lang"] == "en"
    assert meta["isbn"] == "9781234567890"


def test_meta_epub_broken(tmp_path: Path) -> None:
    path = tmp_path / "bad.epub"
    path.write_bytes(b"not a zip")
    with pytest.raises(BookError):
        meta_epub(path)


def test_meta_fb2(tmp_path: Path) -> None:
    path = _fb2(tmp_path / "b.fb2", title="Книга", first="Иван", last="Иванов")
    meta = meta_fb2(path)
    assert meta["title"] == "Книга"
    assert meta["author"] == "Иван Иванов"
    assert meta["lang"] == "ru"


def test_meta_pdf_missing_dep_or_broken(tmp_path: Path) -> None:
    path = tmp_path / "x.pdf"
    path.write_bytes(b"%PDF-garbage")
    from purecontent.ingest.books import meta_pdf

    with pytest.raises(BookError):
        meta_pdf(path)


# --- scan_files / build_item -----------------------------------------------


def test_scan_files_filters_exts(tmp_path: Path) -> None:
    (tmp_path / "a.epub").write_bytes(b"x")
    (tmp_path / "b.txt").write_bytes(b"x")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.PDF").write_bytes(b"x")
    found = {p.name for p in scan_files(tmp_path)}
    assert found == {"a.epub", "c.PDF"}


def test_build_item_epub(tmp_path: Path) -> None:
    (tmp_path / "lib").mkdir()
    path = _epub(tmp_path / "lib" / "b.epub")
    item = build_item(path, tmp_path / "lib")
    assert item["ext_id"] == "b.epub"
    assert item["title"] == "T"  # from _epub fixture default
    assert item["sha256"]
    assert item["size_bytes"] > 0
    assert item["meta"]["ext"] == ".epub"


def test_build_item_filename_fallback(tmp_path: Path) -> None:
    path = tmp_path / "root" / "Author - Book.mobi"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"data")
    item = build_item(path, tmp_path / "root")
    assert item["title"] == "Book" and item["author"] == "Author"


def test_build_item_empty(tmp_path: Path) -> None:
    path = tmp_path / "empty.fb2"
    path.write_bytes(b"")
    with pytest.raises(BookError, match="empty"):
        build_item(path, tmp_path)


# --- CLI parser (task-18) --------------------------------------------------


def test_parser_roots() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(["roots", "add", "/books/main"])
    assert args.command == "roots" and args.roots_cmd == "add"
    assert args.path == "/books/main"
    args2 = build_parser().parse_args(["roots", "remove", "3"])
    assert args2.roots_cmd == "remove" and args2.root_id == 3


def test_parser_scan() -> None:
    from purecontent.cli import build_parser

    assert build_parser().parse_args(["scan"]).root_id is None
    assert build_parser().parse_args(["scan", "2"]).root_id == 2
