"""Catalog export: items + children -> deterministic JSON dump (FR-010).

Consumers: InterviewGrocker, CurriculumNova. Read-only operation —
no runs audit needed.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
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
    since: str | None = None,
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
    if since is not None:
        sql += " AND i.fetched_at > %s::timestamptz"
        params.append(since)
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


# --- incremental export + consumer formats (FR-021) ---------------------------


def read_watermark(path: str) -> str | None:
    """Read {last_export} from a state file; None if absent."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))["last_export"]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        return None


def write_watermark(path: str, ts: str) -> None:
    """Atomic write of {last_export} via tmp+rename."""
    tmp = Path(f"{path}.tmp")
    tmp.write_text(json.dumps({"last_export": ts}), encoding="utf-8")
    import os

    os.replace(tmp, path)


def _item_summary(item: dict[str, Any]) -> str | None:
    for s in item.get("summaries", []):
        if s["level"] == "item":
            return s["text"]
    return None


def format_ig(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """InterviewGrocker rows: post/album text+summary (FT-3)."""
    out = []
    for it in items:
        text = it["chunks"][0]["text"] if it.get("chunks") else None
        out.append({
            "id": it["id"], "kind": it["kind"],
            "source_ref": it["source"]["ref"],
            "published_at": it["published_at"],
            "text": text,
            "summary": _item_summary(it),
        })
    return out


def format_cn(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """CurriculumNova rows: book/video sections with summaries (FT-3)."""
    out = []
    for it in items:
        if it["kind"] not in ("book", "video"):
            continue
        summaries = {
            s["seq"]: s["text"]
            for s in it.get("summaries", [])
            if s["level"] == "section"
        }
        sections = [
            {
                "seq": c["seq"],
                "heading": c.get("heading"),
                "text": c["text"],
                "summary": summaries.get(c["seq"]),
            }
            for c in it.get("chunks", [])
        ]
        out.append({
            "id": it["id"], "kind": it["kind"],
            "source_ref": it["source"]["ref"],
            "title": it["title"], "lang": it["lang"],
            "sections": sections,
        })
    return out


def build_consumer_dump(
    items: list[dict[str, Any]], fmt: str
) -> dict[str, Any] | list[dict[str, Any]]:
    """Dispatch on format: json (default structure) | ig | cn."""
    if fmt == "ig":
        return format_ig(items)
    if fmt == "cn":
        return format_cn(items)
    raise ExportError(f"unknown format: {fmt}")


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
    since: str | None = None,
    watermark: str | None = None,
    fmt: str = "json",
) -> str:
    """Build the dump and serialize to JSON (deterministic order, FT-5)."""
    if watermark and since is None:
        since = read_watermark(watermark)
    items = fetch_items(conn, item_id, source_id, kind, status, limit, since)
    ids = [i["id"] for i in items]
    children: dict[str, dict[int, list[dict[str, Any]]]] = {}
    if not no_chunks:
        children["chunks"] = fetch_children(conn, "chunks", ids, "seq")
    if not no_summaries:
        children["summaries"] = fetch_children(conn, "summaries", ids, "level, seq")
    if not no_media:
        children["media"] = fetch_children(conn, "media", ids, "t_ms NULLS LAST")
    if fmt != "json":
        full = build_dump(items, children)
        dump = {
            "exported_at": full["exported_at"],
            "format": fmt,
            "items": build_consumer_dump(full["items"], fmt),
        }
    else:
        dump = build_dump(items, children)
    if watermark:
        write_watermark(watermark, dump["exported_at"])
    log.info("export: %d items (fmt=%s, since=%s)", len(items), fmt, since)
    return json.dumps(dump, ensure_ascii=False, indent=2, default=str)
