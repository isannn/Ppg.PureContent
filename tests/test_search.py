from __future__ import annotations

from purecontent.cli import build_parser


def test_parser_search() -> None:
    p = build_parser()
    a = p.parse_args(["search", "второй закон"])
    assert a.command == "search" and a.query == "второй закон"
    a = p.parse_args(
        ["search", "q", "--kind", "post_text", "--limit", "5",
         "--source", "9", "--item-kind", "post"]
    )
    assert a.kind == "post_text" and a.limit == 5
    assert a.source_id == 9 and a.item_kind == "post"


def test_schema_has_tsv() -> None:
    sql = open("db/schema.sql", encoding="utf-8").read()
    assert "tsv" in sql and "GIN" in sql and "tsvector" in sql
