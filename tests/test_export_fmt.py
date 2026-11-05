from __future__ import annotations

import json

from purecontent.export import (
    build_consumer_dump,
    format_cn,
    format_ig,
    read_watermark,
    write_watermark,
)


def _items():
    return [
        {
            "id": 1, "kind": "post", "source": {"ref": "@c"},
            "published_at": "t", "chunks": [{"text": "post text"}],
            "summaries": [{"level": "item", "text": "summ"}],
        },
        {
            "id": 2, "kind": "book", "source": {"ref": "lib"},
            "published_at": "t2",
            "title": "Physics", "lang": "ru",
            "chunks": [
                {"seq": 0, "heading": "h1", "text": "c0"},
                {"seq": 1, "heading": "h2", "text": "c1"},
            ],
            "summaries": [
                {"level": "section", "seq": 0, "text": "s0"},
                {"level": "item", "text": "book summ"},
            ],
        },
    ]


def test_format_ig() -> None:
    rows = format_ig(_items())
    assert len(rows) == 2
    assert rows[0]["text"] == "post text" and rows[0]["summary"] == "summ"
    assert rows[1]["kind"] == "book" and rows[1]["summary"] == "book summ"


def test_format_cn_filters_posts() -> None:
    rows = format_cn(_items())
    assert len(rows) == 1 and rows[0]["id"] == 2
    assert rows[0]["sections"][1]["heading"] == "h2"
    assert rows[0]["sections"][0]["summary"] == "s0"


def test_watermark_io(tmp_path) -> None:
    p = str(tmp_path / "w.json")
    assert read_watermark(p) is None
    write_watermark(p, "2026-01-01T00:00:00+00:00")
    assert read_watermark(p) == "2026-01-01T00:00:00+00:00"


def test_build_consumer_dump_bad() -> None:
    import pytest

    with pytest.raises(Exception):
        build_consumer_dump([], "nope")


def test_parser_export_flags() -> None:
    from purecontent.cli import build_parser

    p = build_parser()
    a = p.parse_args(["export", "--since", "2026-01-01", "--format", "ig",
                      "--watermark", "w.json"])
    assert a.since == "2026-01-01" and a.format == "ig"
    assert a.watermark == "w.json"
