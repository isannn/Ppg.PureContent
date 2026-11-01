"""Catalog export: items + children -> deterministic JSON dump (FR-010).

Consumers: InterviewGrocker, CurriculumNova. Read-only operation —
no runs audit needed.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Iterator

log = logging.getLogger(__name__)

CHILD_BATCH = 500
_ITEM_KINDS = ("video", "book", "post")


class ExportError(RuntimeError):
    """Clean user-facing export failure."""


def fetch_items(
    conn,
    item_id: int | None = None,
    source_id: int | None = None,
    kind: str | None = None,
    status: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Items + parent source row for the dump (FT-1/FT-2)."""
    sql = """
        SELECT i.id, i.kind, i.ext_id, i.title, i.author, i.lang,
               i.duration_sec, i.pages, i.published_at, i.path,
               i.size_bytes, i.sha256, i.status, i.meta,
               s.id AS source_id, s.kind AS source_kind, s.ref AS source_ref
        FROM items i JOIN sources s ON s.id = i.source_id
        WHERE TRUE
    """
    params: list[Any] = []
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    if kind is not None:
        if kind not in _ITEM_KINDS:
            raise ExportError(f"unknown kind: {kind} (one of {_ITEM_KINDS})")
        sql += " AND i.kind = %s"
        params.append(kind)
    if status is not None:
        sql += " AND i.status = %s"
        params.append(status)
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {
            "id": r[0],
            "kind": r[1],
            "ext_id": r[2],
            "title": r[3],
            "author": r[4],
            "lang": r[5],
            "duration_sec": r[6],
            "pages": r[7],
            "published_at": r[8],
            "path": r[9],
            "size_bytes": r[10],
            "sha256": r[11],
            "status": r[12],
            "meta": r[13],
            "source": {"id": r[14], "kind": r[15], "ref": r[16]},
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def _batches(ids: list[int]) -> Iterator[list[int]]:
    for i in range(0, len(ids), CHILD_BATCH):
        yield ids[i : i + CHILD_BATCH]


def fetch_children(
    conn, table: str, item_ids: list[int], order_col: str
) -> dict[int, list[dict[str, Any]]]:
    """Child rows grouped by item_id, IN-batched (FT: no N+1)."""
    assert table in ("chunks", "summaries", "media")
    out: dict[int, list[dict[str, Any]]] = {}
    for batch in _batches(item_ids):
        cur = conn.execute(
            f"SELECT * FROM {table} WHERE item_id = ANY(%s) "
            f"ORDER BY item_id, {order_col}",
            (batch,),
        )
        cols = [d.name for d in cur.description]
        for r in cur.fetchall():
            rec = dict(zip(cols, r))
            out.setdefault(rec.pop("item_id"), []).append(rec)
    return out


def build_dump(
    items: list[dict[str, Any]],
    children: dict[str, dict[int, list[dict[str, Any]]]],
    exported_at: datetime | None = None,
) -> dict[str, Any]:
    """Assemble the dump structure — pure function over dicts (FT-1)."""
    out_items: list[dict[str, Any]] = []
    for item in items:
        rec = dict(item)
        for name in ("chunks", "summaries", "media"):
            rec[name] = children.get(name, {}).get(item["id"], [])
        out_items.append(rec)
    return {
        "exported_at": (exported_at or datetime.now(timezone.utc)).isoformat(),
        "items": out_items,
    }


def run_export(
    conn,
    item_id: int | None = None,
    source_id: int | None = None,
    kind: str | None = None,
    status: str | None = None,
    limit: int | None = None,
    no_chunks: bool = False,
    no_summaries: bool = False,
    no_media: bool = False,
) -> str:
    """Build the dump and serialize to JSON (deterministic order, FT-5)."""
    items = fetch_items(conn, item_id, source_id, kind, status, limit)
    ids = [i["id"] for i in items]
    children: dict[str, dict[int, list[dict[str, Any]]]] = {}
    if not no_chunks:
        children["chunks"] = fetch_children(conn, "chunks", ids, "seq")
    if not no_summaries:
        children["summaries"] = fetch_children(conn, "summaries", ids, "level, seq")
    if not no_media:
        children["media"] = fetch_children(conn, "media", ids, "t_ms NULLS LAST")
    dump = build_dump(items, children)
    log.info("export: %d items", len(items))
    return json.dumps(dump, ensure_ascii=False, indent=2, default=str)
