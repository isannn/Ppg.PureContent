from __future__ import annotations

from datetime import datetime, timezone

import pytest

from purecontent.export import (
    ExportError,
    build_dump,
    fetch_items,
)


class _FakeCursor:
    def __init__(self, rows, cols):
        self._rows = rows
        self.description = cols

    def fetchall(self):
        return self._rows


class _FakeConn:
    """Returns canned item rows; captures SQL for assertions."""

    def __init__(self, rows=None):
        self.rows = rows or []
        self.last_sql = None
        self.last_params = None

    def execute(self, sql, params=()):
        self.last_sql, self.last_params = sql, list(params)
        return _FakeCursor(self.rows, [])


def _item_row():
    return (
        7, "post", "42", "T", "A", "ru", None, None,
        datetime(2026, 1, 1, tzinfo=timezone.utc), None, None, None,
        "new", {"views": 5}, 3, "tg_channel", "@chan",
    )


def test_fetch_items_filters() -> None:
    conn = _FakeConn()
    fetch_items(conn, item_id=7, source_id=3, kind="post",
                status="new", limit=5)
    sql, params = conn.last_sql, conn.last_params
    assert "i.id = %s" in sql and "i.source_id = %s" in sql
    assert "i.kind = %s" in sql and "i.status = %s" in sql
    assert "LIMIT %s" in sql
    assert params == [7, 3, "post", "new", 5]


def test_fetch_items_maps() -> None:
    conn = _FakeConn([_item_row()])
    items = fetch_items(conn)
    assert items[0]["id"] == 7 and items[0]["kind"] == "post"
    assert items[0]["source"] == {"id": 3, "kind": "tg_channel", "ref": "@chan"}


def test_fetch_items_bad_kind() -> None:
    conn = _FakeConn()
    with pytest.raises(ExportError, match="unknown kind"):
        fetch_items(conn, kind="bogus")


def test_build_dump_structure() -> None:
    items = [{"id": 1, "kind": "post", "ext_id": "1", "title": "t",
              "meta": {}, "source": {"id": 1}, "status": "new"}]
    children = {
        "chunks": {1: [{"seq": 0, "kind": "post_text", "text": "hi"}]},
        "summaries": {1: [{"level": "item", "text": "s"}]},
        "media": {},
    }
    dump = build_dump(items, children,
                      exported_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert dump["exported_at"] == "2026-01-01T00:00:00+00:00"
    assert dump["items"][0]["chunks"][0]["text"] == "hi"
    assert dump["items"][0]["media"] == []
