from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from purecontent.ingest.postmedia import pull_post_media


class _Cfg:
    def __init__(self, media_dir, subscope_media_dir=None):
        self.media_dir = Path(media_dir)
        self.subscope_media_dir = subscope_media_dir


def test_pull_skipped_no_dir(tmp_path) -> None:
    cfg = _Cfg(tmp_path, subscope_media_dir=None)
    stats = pull_post_media(MagicMock(), cfg)
    assert stats == {"pulled": 0, "pull_errors": 0}


def test_pull_missing_src_root(tmp_path) -> None:
    cfg = _Cfg(tmp_path, subscope_media_dir=str(tmp_path / "nope"))
    stats = pull_post_media(MagicMock(), cfg)
    assert stats == {"pulled": 0, "pull_errors": 0}


def test_pull_copies(tmp_path, monkeypatch) -> None:
    from purecontent.ingest import postmedia

    src_root = tmp_path / "ss" / "1"
    src_root.mkdir(parents=True)
    (src_root / "a.jpg").write_bytes(b"img")
    rows = [{"id": 1, "item_id": 7, "path": "1/a.jpg",
             "meta": {"subscope_path": "1/a.jpg"}}]
    monkeypatch.setattr(
        postmedia.db, "media_rows_for_pull", lambda c, s, l: rows
    )
    pulled = []
    monkeypatch.setattr(
        postmedia.db, "mark_media_pulled",
        lambda c, mid, p: pulled.append((mid, p)),
    )
    monkeypatch.setattr(
        postmedia.db, "mark_media_error",
        lambda c, mid, e: pulled.append((mid, "err")),
    )
    cfg = _Cfg(tmp_path / "media", subscope_media_dir=str(tmp_path / "ss"))
    stats = pull_post_media(MagicMock(), cfg)
    assert stats == {"pulled": 1, "pull_errors": 0}
    assert (tmp_path / "media" / "tg" / "7" / "a.jpg").read_bytes() == b"img"
    assert pulled == [(1, "tg/7/a.jpg")]
