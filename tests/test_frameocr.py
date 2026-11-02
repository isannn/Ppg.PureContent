from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from purecontent.extract import frameocr
from purecontent.extract.frameocr import extract_item_frameocr


class _Cfg:
    def __init__(self, media_dir, ocr_cmd="cmd"):
        self.media_dir = Path(media_dir)
        self.ocr_cmd = ocr_cmd
        self.ocr_timeout_sec = 30


def test_skipped_no_cmd(tmp_path) -> None:
    cfg = _Cfg(tmp_path, ocr_cmd=None)
    r = extract_item_frameocr(MagicMock(), {"id": 1}, cfg)
    assert r.outcome == "skipped"


def test_skipped_no_frames(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(frameocr.db, "frames_for_item", lambda c, i, force=False: [])
    cfg = _Cfg(tmp_path)
    r = extract_item_frameocr(MagicMock(), {"id": 1}, cfg)
    assert r.outcome == "skipped"


def test_ok_and_missing(tmp_path, monkeypatch) -> None:
    f_ok = tmp_path / "f1.png"
    f_ok.write_bytes(b"png")
    frames = [
        {"id": 1, "path": "f1.png"},
        {"id": 2, "path": "gone.png"},
    ]
    monkeypatch.setattr(frameocr.db, "frames_for_item", lambda c, i, force=False: frames)
    calls = []
    monkeypatch.setattr(
        frameocr.db, "set_media_ocr",
        lambda c, mid, text=None, error=None: calls.append((mid, text, error)),
    )
    monkeypatch.setattr(frameocr.db, "patch_item_meta", lambda c, i, m: None)
    monkeypatch.setattr(
        frameocr, "run_ocr_cmd",
        lambda cmd, path, t: "slide text" if path.name == "f1.png" else "",
    )
    cfg = _Cfg(tmp_path)
    r = extract_item_frameocr(MagicMock(), {"id": 1}, cfg)
    assert r.outcome == "ok" and r.frames_done == 1 and r.frames_error == 1
    assert calls[0] == (1, "slide text", None)
    assert calls[1][2] == "missing file"


def test_all_failed(tmp_path, monkeypatch) -> None:
    frames = [{"id": 1, "path": "gone.png"}]
    monkeypatch.setattr(frameocr.db, "frames_for_item", lambda c, i, force=False: frames)
    monkeypatch.setattr(frameocr.db, "set_media_ocr", lambda c, mid, text=None, error=None: None)
    monkeypatch.setattr(frameocr.db, "patch_item_meta", lambda c, i, m: None)
    cfg = _Cfg(tmp_path)
    r = extract_item_frameocr(MagicMock(), {"id": 1}, cfg)
    assert r.outcome == "failed" and r.frames_error == 1
