from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from purecontent.extract.ocr import (
    OcrError,
    render_pages,
    run_ocr_cmd,
)


def _pdf(path: Path, pages: int = 2) -> Path:
    import pymupdf

    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=300, height=400)
    doc.save(str(path))
    return path


def test_render_pages(tmp_path: Path) -> None:
    pdf = _pdf(tmp_path / "scan.pdf", 3)
    out_dir = tmp_path / "ocr"
    pages = render_pages(pdf, out_dir, dpi=72)
    assert len(pages) == 3
    assert all(p.suffix == ".png" and p.exists() for p in pages)
    # reuse: files are not re-rendered
    again = render_pages(pdf, out_dir, dpi=72)
    assert again == pages


def test_render_pages_broken(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"junk")
    with pytest.raises(OcrError, match="open failed"):
        render_pages(bad, tmp_path / "ocr")


def test_run_ocr_cmd_stdout(tmp_path: Path) -> None:
    img = tmp_path / "page-0000.png"
    img.write_bytes(b"png")
    cmd = f'{sys.executable} -c "print(\'hello ocr\')" {{image}}'
    assert run_ocr_cmd(cmd, img) == "hello ocr\n"


def test_run_ocr_cmd_out_file(tmp_path: Path) -> None:
    img = tmp_path / "page-0000.png"
    img.write_bytes(b"png")
    cmd = (
        f'{sys.executable} -c "import sys; '
        f'open(sys.argv[1] + \'.txt\',\'w\').write(\'out text\')" {{out}}'
    )
    assert run_ocr_cmd(cmd, img) == "out text"


def test_run_ocr_cmd_fails(tmp_path: Path) -> None:
    img = tmp_path / "page-0000.png"
    img.write_bytes(b"png")
    cmd = f'{sys.executable} -c "import sys; sys.exit(1)" {{image}}'
    with pytest.raises(OcrError, match="rc=1"):
        run_ocr_cmd(cmd, img)


def test_extract_item_ocr_skipped_no_cmd() -> None:
    from purecontent.extract.ocr import extract_item_ocr

    cfg = MagicMock(ocr_cmd=None)
    r = extract_item_ocr(MagicMock(), {"id": 1, "path": "x.pdf"}, cfg)
    assert r.outcome == "skipped" and "OCR_CMD" in r.error
