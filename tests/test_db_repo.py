from __future__ import annotations

from purecontent.db import insert_items


class FakeCursor:
    def __init__(self) -> None:
        self.batches: list[list[dict]] = []
        self.rowcount = 0

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def executemany(self, sql: str, rows: list[dict]) -> None:
        rows = list(rows)
        self.batches.append(rows)
        self.rowcount = len(rows)


class FakeConn:
    def __init__(self) -> None:
        self.cur = FakeCursor()
        self.commits = 0

    def cursor(self) -> FakeCursor:
        return self.cur

    def commit(self) -> None:
        self.commits += 1


def _row(ext_id: str) -> dict:
    return {
        "ext_id": ext_id,
        "title": "t",
        "author": "a",
        "duration_sec": 1,
        "published_at": None,
        "lang": None,
        "meta": {"webpage_url": f"https://x/{ext_id}"},
    }


def test_insert_items_commits_every_batch() -> None:
    conn = FakeConn()
    inserted = insert_items(conn, 7, [_row(str(i)) for i in range(5)], batch_size=2)
    assert inserted == 5
    assert [len(b) for b in conn.cur.batches] == [2, 2, 1]
    assert conn.commits == 3
    assert all(b[0]["source_id"] == 7 for b in conn.cur.batches)
    # meta must be adapted (Jsonb wrapper), not a raw dict
    assert type(conn.cur.batches[0][0]["meta"]).__name__ == "Jsonb"


def test_insert_items_empty_noop() -> None:
    conn = FakeConn()
    assert insert_items(conn, 7, []) == 0
    assert conn.commits == 0
