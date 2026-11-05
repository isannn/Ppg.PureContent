"""Full-text search over chunks via PostgreSQL tsvector (FR-019).

`websearch_to_tsquery` gives the user-friendly query syntax
(phrases in quotes, OR, -negation); ts_rank orders results and
ts_headline produces the snippet.
"""

from __future__ import annotations

import logging
from typing import Any

from .config import Config

log = logging.getLogger(__name__)

_CONFIG = "russian"
_HEADLINE_OPTS = "MaxFragments=2, MaxWords=35, StartSel=>>, StopSel=<<"


def search_chunks(
    conn,
    query: str,
    kind: str | None = None,
    source_id: int | None = None,
    item_kind: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """FTS over chunks; ranked by ts_rank, snippet via ts_headline."""
    sql = f"""
        SELECT i.id AS item_id, i.kind AS item_kind, i.title,
               s.ref AS source_ref, c.id AS chunk_id, c.kind AS chunk_kind,
               c.seq, round(ts_rank(c.tsv, q)::numeric, 4) AS rank,
               ts_headline('{_CONFIG}', c.text, q, '{_HEADLINE_OPTS}') AS snippet
        FROM chunks c
        JOIN items i ON i.id = c.item_id
        JOIN sources s ON s.id = i.source_id,
        websearch_to_tsquery('{_CONFIG}', %s) q
        WHERE c.tsv @@ q
    """
    params: list[Any] = [query]
    if kind is not None:
        sql += " AND c.kind = %s"
        params.append(kind)
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    if item_kind is not None:
        sql += " AND i.kind = %s"
        params.append(item_kind)
    sql += " ORDER BY rank DESC, c.id LIMIT %s"
    params.append(limit)
    return [
        {
            "item_id": r[0], "item_kind": r[1], "title": r[2],
            "source_ref": r[3], "chunk_id": r[4], "chunk_kind": r[5],
            "seq": r[6], "rank": r[7], "snippet": r[8],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def run_search(
    conn,
    config: Config,
    query: str,
    kind: str | None = None,
    source_id: int | None = None,
    item_kind: str | None = None,
    limit: int = 20,
) -> dict[str, int]:
    """CLI search: prints ranked hits; returns stats."""
    hits = search_chunks(conn, query, kind, source_id, item_kind, limit)
    for h in hits:
        snip = (h["snippet"] or "").replace("\n", " ")
        title = (h["title"] or "")[:50]
        print(
            f"{h['item_id']}\t{h['item_kind']}\t{title}\t{h['source_ref']}"
            f"\t#{h['chunk_id']}\t{h['rank']}\t{snip}"
        )
    return {"hits": len(hits)}
