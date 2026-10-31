from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from purecontent.extract.chapters import (
    ChaptersError,
    NeedsOcr,
    chapters_epub,
    chapters_fb2,
    chapters_pdf,
    clean_page_text,
    extract_chapters,
)


def _epub(path: Path, docs: list[tuple[str, str]]) -> Path:
    """Build a minimal epub with spine documents."""
    items = "".join(
        f'<item id="i{i}" href="d{i}.xhtml" media-type="application/xhtml+xml"/>'
        for i in range(len(docs))
    )
    spine = "".join(f'<itemref idref="i{i}"/>' for i in range(len(docs)))
    opf = f"""<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf">
<manifest>{items}</manifest><spine>{spine}</spine></package>"""
    container = """<?xml version="1.0"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        for i, (_name, body) in enumerate(docs):
            zf.writestr(
                f"OEBPS/d{i}.xhtml",
                f"<html><body><p>{body}</p></body></html>",
            )
    return path


def _fb2(path: Path, sections: list[tuple[str, str]]) -> Path:
    secs = "".join(
        f"<section><title><p>{t}</p></title><p>{body}</p></section>"
        for t, body in sections
    )
    path.write_text(
        f'<?xml version="1.0"?><FictionBook '
        f'xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        f"<body>{secs}</body></FictionBook>",
        encoding="utf-8",
    )
    return path


# --- clean_page_text -------------------------------------------------------


def test_clean_page_text_page_numbers() -> None:
    assert clean_page_text("intro\n  42 \nmore text\n7\nend") == (
        "intro more text end"
    )


def test_clean_page_text_whitespace() -> None:
    assert clean_page_text("a   b\n\n c") == "a b c"


# --- fb2 -------------------------------------------------------------------


def test_chapters_fb2_sections(tmp_path: Path) -> None:
    path = _fb2(
        tmp_path / "b.fb2",
        [("Глава 1", "Текст первой"), ("Глава 2", "Текст второй")],
    )
    chapters = chapters_fb2(path)
    assert len(chapters) == 2
    assert chapters[0].heading == "Глава 1"
    assert "первой" in chapters[0].text


def test_chapters_fb2_no_sections(tmp_path: Path) -> None:
    path = tmp_path / "b.fb2"
    path.write_text(
        '<?xml version="1.0"?><FictionBook '
        'xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        "<body><p>plain text</p></body></FictionBook>",
        encoding="utf-8",
    )
    chapters = chapters_fb2(path)
    assert len(chapters) == 1 and "plain" in chapters[0].text


# --- epub ------------------------------------------------------------------


def test_chapters_epub_spine(tmp_path: Path) -> None:
    path = _epub(
        tmp_path / "b.epub",
        [("ch1.xhtml", "chapter one text"), ("ch2.xhtml", "chapter two text")],
    )
    chapters = chapters_epub(path)
    assert len(chapters) == 2
    assert chapters[0].heading == "d0"
    assert "one text" in chapters[0].text


def test_chapters_epub_broken(tmp_path: Path) -> None:
    path = tmp_path / "bad.epub"
    path.write_bytes(b"junk")
    with pytest.raises(ChaptersError):
        chapters_epub(path)


# --- pdf -------------------------------------------------------------------


def _pdf_with_text(path: Path, text: str, with_outline: bool) -> Path:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    if with_outline:
        writer.add_outline_item("Chapter 1", 0)
        writer.add_outline_item("Chapter 2", 1)
    writer.add_metadata({"/Title": "Book"})
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def test_chapters_pdf_no_text_needs_ocr(tmp_path: Path) -> None:
    path = _pdf_with_text(tmp_path / "b.pdf", "", with_outline=True)
    with pytest.raises(NeedsOcr):
        chapters_pdf(path)


def test_chapters_pdf_open_broken(tmp_path: Path) -> None:
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"not pdf")
    with pytest.raises(ChaptersError):
        chapters_pdf(path)


# --- dispatch --------------------------------------------------------------


def test_extract_chapters_unsupported(tmp_path: Path) -> None:
    path = tmp_path / "b.mobi"
    path.write_bytes(b"x")
    with pytest.raises(ChaptersError, match="unsupported"):
        extract_chapters(path, ".mobi")
