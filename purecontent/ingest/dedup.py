"""Cross-source dedup: same content from different sources (FR-025).

Exact-match only: sha256 groups and normalized-first-chunk-text
groups. Canonical = min item id; others get meta.duplicate_of.
"""

from __future__ import annotations

import logging
from typing import Any

from psycopg.types.json import Jsonb

from ..config import Config

log = logging.getLogger(__name__)

_KINDS = ("video", "book", "post", "album")


def dup_groups(
    conn, source_id: int | None = None
) -> list[dict[str, Any]]:
    """Dup groups: [{min_id, ids, why}] — sha256 + text-hash."""
    src_filter = " AND i.source_id = %s" if source_id is not None else ""
    params: list[Any] = [list(_KINDS)]
    if source_id is not None:
        params.append(source_id)
    groups: list[dict[str, Any]] = []
    for r in conn.execute(
        f"""
        SELECT i.sha256, array_agg(i.id ORDER BY i.id) AS ids
        FROM items i
        WHERE i.sha256 IS NOT NULL AND i.kind = ANY(%s){src_filter}
        GROUP BY i.sha256 HAVING COUNT(*) > 1
        """,
        params,
    ).fetchall():
        groups.append({"min_id": r[1][0], "ids": list(r[1]), "why": "sha256"})
    for r in conn.execute(
        f"""
        SELECT md5(lower(regexp_replace(c.text, '\\s+', ' ', 'g'))),
               array_agg(DISTINCT i.id ORDER BY i.id) AS ids
        FROM items i JOIN chunks c ON c.item_id = i.id AND c.seq = 0
        WHERE i.kind = ANY(%s) AND i.sha256 IS NULL{src_filter}
          AND i.meta->>'duplicate_of' IS NULL
        GROUP BY 1 HAVING COUNT(DISTINCT i.id) > 1
        """,
        params,
    ).fetchall():
        groups.append({"min_id": r[1][0], "ids": list(r[1]), "why": "text"})
    return groups


def run_dedup(
    conn,
    config: Config,
    source_id: int | None = None,
    dry: bool = False,
) -> dict[str, int]:
    """Mark duplicates with meta.duplicate_of (FT-2); dry=report only."""
    stats = {"groups": 0, "marked": 0}
    groups = dup_groups(conn, source_id)
    if not groups:
        log.info("no duplicate groups found")
        return stats
    for g in groups:
        dupes = [i for i in g["ids"] if i != g["min_id"]]
        if not dupes:
            continue
        stats["groups"] += 1
        if dry:
            print(f"dup group ({g['why']}): canonical={g['min_id']} dupes={dupes}")
            continue
        conn.execute(
            "UPDATE items SET meta = meta || %s::jsonb "
            "WHERE id = ANY(%s) AND meta->>'duplicate_of' IS NULL",
            (Jsonb({"duplicate_of": g["min_id"], "dup_group": g["why"]}), dupes),
        )
        stats["marked"] += len(dupes)
    conn.commit()
    log.info("dedup: %d groups, %d marked", stats["groups"], stats["marked"])
    return stats
