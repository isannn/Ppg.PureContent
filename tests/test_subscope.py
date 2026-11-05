from __future__ import annotations

from datetime import datetime, timezone

from purecontent.ingest.subscope import map_post, map_source, post_title


def test_map_source_username() -> None:
    ref, title, meta = map_source(
        {"id": 5, "type": "channel", "username": "chan", "title": "Chan", "participants": 100}
    )
    assert ref == "@chan" and title == "Chan"
    assert meta["tg_source_id"] == 5 and meta["type"] == "channel"


def test_map_source_no_username() -> None:
    ref, _, _ = map_source({"id": 5, "type": "group", "username": None, "title": "G", "participants": 1})
    assert ref == "5"


def test_post_title_first_line() -> None:
    assert post_title("\n\nFirst line\nsecond", 9) == "First line"
    assert post_title(None, 9) == "post 9"
    assert post_title("x" * 200, 9) == "x" * 120


def test_map_post() -> None:
    item = map_post({
        "msg_id": 42, "date": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "text": "Hello\nworld", "views": 10, "reply_to_msg_id": None,
        "grouped_id": 7, "media": [{"type": "photo", "path": "m/1.jpg"}],
    })
    assert item["ext_id"] == "42"
    assert item["title"] == "Hello"
    assert item["meta"]["grouped_id"] == 7
    assert item["meta"]["media"][0]["type"] == "photo"
    assert item["text"] == "Hello\nworld"


def test_parser_import() -> None:
    from purecontent.cli import build_parser

    args = build_parser().parse_args(["import", "subscope"])
    assert args.command == "import" and args.import_cmd == "subscope"
    args2 = build_parser().parse_args(["import", "subscope", "5"])
    assert args2.source_id == 5


def test_is_noisy() -> None:
    from purecontent.ingest.subscope import is_noisy

    assert is_noisy({"text": "[service] MessageActionChannelCreate"}) == "service"
    assert is_noisy({"text": "hi"}) == "short"
    assert is_noisy({"text": "hi", "media": [{"type": "photo"}]}) is None
    assert is_noisy({"text": "https://x.com/abc"}) == "url-only"
    assert is_noisy({"text": "нормальный длинный пост про физику и механику"}) is None
