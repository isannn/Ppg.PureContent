"""Daily digests of tg posts: (source, day) -> digest items (FR-016).

Each digest-item is a synthetic `kind='digest'` item holding one
post_text chunk with the concatenated posts of that channel's day —
the regular summarize pipeline then produces the digest summary.
"""

from __future__ import annotations

import logging
from typing import Any

from psycopg.types.json import Jsonb

from .. import db
from ..config import Config

log = logging.getLogger(__name__)

MIN_POSTS = 3
_SEP = "\n\n---\n\n"


def digest_days(
    conn,
    source_id: int | None = None,
    date: str | None = None,
    min_posts: int = MIN_POSTS,
) -> list[tuple[int, str, int]]:
    """(source_id, day, post_count) groups eligible for digests."""
    sql = """
        SELECT i.source_id, date_trunc('day', i.published_at)::date AS day,
               COUNT(*) AS cnt
        FROM items i JOIN chunks c ON c.item_id = i.id AND c.kind = 'post_text'
        WHERE i.kind = 'post' AND i.published_at IS NOT NULL
    """
    params: list[Any] = []
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    if date is not None:
        sql += " AND date_trunc('day', i.published_at)::date = %s::date"
        params.append(date)
    sql += " GROUP BY i.source_id, day HAVING COUNT(*) >= %s ORDER BY day, i.source_id"
    params.append(min_posts)
    return [(r[0], r[1].isoformat()[:10], r[2]) for r in conn.execute(sql, params).fetchall()]


def posts_of_day(conn, source_id: int, day: str) -> list[dict[str, Any]]:
    """Posts of one (source, day) with text, chronological."""
    return [
        {"msg_id": r[0], "text": r[1], "published_at": r[2]}
        for r in conn.execute(
            """
            SELECT i.ext_id AS msg_id, c.text, i.published_at
            FROM items i JOIN chunks c ON c.item_id = i.id AND c.kind = 'post_text'
            WHERE i.kind = 'post' AND i.source_id = %s
              AND date_trunc('day', i.published_at)::date = %s::date
            ORDER BY i.published_at
            """,
            (source_id, day),
        ).fetchall()
    ]


def build_digest_text(posts: list[dict[str, Any]], ref: str, day: str) -> str:
    """Header + posts separated by --- (pure)."""
    body = _SEP.join(p["text"] for p in posts if p["text"])
    return f"# digest {ref} {day}\n\n{body}"


def _source_ref(conn, source_id: int) -> str:
    r = conn.execute("SELECT ref FROM sources WHERE id = %s", (source_id,)).fetchone()
    return r[0] if r else str(source_id)


def _existing_digests(conn, source_id: int) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            "SELECT ext_id FROM items WHERE source_id = %s AND kind = 'digest'",
            (source_id,),
        ).fetchall()
    }


def _insert_digest_item(
    conn, source_id: int, ext_id: str, title: str,
    day: str, text: str, msg_ids: list[int], force: bool,
) -> int:
    """Insert a digest item + its single post_text chunk; returns item id."""
    if force:
        conn.execute(
            "DELETE FROM chunks WHERE item_id IN ("
            "  SELECT id FROM items WHERE source_id = %s AND ext_id = %s)",
            (source_id, ext_id),
        )
        conn.execute(
            "DELETE FROM items WHERE source_id = %s AND ext_id = %s",
            (source_id, ext_id),
        )
    row = conn.execute(
        """
        INSERT INTO items (source_id, kind, ext_id, title, published_at, meta, status)
        VALUES (%s, 'digest', %s, %s, %s::date, %s, 'new')
        ON CONFLICT (source_id, ext_id) DO NOTHING
        RETURNING id
        """,
        (source_id, ext_id, title, day,
         Jsonb({"digest": True, "source_day": day, "post_count": len(msg_ids), "msg_ids": msg_ids})),
    ).fetchone()
    if not row:
        return 0
    item_id = row[0]
    conn.execute(
        "INSERT INTO chunks (item_id, seq, kind, text) VALUES (%s, 0, 'post_text', %s)",
        (item_id, text),
    )
    conn.commit()
    return item_id


def run_digest(
    conn,
    config: Config,
    source_id: int | None = None,
    date: str | None = None,
    force: bool = False,
) -> dict[str, int]:
    """Create digest items for eligible (source, day) groups."""
    stats = {"digests_created": 0, "posts_covered": 0}
    days = digest_days(conn, source_id, date)
    if not days:
        log.info("no (source, day) groups eligible for digest")
        return stats
    for sid, day, cnt in days:
        ref = _source_ref(conn, sid)
        ext_id = f"digest-{sid}-{day}"
        if not force and ext_id in _existing_digests(conn, sid):
            continue
        posts = posts_of_day(conn, sid, day)
        if not posts:
            continue
        text = build_digest_text(posts, ref, day)
        title = f"digest {ref} {day}"
        item_id = _insert_digest_item(
            conn, sid, ext_id, title, day, text,
            [int(p["msg_id"]) for p in posts], force,
        )
        if item_id:
            stats["digests_created"] += 1
            stats["posts_covered"] += len(posts)
            print(f"{item_id}\t{title}\tposts={len(posts)}")
    return stats
