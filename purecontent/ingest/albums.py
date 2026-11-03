"""Telegram album grouping: (source, grouped_id) -> album items (FR-017).

Each album-item is a synthetic `kind='album'` item holding one
post_text chunk with the concatenated texts of the album's member
posts — mirrors digest.py. Members keep kind='post' and get
`meta.album_of` back-links.
"""

from __future__ import annotations

import logging
from typing import Any

from psycopg.types.json import Jsonb

from .. import db
from ..config import Config

log = logging.getLogger(__name__)

_SEP = "\n\n---\n\n"


def album_groups(
    conn, source_id: int | None = None
) -> list[tuple[int, str, int]]:
    """(source_id, grouped_id, member_count) groups with >=2 posts."""
    sql = """
        SELECT source_id, meta->>'grouped_id' AS gid, COUNT(*) AS cnt
        FROM items
        WHERE kind = 'post' AND meta->>'grouped_id' IS NOT NULL
    """
    params: list[Any] = []
    if source_id is not None:
        sql += " AND source_id = %s"
        params.append(source_id)
    sql += " GROUP BY source_id, gid HAVING COUNT(*) >= 2 ORDER BY source_id, gid"
    return [(r[0], r[1], r[2]) for r in conn.execute(sql, params).fetchall()]


def posts_of_group(conn, source_id: int, gid: str) -> list[dict[str, Any]]:
    """Member posts of one album, chronological."""
    return [
        {"id": r[0], "msg_id": r[1], "text": r[2], "published_at": r[3]}
        for r in conn.execute(
            """
            SELECT i.id, i.ext_id AS msg_id, c.text, i.published_at
            FROM items i LEFT JOIN chunks c
              ON c.item_id = i.id AND c.kind = 'post_text'
            WHERE i.kind = 'post' AND i.source_id = %s
              AND i.meta->>'grouped_id' = %s
            ORDER BY i.published_at
            """,
            (source_id, gid),
        ).fetchall()
    ]


def build_album_text(posts: list[dict[str, Any]], ref: str, gid: str) -> str:
    """Header + member texts separated by --- (pure)."""
    body = _SEP.join(p["text"] for p in posts if p["text"])
    return f"# album {ref} {gid}\n\n{body}"


def _source_ref(conn, source_id: int) -> str:
    r = conn.execute("SELECT ref FROM sources WHERE id = %s", (source_id,)).fetchone()
    return r[0] if r else str(source_id)


def _existing_albums(conn, source_id: int) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            "SELECT ext_id FROM items WHERE source_id = %s AND kind = 'album'",
            (source_id,),
        ).fetchall()
    }


def _insert_album_item(
    conn, source_id: int, ext_id: str, title: str, at: Any,
    text: str, member_ids: list[int], force: bool,
) -> int:
    """Insert an album item + its single post_text chunk."""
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
        VALUES (%s, 'album', %s, %s, %s, %s, 'new')
        ON CONFLICT (source_id, ext_id) DO NOTHING
        RETURNING id
        """,
        (source_id, ext_id, title, at,
         Jsonb({"album": True, "member_ids": member_ids,
                "post_count": len(member_ids)})),
    ).fetchone()
    if not row:
        return 0
    item_id = row[0]
    conn.execute(
        "INSERT INTO chunks (item_id, seq, kind, text) VALUES (%s, 0, 'post_text', %s)",
        (item_id, text),
    )
    conn.execute(
        "UPDATE items SET meta = meta || %s::jsonb WHERE id = ANY(%s)",
        (Jsonb({"album_of": item_id}), member_ids),
    )
    conn.commit()
    return item_id


def run_album(
    conn,
    config: Config,
    source_id: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """Create album items for eligible grouped_id groups."""
    stats = {"albums_created": 0, "members_linked": 0}
    groups = album_groups(conn, source_id)
    if not groups:
        log.info("no grouped_id groups found")
        return stats
    for sid, gid, cnt in groups:
        ref = _source_ref(conn, sid)
        ext_id = f"album-{sid}-{gid}"
        if not force and ext_id in _existing_albums(conn, sid):
            continue
        posts = posts_of_group(conn, sid, gid)
        member_ids = [int(p["id"]) for p in posts]
        text = build_album_text(posts, ref, gid)
        title = f"album {ref} {gid}"
        item_id = _insert_album_item(
            conn, sid, ext_id, title,
            posts[0]["published_at"], text, member_ids, force,
        )
        if item_id:
            stats["albums_created"] += 1
            stats["members_linked"] += len(member_ids)
            print(f"{item_id}\t{title}\tmembers={len(member_ids)}")
    return stats
