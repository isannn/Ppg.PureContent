"""FR-035: triage state — selections, transitions, process command."""

from __future__ import annotations

import pytest

from purecontent import db
from purecontent import ops


class FakeConn:
    """Captures execute() calls; returns canned rows by SQL substring."""

    def __init__(self, rows_map: dict[str, list] | None = None) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.rows_map = rows_map or {}
        self.commits = 0

    def execute(self, sql: str, params=()):
        self.calls.append((sql, tuple(params or ())))
        for key, rows in self.rows_map.items():
            if key in sql:
                return _Result(rows)
        return _Result([])

    def commit(self) -> None:
        self.commits += 1


class _Result:
    def __init__(self, rows) -> None:
        self.rows = list(rows)
        self.rowcount = len(self.rows)

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


# --- batch selections respect triage (FT-2/FT-3) -------------------------------


def test_extract_batch_inbox_first_picks_only_queued() -> None:
    conn = FakeConn()
    db.items_for_extract(conn, auto_process=False)
    sql = conn.calls[0][0]
    assert "i.triage = 'queued'" in sql


def test_extract_batch_legacy_excludes_only_skipped() -> None:
    conn = FakeConn()
    db.items_for_extract(conn, auto_process=True)
    sql = conn.calls[0][0]
    assert "i.triage != 'skipped'" in sql
    assert "i.triage = 'queued'" not in sql


def test_extract_explicit_item_bypasses_triage() -> None:
    conn = FakeConn()
    db.items_for_extract(conn, item_id=42, auto_process=False)
    sql = conn.calls[0][0]
    assert "triage" not in sql


def test_summarize_batch_inbox_first() -> None:
    conn = FakeConn()
    db.items_for_summarize(conn, kind="video", auto_process=False)
    sql = conn.calls[0][0]
    assert "i.triage = 'queued'" in sql


def test_frames_batch_inbox_first() -> None:
    conn = FakeConn()
    db.items_for_frames(conn, auto_process=False)
    sql = conn.calls[0][0]
    assert "i.triage = 'queued'" in sql


def test_chapters_batch_inbox_first() -> None:
    conn = FakeConn()
    db.items_for_chapters(conn, auto_process=False)
    sql = conn.calls[0][0]
    assert "i.triage = 'queued'" in sql


# --- set_triage / transitions ---------------------------------------------------


def test_set_triage_validates_value() -> None:
    with pytest.raises(ValueError):
        db.set_triage(FakeConn(), [1], "bogus")


def test_set_triage_empty_noop() -> None:
    conn = FakeConn()
    assert db.set_triage(conn, [], "queued") == 0
    assert conn.calls == []


def test_transition_moves_only_inbox_rows() -> None:
    conn = FakeConn({"RETURNING id": [(5,), (9,)]})
    moved = db.triage_inbox_transition(conn, [5, 9, 12], "queued")
    sql, params = conn.calls[0]
    assert "triage = 'inbox'" in sql  # guard — idempotent re-submit
    assert params[0] == "queued"
    assert moved == [5, 9]  # 12 was already triaged elsewhere


def test_transition_rejects_bad_target() -> None:
    with pytest.raises(ValueError):
        db.triage_inbox_transition(FakeConn(), [1], "done")


# --- inbox_page -----------------------------------------------------------------


def test_inbox_page_filters_and_order() -> None:
    conn = FakeConn({"COUNT(*)": [(0,)]})
    db.inbox_page(conn, kind="video", source_id=3, page=1, size=10)
    count_sql, page_sql = conn.calls[0][0], conn.calls[1][0]
    assert "i.triage = 'inbox'" in count_sql
    assert "ORDER BY i.id DESC" in page_sql
    assert "LIMIT %s OFFSET %s" in page_sql


def test_inbox_page_mapping() -> None:
    full = [
        (7, "video", "ext", "title", "new", None, 3, "ref"),
    ]
    conn = FakeConn({"COUNT(*)": [(1,)], "ORDER BY i.id DESC": full})
    out, total = db.inbox_page(conn)
    assert total == 1
    assert out[0]["id"] == 7 and out[0]["source_ref"] == "ref"


# --- items_page triage filter ---------------------------------------------------


def test_items_page_triage_filter() -> None:
    conn = FakeConn({"COUNT(*)": [(0,)]})
    db.items_page(conn, triage="done")
    assert "i.triage = %s" in conn.calls[0][0]
    assert conn.calls[0][1][0] == "done"


# --- run_process -----------------------------------------------------------------


def test_process_skips_non_queued(monkeypatch) -> None:
    conn = FakeConn()
    monkeypatch.setattr(
        db, "items_by_ids",
        lambda c, ids: [
            {"id": 1, "kind": "video", "ext_id": "x", "title": "t",
             "status": "new", "triage": "inbox", "source_id": 1,
             "source_kind": "yt_video", "src_frames": False}
        ],
    )
    stats = ops.run_process(conn, None, [1])
    assert stats == {"items_done": 0, "items_failed": 0, "items_skipped": 1}


def test_process_missing_ids_skipped(monkeypatch) -> None:
    conn = FakeConn()
    monkeypatch.setattr(db, "items_by_ids", lambda c, ids: [])
    stats = ops.run_process(conn, None, [55])
    assert stats["items_skipped"] == 1
    assert stats["items_done"] == 0
