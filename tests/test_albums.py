from __future__ import annotations

from purecontent.ingest.albums import build_album_text


def test_build_album_text() -> None:
    posts = [
        {"id": 1, "msg_id": 10, "text": "фото 1", "published_at": "t1"},
        {"id": 2, "msg_id": 11, "text": None, "published_at": "t2"},
        {"id": 3, "msg_id": 12, "text": "фото 3", "published_at": "t3"},
    ]
    text = build_album_text(posts, "@chan", "g123")
    assert text.startswith("# album @chan g123")
    assert "фото 1" in text and "фото 3" in text
    assert "None" not in text


def test_parser_album() -> None:
    from purecontent.cli import build_parser

    p = build_parser()
    a = p.parse_args(["album", "--source", "9"])
    assert a.command == "album" and a.source_id == 9
    a = p.parse_args(["album", "--force"])
    assert a.force
