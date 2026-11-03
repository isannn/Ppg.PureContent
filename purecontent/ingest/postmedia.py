"""tg post media: register rows from meta.media + pull files (FR-018).

SubScope stores media in its own MEDIA_DIR; PureContent registers
`media(kind='post_media')` rows per attachment and copies files
into MEDIA_DIR/tg/<item_id>/ when SUBSCOPE_MEDIA_DIR is set.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

from .. import db
from ..config import Config

log = logging.getLogger(__name__)


def register_post_media(
    conn, source_id: int | None = None
) -> dict[str, int]:
    """Create media(kind='post_media') rows from items.meta.media (FT-1)."""
    sql = """
        SELECT i.id, i.meta->'media' AS media
        FROM items i
        WHERE i.kind = 'post' AND jsonb_array_length(i.meta->'media') > 0
    """
    params: list[Any] = []
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    stats = {"posts": 0, "registered": 0, "skipped_dup": 0}
    for item_id, media_list in conn.execute(sql, params).fetchall():
        stats["posts"] += 1
        for m in media_list or []:
            sub_path = m.get("path")
            if not sub_path:
                continue
            row_id = db.insert_media_row(
                conn, item_id, "post_media", sub_path,
                size_bytes=m.get("size"),
                meta={
                    "mime": m.get("mime"),
                    "type": m.get("type"),
                    "subscope_path": sub_path,
                    "file_present": False,
                },
            )
            if row_id:
                stats["registered"] += 1
            else:
                stats["skipped_dup"] += 1
    conn.commit()
    return stats


def pull_post_media(
    conn,
    config: Config,
    source_id: int | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    """Copy registered files from SUBSCOPE_MEDIA_DIR to MEDIA_DIR (FT-2)."""
    stats = {"pulled": 0, "pull_errors": 0}
    if not config.subscope_media_dir:
        print("media pull: skipped (SUBSCOPE_MEDIA_DIR is not set)")
        return stats
    src_root = Path(config.subscope_media_dir)
    if not src_root.is_dir():
        print(f"media pull: skipped ({src_root} not found)")
        return stats
    rows = db.media_rows_for_pull(conn, source_id, limit)
    for row in rows:
        sub_path = row["meta"]["subscope_path"]
        src = src_root / sub_path
        dst_dir = Path(config.media_dir) / "tg" / str(row["item_id"])
        dst = dst_dir / Path(sub_path).name
        try:
            if not src.is_file():
                raise FileNotFoundError(sub_path)
            dst_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            db.mark_media_pulled(conn, row["id"], f"tg/{row['item_id']}/{dst.name}")
            stats["pulled"] += 1
        except Exception as exc:
            db.mark_media_error(conn, row["id"], str(exc)[:200])
            stats["pull_errors"] += 1
    return stats


def run_media(
    conn,
    config: Config,
    cmd: str,
    source_id: int | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    """register/pull dispatcher with run stats (FT-4)."""
    if cmd == "register":
        return register_post_media(conn, source_id)
    return pull_post_media(conn, config, source_id, limit)
