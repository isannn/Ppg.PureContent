from __future__ import annotations

from purecontent.ingest.digest import build_digest_text


def test_build_digest_text() -> None:
    posts = [
        {"msg_id": 1, "text": "первый", "published_at": "t1"},
        {"msg_id": 2, "text": "второй", "published_at": "t2"},
        {"msg_id": 3, "text": None, "published_at": "t3"},
    ]
    text = build_digest_text(posts, "@chan", "2026-01-02")
    assert text.startswith("# digest @chan 2026-01-02")
    assert "первый" in text and "второй" in text
    assert "None" not in text
    assert "\n\n---\n\n" in text


def test_parser_digest_and_kind() -> None:
    from purecontent.cli import build_parser

    p = build_parser()
    a = p.parse_args(["digest", "--source", "9"])
    assert a.command == "digest" and a.source_id == 9
    a = p.parse_args(["digest", "--date", "2026-01-01", "--force"])
    assert a.date == "2026-01-01" and a.force
    a = p.parse_args(["summarize", "--kind", "post"])
    assert a.kind == "post"
