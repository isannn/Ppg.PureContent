"""SubScope import: tg-channel posts from db_subscope -> catalog (FR-008).

Read-only access to the SubScope database (posts of enabled tg
sources) mapped onto tg_channel sources + post items + post_text
chunks. Incremental by ext_id like FR-002.
"""

from __future__ import annotations

import logging
from typing import Any, Iterator

log = logging.getLogger(__name__)

FETCH_BATCH = 1000
INSERT_BATCH = 500
_TITLE_MAX = 120

TG_KINDS = ("channel", "group")


class ImportError_(RuntimeError):
    """Clean user-facing import failure."""


def fetch_sources(sconn, source_id: int | None = None) -> list[dict[str, Any]]:
    """Enabled tg sources from db_subscope."""
    sql = (
        "SELECT id, type, username, title, participants FROM sources "
        "WHERE enabled AND type = ANY(%s)"
    )
    params: list[Any] = [list(TG_KINDS)]
    if source_id is not None:
        sql += " AND id = %s"
        params.append(source_id)
    sql += " ORDER BY id"
    return [
        {"id": r[0], "type": r[1], "username": r[2], "title": r[3],
         "participants": r[4]}
        for r in sconn.execute(sql, params).fetchall()
    ]


def fetch_posts(sconn, tg_source_id: int) -> Iterator[dict[str, Any]]:
    """Posts of one tg source, server-side cursor in batches."""
    with sconn.cursor(name=f"posts_{tg_source_id}") as cur:
        cur.itersize = FETCH_BATCH
        for r in cur.execute(
            "SELECT msg_id, date, text, views, reply_to_msg_id, "
            "grouped_id, media FROM posts WHERE source_id = %s "
            "ORDER BY msg_id",
            (tg_source_id,),
        ):
            yield {
                "msg_id": r[0], "date": r[1], "text": r[2], "views": r[3],
                "reply_to_msg_id": r[4], "grouped_id": r[5], "media": r[6],
            }


def map_source(tg: dict[str, Any]) -> tuple[str, str | None, dict[str, Any]]:
    """tg source row -> (ref, title, meta) for sources upsert."""
    ref = f"@{tg['username']}" if tg.get("username") else str(tg["id"])
    return ref, tg.get("title"), {
        "type": tg.get("type"),
        "username": tg.get("username"),
        "participants": tg.get("participants"),
        "tg_source_id": tg["id"],
    }


def post_title(text: str | None, msg_id: int) -> str:
    if text:
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        if first:
            return first[:_TITLE_MAX]
    return f"post {msg_id}"


def map_post(post: dict[str, Any]) -> dict[str, Any]:
    """tg post row -> catalog item payload."""
    return {
        "ext_id": str(post["msg_id"]),
        "title": post_title(post.get("text"), post["msg_id"]),
        "author": None,
        "lang": None,
        "pages": None,
        "published_at": post.get("date"),
        "path": None,
        "size_bytes": None,
        "sha256": None,
        "meta": {
            "msg_id": post["msg_id"],
            "grouped_id": post.get("grouped_id"),
            "views": post.get("views"),
            "reply_to_msg_id": post.get("reply_to_msg_id"),
            "media": post.get("media") or [],
        },
        "text": post.get("text"),
    }


import re as _re

_URL_ONLY = _re.compile(r"^https?://\S+\s*$")


def is_noisy(post: dict[str, Any]) -> str | None:
    """Drop-reason for a noisy post, or None (FR-027)."""
    text = (post.get("text") or "").strip()
    if text.startswith("[service]"):
        return "service"
    if _URL_ONLY.match(text):
        return "url-only"
    if len(text) < 20 and not (post.get("media") or []):
        return "short"
    return None


def run_import(
    cconn, sconn, source_id: int | None = None
) -> dict[str, int]:
    """Import posts of enabled tg sources; runs audit per source."""
    from .. import db  # deferred import

    sources = fetch_sources(sconn, source_id)
    totals = {
        "sources_seen": 0, "items_new": 0,
        "chunks_total": 0, "posts_skipped_empty": 0,
    }
    if source_id is not None and not sources:
        raise ImportError_(f"tg source {source_id} not found or not enabled")
    for tg in sources:
        totals["sources_seen"] += 1
        run_id = db.run_start(cconn, "import")
        try:
            ref, title, meta = map_source(tg)
            sid = db.upsert_source(cconn, "tg_channel", ref, title, meta)
            existing = db.existing_ext_ids(cconn, sid)
            stats = {"posts_seen": 0, "items_new": 0,
                     "chunks_total": 0, "posts_skipped_empty": 0,
                     "dropped": 0, "drop_reasons": {}}
            pending: list[dict[str, Any]] = []
            for post in fetch_posts(sconn, tg["id"]):
                stats["posts_seen"] += 1
                if str(post["msg_id"]) in existing:
                    continue
                reason = is_noisy(post)
                if reason:
                    stats["dropped"] += 1
                    stats["drop_reasons"][reason] = (
                        stats["drop_reasons"].get(reason, 0) + 1
                    )
                    continue
                item = map_post(post)
                if not (item["text"] or "").strip():
                    stats["posts_skipped_empty"] += 1
                pending.append(item)
                if len(pending) >= INSERT_BATCH:
                    stats["items_new"] += db.insert_post_items(
                        cconn, sid, pending
                    )
                    stats["chunks_total"] += db.insert_post_chunks(
                        cconn, sid, pending
                    )
                    pending.clear()
            if pending:
                stats["items_new"] += db.insert_post_items(cconn, sid, pending)
                stats["chunks_total"] += db.insert_post_chunks(cconn, sid, pending)
            db.run_finish(cconn, run_id, "ok", stats, source_id=sid)
            cconn.execute(
                "UPDATE sources SET last_seen_at = now() WHERE id = %s", (sid,)
            )
            cconn.commit()
            log.info("import %s: %s", ref, stats)
            print(
                f"{ref}\tposts={stats['posts_seen']}\tnew={stats['items_new']}"
                f"\tchunks={stats['chunks_total']}\tempty={stats['posts_skipped_empty']}"
            )
            totals["items_new"] += stats["items_new"]
            totals["chunks_total"] += stats["chunks_total"]
            totals["posts_skipped_empty"] += stats["posts_skipped_empty"]
        except Exception as exc:
            db.run_finish(cconn, run_id, "error", error=str(exc))
            log.error("import tg %s failed: %s", tg["id"], exc)
            raise ImportError_(str(exc)) from exc
    return totals
