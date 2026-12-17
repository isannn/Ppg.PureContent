from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import psycopg
from psycopg.types.json import Jsonb

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"
INSERT_BATCH = 500


def get_conn(pg_conn: str | None) -> psycopg.Connection:
    """Open a catalog connection. Raises RuntimeError with a readable message."""
    if not pg_conn:
        raise RuntimeError(
            "PG_CONN is not set — copy .env.example to .env and fill it in"
        )
    try:
        return psycopg.connect(pg_conn, connect_timeout=10)
    except psycopg.OperationalError as exc:
        raise RuntimeError(f"cannot connect to Postgres: {exc}") from exc


def init_db(pg_conn: str | None) -> None:
    """Apply db/schema.sql to the catalog database. Idempotent."""
    script = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_conn(pg_conn) as conn:
        conn.execute(script)


def db_status(pg_conn: str | None) -> list[tuple[str, int]]:
    """Return (table_name, row_count) for every public table."""
    with get_conn(pg_conn) as conn:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' ORDER BY table_name"
            ).fetchall()
        ]
        return [
            (name, conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
            for name in tables
        ]


# --- sources / items repository (FR-002) --------------------------------------


def upsert_source(
    conn: psycopg.Connection,
    kind: str,
    ref: str,
    title: str | None,
    meta: dict[str, Any],
) -> int:
    """Insert or touch a source; returns its id. Idempotent on (kind, ref)."""
    row = conn.execute(
        """
        INSERT INTO sources (kind, ref, title, meta, last_seen_at)
        VALUES (%s, %s, %s, %s, now())
        ON CONFLICT (kind, ref) DO UPDATE
            SET title = EXCLUDED.title,
                meta = EXCLUDED.meta,
                last_seen_at = now()
        RETURNING id
        """,
        (kind, ref, title, Jsonb(meta)),
    ).fetchone()
    conn.commit()
    return row[0]


def existing_ext_ids(conn: psycopg.Connection, source_id: int) -> set[str]:
    """ext_id set already cataloged for a source — the sync diff baseline."""
    return {
        r[0]
        for r in conn.execute(
            "SELECT ext_id FROM items WHERE source_id = %s", (source_id,)
        ).fetchall()
    }


def insert_items(
    conn: psycopg.Connection,
    source_id: int,
    rows: Iterable[dict[str, Any]],
    batch_size: int = INSERT_BATCH,
) -> int:
    """Insert item dicts in batches (commit per batch — partial progress kept).

    Each row: ext_id, title, author, duration_sec, published_at, lang, meta.
    Existing (source_id, ext_id) pairs are skipped. Returns rows inserted.
    """
    sql = """
        INSERT INTO items
            (source_id, kind, ext_id, title, author, lang,
             duration_sec, published_at, meta, status)
        VALUES
            (%(source_id)s, 'video', %(ext_id)s, %(title)s, %(author)s, %(lang)s,
             %(duration_sec)s, %(published_at)s, %(meta)s, 'new')
        ON CONFLICT (source_id, ext_id) DO NOTHING
    """
    inserted = 0
    batch: list[dict[str, Any]] = []
    with conn.cursor() as cur:
        for row in rows:
            batch.append({**row, "source_id": source_id, "meta": Jsonb(row["meta"])})
            if len(batch) >= batch_size:
                cur.executemany(sql, batch)
                conn.commit()
                inserted += cur.rowcount
                batch.clear()
        if batch:
            cur.executemany(sql, batch)
            conn.commit()
            inserted += cur.rowcount
    return inserted


def close_stale_runs(conn: psycopg.Connection, hours: int = 2) -> int:
    """Mark `running` runs older than `hours` as error (FT-3)."""
    cur = conn.execute(
        "UPDATE runs SET status = 'error', finished_at = now(), "
        "error = 'stale run auto-closed' "
        "WHERE status = 'running' AND started_at < now() - interval '%s hours'",
        (hours,),
    )
    conn.commit()
    return cur.rowcount


def run_start(
    conn: psycopg.Connection, kind: str, source_id: int | None = None
) -> int:
    """Open a runs audit record (status=running), committed immediately."""
    close_stale_runs(conn)
    row = conn.execute(
        "INSERT INTO runs (kind, source_id, status) VALUES (%s, %s, 'running') "
        "RETURNING id",
        (kind, source_id),
    ).fetchone()
    conn.commit()
    return row[0]


def run_finish(
    conn: psycopg.Connection,
    run_id: int,
    status: str,
    stats: dict[str, Any] | None = None,
    error: str | None = None,
    source_id: int | None = None,
) -> None:
    conn.execute(
        "UPDATE runs SET finished_at = now(), status = %s, stats = %s, error = %s, "
        "source_id = COALESCE(%s, source_id) WHERE id = %s",
        (status, Jsonb(stats or {}), error, source_id, run_id),
    )
    conn.commit()


def get_source(conn: psycopg.Connection, source_id: int) -> dict[str, Any] | None:
    """One source row (id, kind, ref, meta, enabled) or None."""
    row = conn.execute(
        "SELECT id, kind, ref, title, enabled, meta FROM sources WHERE id = %s",
        (source_id,),
    ).fetchone()
    if not row:
        return None
    return {
        "id": row[0],
        "kind": row[1],
        "ref": row[2],
        "title": row[3],
        "enabled": row[4],
        "meta": row[5] or {},
    }


def list_sources(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """All sources with item counts for `sources list`."""
    return [
        {
            "id": r[0],
            "kind": r[1],
            "ref": r[2],
            "title": r[3],
            "enabled": r[4],
            "items": r[5],
            "last_seen_at": r[6],
        }
        for r in conn.execute(
            """
            SELECT s.id, s.kind, s.ref, s.title, s.enabled,
                   COUNT(i.id) AS items, s.last_seen_at
            FROM sources s
            LEFT JOIN items i ON i.source_id = s.id
            GROUP BY s.id
            ORDER BY s.id
            """
        ).fetchall()
    ]


# --- extract repository (FR-003) ----------------------------------------------


def _triage_clause(auto_process: bool) -> str:
    """Triage filter for batch selections (FR-035).

    Inbox-first (auto_process=False): only user-queued items are picked up.
    Legacy (True): everything except skipped (FR-035 FT-2/FT-3).
    Explicit --item selections bypass this filter entirely.
    """
    return " AND i.triage != 'skipped'" if auto_process else " AND i.triage = 'queued'"


def items_for_extract(
    conn: psycopg.Connection,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_hours: float | None = None,
    auto_process: bool = False,
) -> list[dict[str, Any]]:
    """Video items of yt_* sources eligible for transcript extraction.

    Without ``force`` only status='new'; with it 'failed' items retry.
    When ``retry_after_hours`` is set, 429-failed items older than the
    threshold are picked up automatically (FR-015).
    """
    # lists, not tuples — psycopg adapts lists to PG arrays for ANY(%s)
    statuses = ["new", "failed"] if force else ["new"]
    sql = """
        SELECT i.id, i.ext_id, i.title, i.lang, i.status, i.meta, s.kind AS source_kind
        FROM items i JOIN sources s ON s.id = i.source_id
        WHERE i.kind = 'video' AND s.kind = ANY(%s) AND (
            i.status = ANY(%s)
    """
    params: list[Any] = [["yt_video", "yt_playlist", "yt_channel"], statuses]
    if retry_after_hours is not None and not force:
        sql += """ OR (i.status = 'failed'
                       AND i.meta->'transcript'->>'error' ~ '429'
                       AND (i.meta->'transcript'->>'failed_at')::timestamptz
                           < now() - (%s * interval '1 hour'))
        """
        params.append(retry_after_hours)
    sql += ")"
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
    else:
        sql += _triage_clause(auto_process)
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {
            "id": r[0],
            "ext_id": r[1],
            "title": r[2],
            "lang": r[3],
            "status": r[4],
            "meta": r[5],
            "source_kind": r[6],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def set_item_extracting(conn: psycopg.Connection, item_id: int) -> None:
    conn.execute("UPDATE items SET status = 'extracting' WHERE id = %s", (item_id,))
    conn.commit()


def replace_transcript_chunks(
    conn: psycopg.Connection,
    item_id: int,
    chunks: Iterable[dict[str, Any]],
    lang: str | None,
    meta_patch: dict[str, Any],
) -> int:
    """Replace the item's transcript chunks and mark it extracted (one tx).

    Each chunk dict: seq, t_start_ms, t_end_ms, text. Returns rows written.
    """
    rows = [
        {
            "item_id": item_id,
            "seq": c["seq"],
            "t_start_ms": c["t_start_ms"],
            "t_end_ms": c["t_end_ms"],
            "text": c["text"],
        }
        for c in chunks
    ]
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM chunks WHERE item_id = %s AND kind = 'transcript'",
            (item_id,),
        )
        cur.executemany(
            """
            INSERT INTO chunks (item_id, seq, kind, t_start_ms, t_end_ms, text)
            VALUES (%(item_id)s, %(seq)s, 'transcript', %(t_start_ms)s,
                    %(t_end_ms)s, %(text)s)
            """,
            rows,
        )
        cur.execute(
            """
            UPDATE items
            SET status = 'extracted',
                lang = COALESCE(%s, lang),
                meta = meta || %s::jsonb
            WHERE id = %s
            """,
            (lang, Jsonb(meta_patch), item_id),
        )
    conn.commit()
    return len(rows)


def fail_item(conn: psycopg.Connection, item_id: int, error: str) -> None:
    """Mark the item failed, keeping the error in meta.transcript."""
    conn.execute(
        """
        UPDATE items
        SET status = 'failed',
            meta = meta || %s::jsonb
        WHERE id = %s
        """,
        (Jsonb({"transcript": {"error": error,
                               "failed_at": _now_iso()}}), item_id),
    )
    conn.commit()


# --- frames repository (FR-004) -----------------------------------------------


def items_for_frames(
    conn: psycopg.Connection,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_hours: float | None = None,
    auto_process: bool = False,
) -> list[dict[str, Any]]:
    """Video items eligible for keyframe extraction (FT-2).

    No explicit filter: status='extracted' items of yt_* sources with
    meta.frames=true. --item takes the item as-is (retry path);
    --source takes its extracted items regardless of the flag.
    Already-framed items (meta.frames present) need --force.
    """
    sql = """
        SELECT i.id, i.ext_id, i.title, i.status, i.meta, i.duration_sec,
               s.kind AS source_kind
        FROM items i JOIN sources s ON s.id = i.source_id
        WHERE i.kind = 'video' AND s.kind = ANY(%s)
    """
    params: list[Any] = [["yt_video", "yt_playlist", "yt_channel"]]
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
    else:
        sql += _triage_clause(auto_process)
        sql += " AND (i.status = 'extracted'"
        if retry_after_hours is not None and not force:
            sql += """ OR (i.status = 'failed'
                          AND i.meta->'frames'->>'error' ~ '429'
                          AND (i.meta->'frames'->>'failed_at')::timestamptz
                              < now() - (%s * interval '1 hour'))"""
            params.append(retry_after_hours)
        sql += ")"
        if source_id is not None:
            sql += " AND i.source_id = %s"
            params.append(source_id)
        else:
            sql += " AND s.meta->>'frames' = 'true'"
        if not force:
            sql += " AND i.meta->'frames' IS NULL"
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {
            "id": r[0],
            "ext_id": r[1],
            "title": r[2],
            "status": r[3],
            "meta": r[4],
            "duration_sec": r[5],
            "source_kind": r[6],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def set_source_frames(conn: psycopg.Connection, source_id: int, enabled: bool) -> bool:
    """Set the per-source keyframes opt-in flag (FT-3)."""
    cur = conn.execute(
        """
        UPDATE sources SET meta = meta || %s::jsonb WHERE id = %s
        """,
        (Jsonb({"frames": enabled}), source_id),
    )
    conn.commit()
    return cur.rowcount > 0


def set_source_drain(conn: psycopg.Connection, source_id: int, enabled: bool) -> bool:
    """Set the per-source Watch-Later drain flag (FR-028)."""
    cur = conn.execute(
        """
        UPDATE sources SET meta = meta || %s::jsonb WHERE id = %s
        """,
        (Jsonb({"drain": enabled}), source_id),
    )
    conn.commit()
    return cur.rowcount > 0


def items_for_drain(
    conn: psycopg.Connection,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Processed items eligible for Watch Later removal (FR-028).

    Items of drain-enabled WL sources, fully processed ('summarized'),
    not yet removed; when the source opted into keyframes the item's
    frames must be done too.
    """
    sql = """
        SELECT i.id, i.ext_id, i.title, i.status, i.meta, s.id AS source_id
        FROM items i JOIN sources s ON s.id = i.source_id
        WHERE s.kind = 'yt_playlist'
          AND s.meta->>'drain' = 'true'
          AND i.status = 'summarized'
          AND i.meta->'playlist'->>'removed_at' IS NULL
          AND (s.meta->>'frames' IS DISTINCT FROM 'true'
               OR i.meta->'frames' IS NOT NULL)
    """
    params: list[Any] = []
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {
            "id": r[0],
            "ext_id": r[1],
            "title": r[2],
            "status": r[3],
            "meta": r[4],
            "source_id": r[5],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def replace_media_frames(
    conn: psycopg.Connection,
    item_id: int,
    rows: Iterable[dict[str, Any]],
    meta_patch: dict[str, Any],
) -> int:
    """Replace an item's frame rows and patch its meta (one tx, FT-6)."""
    payloads = [
        {
            "item_id": item_id,
            "t_ms": r["t_ms"],
            "path": r["path"],
            "size_bytes": r["size_bytes"],
        }
        for r in rows
    ]
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM media WHERE item_id = %s AND kind = 'frame'", (item_id,)
        )
        cur.executemany(
            """
            INSERT INTO media (item_id, kind, t_ms, path, size_bytes)
            VALUES (%(item_id)s, 'frame', %(t_ms)s, %(path)s, %(size_bytes)s)
            """,
            payloads,
        )
        cur.execute(
            """
            UPDATE items
            SET meta = meta || %s::jsonb,
                status = CASE WHEN status = 'failed' THEN 'extracted' ELSE status END
            WHERE id = %s
            """,
            (Jsonb(meta_patch), item_id),
        )
    conn.commit()
    return len(payloads)


def fail_item_frames(conn: psycopg.Connection, item_id: int, error: str) -> None:
    """Mark the item failed with the error in meta.frames (FT-7)."""
    conn.execute(
        """
        UPDATE items
        SET status = 'failed',
            meta = meta || %s::jsonb
        WHERE id = %s
        """,
        (Jsonb({"frames": {"error": error,
                           "failed_at": _now_iso()}}), item_id),
    )
    conn.commit()


# --- summarize repository (FR-005) --------------------------------------------


_CHUNK_KIND_FOR = {
    "video": "transcript",
    "book": "chapter",
    "post": "post_text",
    "digest": "post_text",
    "album": "post_text",
}


def items_for_summarize(
    conn: psycopg.Connection,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
    kind: str = "video",
    auto_process: bool = False,
) -> list[dict[str, Any]]:
    """Items eligible for LLM summarization (FT-2).

    status='extracted'/'new' (+ 'summarized' with force), content
    chunks present for the item kind (transcript/chapter/post_text).
    Without force items already having a level='item' summary
    are skipped (resume: partially summarized items continue).
    """
    chunk_kind = _CHUNK_KIND_FOR[kind]
    sql = """
        SELECT i.id, i.ext_id, i.title, i.lang, i.status, i.meta,
               s.kind AS source_kind, i.kind
        FROM items i JOIN sources s ON s.id = i.source_id
        WHERE i.kind = %s
          AND EXISTS (SELECT 1 FROM chunks c
                      WHERE c.item_id = i.id AND c.kind = %s)
    """
    params: list[Any] = [kind, chunk_kind]
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
        if not force:
            sql += " AND i.status = 'extracted'"
    else:
        statuses = (
            ["extracted", "summarized", "new"]
            if force
            else ["extracted", "new"]
        )
        sql += " AND i.status = ANY(%s)"
        params.append(statuses)
        sql += _triage_clause(auto_process)
        if source_id is not None:
            sql += " AND i.source_id = %s"
            params.append(source_id)
    if not force:
        sql += """
            AND NOT EXISTS (SELECT 1 FROM summaries sm
                            WHERE sm.item_id = i.id AND sm.level = 'item')
        """
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {
            "id": r[0],
            "ext_id": r[1],
            "title": r[2],
            "lang": r[3],
            "status": r[4],
            "meta": r[5],
            "source_kind": r[6],
            "kind": r[7],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def get_transcript_chunks(conn: psycopg.Connection, item_id: int) -> list[dict[str, Any]]:
    """The item's transcript chunks in seq order."""
    return get_content_chunks(conn, item_id, "transcript")


def get_content_chunks(
    conn: psycopg.Connection, item_id: int, kind: str
) -> list[dict[str, Any]]:
    """The item's content chunks of a kind, in seq order (FR-016)."""
    return [
        {"seq": r[0], "text": r[1], "t_start_ms": r[2]}
        for r in conn.execute(
            "SELECT seq, text, t_start_ms FROM chunks "
            "WHERE item_id = %s AND kind = %s ORDER BY seq",
            (item_id, kind),
        ).fetchall()
    ]


def existing_section_seqs(conn: psycopg.Connection, item_id: int) -> set[int]:
    """Section seqs already summarized — the resume baseline."""
    return {
        r[0]
        for r in conn.execute(
            "SELECT seq FROM summaries WHERE item_id = %s AND level = 'section'",
            (item_id,),
        ).fetchall()
    }


def insert_summary(
    conn: psycopg.Connection,
    item_id: int,
    level: str,
    seq: int,
    model: str,
    prompt: str,
    text: str,
) -> None:
    """Upsert one summary row; committed per call (resume granularity)."""
    conn.execute(
        """
        INSERT INTO summaries (item_id, level, seq, model, prompt, text)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (item_id, level, seq) DO UPDATE
            SET model = EXCLUDED.model,
                prompt = EXCLUDED.prompt,
                text = EXCLUDED.text,
                created_at = now()
        """,
        (item_id, level, seq, model, prompt, text),
    )
    conn.commit()


def delete_item_summaries(conn: psycopg.Connection, item_id: int) -> None:
    conn.execute("DELETE FROM summaries WHERE item_id = %s", (item_id,))
    conn.commit()


def get_section_texts(conn: psycopg.Connection, item_id: int) -> list[str]:
    """All section summary texts in seq order (input for the item reduce)."""
    return [
        r[0]
        for r in conn.execute(
            "SELECT text FROM summaries "
            "WHERE item_id = %s AND level = 'section' ORDER BY seq",
            (item_id,),
        ).fetchall()
    ]


def mark_item_summarized(
    conn: psycopg.Connection, item_id: int, meta_patch: dict[str, Any]
) -> None:
    conn.execute(
        "UPDATE items SET status = 'summarized', meta = meta || %s::jsonb "
        "WHERE id = %s",
        (Jsonb(meta_patch), item_id),
    )
    conn.commit()


def patch_item_meta(
    conn: psycopg.Connection, item_id: int, patch: dict[str, Any]
) -> None:
    """Generic top-level meta merge (e.g. {"summary": {"error": ...}})."""
    conn.execute(
        "UPDATE items SET meta = meta || %s::jsonb WHERE id = %s",
        (Jsonb(patch), item_id),
    )
    conn.commit()


# --- book library repository (FR-006) -----------------------------------------


def set_source_enabled(conn: psycopg.Connection, source_id: int, enabled: bool) -> bool:
    """Enable/disable a source (roots remove -> enabled=false)."""
    cur = conn.execute(
        "UPDATE sources SET enabled = %s WHERE id = %s", (enabled, source_id)
    )
    conn.commit()
    return cur.rowcount > 0


def insert_book_items(
    conn: psycopg.Connection,
    source_id: int,
    rows: Iterable[dict[str, Any]],
    batch_size: int = INSERT_BATCH,
) -> int:
    """Insert book item dicts in batches (commit per batch).

    Each row: ext_id, title, author, lang, pages, path, size_bytes,
    sha256, meta. Existing (source_id, ext_id) pairs are skipped.
    """
    sql = """
        INSERT INTO items
            (source_id, kind, ext_id, title, author, lang, pages,
             path, size_bytes, sha256, meta, status)
        VALUES
            (%(source_id)s, 'book', %(ext_id)s, %(title)s, %(author)s,
             %(lang)s, %(pages)s, %(path)s, %(size_bytes)s, %(sha256)s,
             %(meta)s, 'new')
        ON CONFLICT (source_id, ext_id) DO NOTHING
    """
    inserted = 0
    batch: list[dict[str, Any]] = []
    with conn.cursor() as cur:
        for row in rows:
            batch.append({**row, "source_id": source_id, "meta": Jsonb(row["meta"])})
            if len(batch) >= batch_size:
                cur.executemany(sql, batch)
                conn.commit()
                inserted += cur.rowcount
                batch.clear()
        if batch:
            cur.executemany(sql, batch)
            conn.commit()
            inserted += cur.rowcount
    return inserted


def sha256_map(conn: psycopg.Connection) -> dict[str, int]:
    """sha256 -> earliest item_id, the duplicate_of baseline."""
    return {
        r[0]: r[1]
        for r in conn.execute(
            "SELECT sha256, MIN(id) FROM items "
            "WHERE sha256 IS NOT NULL GROUP BY sha256"
        ).fetchall()
    }


def items_for_chapters(
    conn: psycopg.Connection,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
    auto_process: bool = False,
) -> list[dict[str, Any]]:
    """Book items eligible for chapter extraction (FT-2)."""
    statuses = ["new"] if not force else ["new", "failed", "needs_ocr"]
    sql = """
        SELECT i.id, i.ext_id, i.title, i.path, i.status, i.meta, s.kind AS source_kind
        FROM items i JOIN sources s ON s.id = i.source_id
        WHERE i.kind = 'book' AND i.status = ANY(%s)
    """
    params: list[Any] = [statuses]
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
    else:
        sql += _triage_clause(auto_process)
        if source_id is not None:
            sql += " AND i.source_id = %s"
            params.append(source_id)
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {
            "id": r[0],
            "ext_id": r[1],
            "title": r[2],
            "path": r[3],
            "status": r[4],
            "meta": r[5],
            "source_kind": r[6],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def replace_chapter_chunks(
    conn: psycopg.Connection,
    item_id: int,
    rows: Iterable[dict[str, Any]],
    status: str,
    meta_patch: dict[str, Any],
) -> int:
    """Replace an item's chapter chunks + set status/meta (one tx, FT-5)."""
    payloads = [
        {
            "item_id": item_id,
            "seq": c["seq"],
            "heading": c["heading"],
            "text": c["text"],
            "meta": Jsonb(c.get("meta") or {}),
        }
        for c in rows
    ]
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM chunks WHERE item_id = %s AND kind = 'chapter'",
            (item_id,),
        )
        cur.executemany(
            """
            INSERT INTO chunks (item_id, seq, kind, heading, text, meta)
            VALUES (%(item_id)s, %(seq)s, 'chapter', %(heading)s,
                    %(text)s, %(meta)s)
            """,
            payloads,
        )
        cur.execute(
            "UPDATE items SET status = %s, meta = meta || %s::jsonb "
            "WHERE id = %s",
            (status, Jsonb(meta_patch), item_id),
        )
    conn.commit()
    return len(payloads)


def fail_item_extract(conn: psycopg.Connection, item_id: int, key: str, error: str) -> None:
    """Generic extract failure: status='failed' + meta.<key>.error."""
    conn.execute(
        "UPDATE items SET status = 'failed', meta = meta || %s::jsonb "
        "WHERE id = %s",
        (Jsonb({key: {"error": error, "failed_at": _now_iso()}}), item_id),
    )
    conn.commit()


def insert_post_items(
    conn: psycopg.Connection,
    source_id: int,
    rows: Iterable[dict[str, Any]],
) -> int:
    """Insert tg-post item dicts; ON CONFLICT skips existing (FT-4)."""
    sql = """
        INSERT INTO items
            (source_id, kind, ext_id, title, author, lang, published_at,
             meta, status)
        VALUES
            (%(source_id)s, 'post', %(ext_id)s, %(title)s, %(author)s,
             %(lang)s, %(published_at)s, %(meta)s, 'new')
        ON CONFLICT (source_id, ext_id) DO NOTHING
    """
    payloads = [
        {
            "source_id": source_id,
            "ext_id": r["ext_id"],
            "title": r["title"],
            "author": r["author"],
            "lang": r["lang"],
            "published_at": r["published_at"],
            "meta": Jsonb(r["meta"]),
        }
        for r in rows
    ]
    if not payloads:
        return 0
    with conn.cursor() as cur:
        cur.executemany(sql, payloads)
    conn.commit()
    return len(payloads)


def item_ids_map(conn: psycopg.Connection, source_id: int, kind: str) -> dict[str, int]:
    """ext_id -> item_id for a source+kind (chunk linkage)."""
    return {
        r[1]: r[0]
        for r in conn.execute(
            "SELECT id, ext_id FROM items WHERE source_id = %s AND kind = %s",
            (source_id, kind),
        ).fetchall()
    }


def insert_post_chunks(
    conn: psycopg.Connection,
    source_id: int,
    rows: Iterable[dict[str, Any]],
) -> int:
    """One post_text chunk (seq=0) per inserted post item with text (FT-3)."""
    ext_ids = [r["ext_id"] for r in rows]
    if not ext_ids:
        return 0
    ids = item_ids_map(conn, source_id, "post")
    payloads = [
        {
            "item_id": ids[r["ext_id"]],
            "text": r["text"].strip(),
        }
        for r in rows
        if r.get("text") and r["text"].strip() and r["ext_id"] in ids
    ]
    if not payloads:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO chunks (item_id, seq, kind, text)
            VALUES (%(item_id)s, 0, 'post_text', %(text)s)
            ON CONFLICT (item_id, seq) DO NOTHING
            """,
            payloads,
        )
    conn.commit()
    return len(payloads)


def mark_duplicates(conn: psycopg.Connection) -> int:
    """Flag every duplicate-content item with meta.duplicate_of = min(id).

    Covers both pre-existing duplicates and same-run copies — run once
    after a scan's inserts (FT-4).
    """
    cur = conn.execute(
        """
        UPDATE items SET meta = meta || jsonb_build_object('duplicate_of', d.min_id)
        FROM (
            SELECT sha256, MIN(id) AS min_id, MAX(id) AS dup_id
            FROM items WHERE sha256 IS NOT NULL
            GROUP BY sha256 HAVING COUNT(*) > 1
        ) d
        WHERE items.id = d.dup_id
        """
    )
    conn.commit()
    return cur.rowcount


# --- observability helpers (FR-009) -------------------------------------------


def status_matrix(conn: psycopg.Connection) -> list[tuple[str, str, int]]:
    """items counts grouped by (kind, status)."""
    return conn.execute(
        "SELECT kind, status, COUNT(*) FROM items GROUP BY kind, status "
        "ORDER BY kind, status"
    ).fetchall()


def chunk_counts(conn: psycopg.Connection) -> list[tuple[str, int]]:
    """chunks counts grouped by kind."""
    return conn.execute(
        "SELECT kind, COUNT(*) FROM chunks GROUP BY kind ORDER BY kind"
    ).fetchall()


def recent_runs(conn: psycopg.Connection, limit: int = 10) -> list[dict[str, Any]]:
    """Latest runs for the status report."""
    return [
        {
            "id": r[0], "kind": r[1], "status": r[2], "started_at": r[3],
            "finished_at": r[4], "stats": r[5], "error": r[6],
        }
        for r in conn.execute(
            "SELECT id, kind, status, started_at, finished_at, stats, error "
            "FROM runs ORDER BY id DESC LIMIT %s",
            (limit,),
        ).fetchall()
    ]


def list_runs(
    conn: psycopg.Connection,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Filtered runs list (runs list command)."""
    sql = "SELECT id, kind, status, started_at, finished_at, stats, error FROM runs WHERE TRUE"
    params: list[Any] = []
    if kind is not None:
        sql += " AND kind = %s"
        params.append(kind)
    if status is not None:
        sql += " AND status = %s"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT %s"
    params.append(limit)
    return [
        {
            "id": r[0], "kind": r[1], "status": r[2], "started_at": r[3],
            "finished_at": r[4], "stats": r[5], "error": r[6],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def top_failed_items(
    conn: psycopg.Connection, limit: int = 5
) -> list[dict[str, Any]]:
    """Most recent failed/needs_ocr items for the status report."""
    return [
        {"id": r[0], "kind": r[1], "title": r[2], "status": r[3], "meta": r[4]}
        for r in conn.execute(
            "SELECT id, kind, title, status, meta FROM items "
            "WHERE status IN ('failed', 'needs_ocr') ORDER BY id DESC LIMIT %s",
            (limit,),
        ).fetchall()
    ]


STAGE_KEYS = ("transcript", "frames", "extract", "summary")


def retry_items(
    conn: psycopg.Connection,
    kind: str | None = None,
    source_id: int | None = None,
    item_id: int | None = None,
    stage: str | None = None,
    dry: bool = False,
) -> tuple[int, list[int]]:
    """Reset failed/needs_ocr items back to 'new', dropping meta error keys.

    Returns (count, affected_ids). `dry` only reports what would change.
    """
    keys = [stage] if stage else list(STAGE_KEYS)
    where = "status IN ('failed', 'needs_ocr')"
    params: list[Any] = []
    if kind is not None:
        where += " AND kind = %s"
        params.append(kind)
    if source_id is not None:
        where += " AND source_id = %s"
        params.append(source_id)
    if item_id is not None:
        where += " AND id = %s"
        params.append(item_id)
    ids = [
        r[0]
        for r in conn.execute(f"SELECT id FROM items WHERE {where}", params).fetchall()
    ]
    if not ids:
        return 0, []
    if dry:
        return len(ids), ids
    conn.execute(
        f"UPDATE items SET status = 'new', meta = meta - %s WHERE id = ANY(%s)",
        (keys, ids),
    )
    conn.commit()
    return len(ids), ids


# --- web UI helpers (FR-012) --------------------------------------------------


TRIAGE_VALUES = ("inbox", "queued", "done", "skipped")


def set_triage(
    conn: psycopg.Connection, item_ids: list[int], triage: str
) -> int:
    """Bulk-set the triage state; returns rows updated (FR-035 FT-1)."""
    if triage not in TRIAGE_VALUES:
        raise ValueError(f"bad triage {triage!r}; expected one of {TRIAGE_VALUES}")
    if not item_ids:
        return 0
    cur = conn.execute(
        "UPDATE items SET triage = %s WHERE id = ANY(%s)",
        (triage, list(item_ids)),
    )
    conn.commit()
    return cur.rowcount


def items_by_ids(conn: psycopg.Connection, item_ids: list[int]) -> list[dict[str, Any]]:
    """Lightweight item rows (+source frames flag) for the process command."""
    if not item_ids:
        return []
    rows = conn.execute(
        """SELECT i.id, i.kind, i.ext_id, i.title, i.status, i.triage,
                  i.source_id, s.kind AS source_kind,
                  COALESCE(s.meta->>'frames', 'false') AS src_frames
           FROM items i JOIN sources s ON s.id = i.source_id
           WHERE i.id = ANY(%s) ORDER BY i.id""",
        (list(item_ids),),
    ).fetchall()
    return [
        {
            "id": r[0], "kind": r[1], "ext_id": r[2], "title": r[3],
            "status": r[4], "triage": r[5], "source_id": r[6],
            "source_kind": r[7], "src_frames": r[8] == "true",
        }
        for r in rows
    ]


def triage_inbox_transition(
    conn: psycopg.Connection, item_ids: list[int], target: str
) -> list[int]:
    """Move inbox items to target triage; returns ids actually moved (FR-035).

    The triage='inbox' guard makes bulk Process/Skip idempotent: items
    already triaged away (by a parallel action or a double-submit) are
    left untouched.
    """
    if target not in ("queued", "skipped"):
        raise ValueError(f"bad target {target!r}; expected queued|skipped")
    if not item_ids:
        return []
    rows = conn.execute(
        "UPDATE items SET triage = %s WHERE id = ANY(%s) AND triage = 'inbox' "
        "RETURNING id",
        (target, list(item_ids)),
    ).fetchall()
    conn.commit()
    return [r[0] for r in rows]


def inbox_page(
    conn: psycopg.Connection,
    kind: str | None = None,
    source_id: int | None = None,
    page: int = 0,
    size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """Paginated triage='inbox' items, newest first (FR-035 FT-3)."""
    where = "i.triage = 'inbox'"
    params: list[Any] = []
    if kind:
        where += " AND i.kind = %s"
        params.append(kind)
    if source_id is not None:
        where += " AND i.source_id = %s"
        params.append(source_id)
    total = conn.execute(
        f"SELECT COUNT(*) FROM items i WHERE {where}", params
    ).fetchone()[0]
    rows = conn.execute(
        f"""SELECT i.id, i.kind, i.ext_id, i.title, i.status,
                   COALESCE(i.published_at, i.fetched_at) AS ts,
                   s.id AS sid, s.ref
            FROM items i JOIN sources s ON s.id = i.source_id
            WHERE {where}
            ORDER BY i.id DESC
            LIMIT %s OFFSET %s""",
        params + [size, page * size],
    ).fetchall()
    return [
        {
            "id": r[0], "kind": r[1], "ext_id": r[2], "title": r[3],
            "status": r[4], "ts": r[5], "source_id": r[6], "source_ref": r[7],
        }
        for r in rows
    ], total


def inbox_count(conn: psycopg.Connection) -> int:
    """Number of items waiting in the inbox (nav badge)."""
    return conn.execute(
        "SELECT COUNT(*) FROM items WHERE triage = 'inbox'"
    ).fetchone()[0]


def items_page(
    conn: psycopg.Connection,
    kind: str | None = None,
    status: str | None = None,
    source_id: int | None = None,
    q: str | None = None,
    page: int = 0,
    size: int = 50,
    triage: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Paginated items for the web browser; returns (rows, total)."""
    where = "TRUE"
    params: list[Any] = []
    if triage:
        where += " AND i.triage = %s"
        params.append(triage)
    if kind:
        where += " AND i.kind = %s"
        params.append(kind)
    if status:
        where += " AND i.status = %s"
        params.append(status)
    if source_id is not None:
        where += " AND i.source_id = %s"
        params.append(source_id)
    if q:
        where += " AND (i.title ILIKE %s OR i.ext_id ILIKE %s)"
        params += [f"%{q}%", f"%{q}%"]
    total = conn.execute(
        f"SELECT COUNT(*) FROM items i WHERE {where}", params
    ).fetchone()[0]
    rows = conn.execute(
        f"""SELECT i.id, i.kind, i.ext_id, i.title, i.status,
                   i.published_at, s.id AS sid, s.ref, i.triage
            FROM items i JOIN sources s ON s.id = i.source_id
            WHERE {where}
            ORDER BY CASE i.status
                         WHEN 'new' THEN 1 WHEN 'extracting' THEN 2
                         WHEN 'extracted' THEN 3 WHEN 'summarized' THEN 4
                         WHEN 'needs_ocr' THEN 5 WHEN 'failed' THEN 6
                         ELSE 7
                     END, i.id DESC
            LIMIT %s OFFSET %s""",
        params + [size, page * size],
    ).fetchall()
    return [
        {
            "id": r[0], "kind": r[1], "ext_id": r[2], "title": r[3],
            "status": r[4], "published_at": r[5], "source_id": r[6],
            "source_ref": r[7], "triage": r[8],
        }
        for r in rows
    ], total


def item_detail(conn: psycopg.Connection, item_id: int) -> dict[str, Any] | None:
    """Full item view: item + source + chunks + summaries + media."""
    row = conn.execute(
        """SELECT i.*, s.ref AS source_ref, s.kind AS source_kind
           FROM items i JOIN sources s ON s.id = i.source_id
           WHERE i.id = %s""",
        (item_id,),
    ).fetchone()
    if not row:
        return None
    cols = [d.name for d in conn.execute("SELECT * FROM items LIMIT 0").description]
    item = dict(zip(cols, row[: len(cols)]))
    item["source_ref"] = row[len(cols)]
    item["source_kind"] = row[len(cols) + 1]
    item["chunks"] = [
        dict(zip(
            [d.name for d in conn.execute("SELECT * FROM chunks LIMIT 0").description], r
        ))
        for r in conn.execute(
            "SELECT * FROM chunks WHERE item_id = %s ORDER BY seq", (item_id,)
        ).fetchall()
    ]
    item["summaries"] = [
        dict(zip(
            [d.name for d in conn.execute("SELECT * FROM summaries LIMIT 0").description], r
        ))
        for r in conn.execute(
            "SELECT * FROM summaries WHERE item_id = %s ORDER BY level, seq",
            (item_id,),
        ).fetchall()
    ]
    item["media"] = [
        dict(zip(
            [d.name for d in conn.execute("SELECT * FROM media LIMIT 0").description], r
        ))
        for r in conn.execute(
            "SELECT * FROM media WHERE item_id = %s ORDER BY t_ms NULLS LAST",
            (item_id,),
        ).fetchall()
    ]
    return item


def media_row(conn: psycopg.Connection, media_id: int) -> dict[str, Any] | None:
    """Single media row for file serving."""
    r = conn.execute(
        "SELECT id, item_id, kind, path, size_bytes FROM media WHERE id = %s",
        (media_id,),
    ).fetchone()
    if not r:
        return None
    return {
        "id": r[0], "item_id": r[1], "kind": r[2], "path": r[3], "size_bytes": r[4]
    }


def items_for_ocr(
    conn: psycopg.Connection,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Book items eligible for OCR (needs_ocr; +failed with force)."""
    statuses = ["needs_ocr"] if not force else ["needs_ocr", "failed"]
    sql = """
        SELECT i.id, i.ext_id, i.title, i.path, i.status, i.meta
        FROM items i JOIN sources s ON s.id = i.source_id
        WHERE i.kind = 'book' AND i.status = ANY(%s)
    """
    params: list[Any] = [statuses]
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
    elif source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {"id": r[0], "ext_id": r[1], "title": r[2], "path": r[3],
         "status": r[4], "meta": r[5]}
        for r in conn.execute(sql, params).fetchall()
    ]


# --- frame ocr helpers (FR-014) -----------------------------------------------


def items_for_frameocr(
    conn: psycopg.Connection,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Items with >=1 frame media lacking ocr_text (all frames at force)."""
    sql = """
        SELECT i.id, i.ext_id, i.title, i.path, i.status, i.meta
        FROM items i
        WHERE i.kind = 'video'
          AND EXISTS (SELECT 1 FROM media m
                      WHERE m.item_id = i.id AND m.kind = 'frame')
    """
    params: list[Any] = []
    if not force:
        sql += """ AND EXISTS (SELECT 1 FROM media m2
                   WHERE m2.item_id = i.id AND m2.kind = 'frame'
                     AND m2.meta->>'ocr_text' IS NULL
                     AND m2.meta->>'ocr_error' IS NULL)"""
    if item_id is not None:
        sql += " AND i.id = %s"
        params.append(item_id)
    elif source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {"id": r[0], "ext_id": r[1], "title": r[2], "path": r[3],
         "status": r[4], "meta": r[5]}
        for r in conn.execute(sql, params).fetchall()
    ]


def frames_for_item(
    conn: psycopg.Connection, item_id: int, force: bool = False
) -> list[dict[str, Any]]:
    """(id, path) of frame media rows for an item."""
    sql = """
        SELECT id, path FROM media
        WHERE item_id = %s AND kind = 'frame'
    """
    params: list[Any] = [item_id]
    if not force:
        sql += " AND meta->>'ocr_text' IS NULL AND meta->>'ocr_error' IS NULL"
    sql += " ORDER BY t_ms NULLS LAST, id"
    return [
        {"id": r[0], "path": r[1]}
        for r in conn.execute(sql, params).fetchall()
    ]


def set_media_ocr(
    conn: psycopg.Connection,
    media_id: int,
    text: str | None = None,
    error: str | None = None,
) -> None:
    """Write ocr_text or ocr_error onto a media row's meta (FT-2)."""
    if text is not None:
        conn.execute(
            "UPDATE media SET meta = meta - 'ocr_error' || %s::jsonb WHERE id = %s",
            (Jsonb({"ocr_text": text}), media_id),
        )
    else:
        conn.execute(
            "UPDATE media SET meta = meta - 'ocr_text' || %s::jsonb WHERE id = %s",
            (Jsonb({"ocr_error": error or "unknown"}), media_id),
        )
    conn.commit()


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


# --- post media helpers (FR-018) -----------------------------------------------


def insert_media_row(
    conn: psycopg.Connection,
    item_id: int,
    kind: str,
    path: str,
    size_bytes: int | None = None,
    meta: dict[str, Any] | None = None,
) -> int | None:
    """Insert a media row; None on (item_id, path) conflict."""
    r = conn.execute(
        """
        INSERT INTO media (item_id, kind, t_ms, path, size_bytes, meta)
        VALUES (%s, %s, NULL, %s, %s, %s)
        ON CONFLICT (item_id, path) DO NOTHING
        RETURNING id
        """,
        (item_id, kind, path, size_bytes, Jsonb(meta or {})),
    ).fetchone()
    return r[0] if r else None


def media_rows_for_pull(
    conn: psycopg.Connection,
    source_id: int | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """post_media rows not yet pulled (file_present=false)."""
    sql = """
        SELECT m.id, m.item_id, m.path, m.meta
        FROM media m JOIN items i ON i.id = m.item_id
        WHERE m.kind = 'post_media'
          AND (m.meta->>'file_present' IS NULL
               OR m.meta->>'file_present' = 'false')
    """
    params: list[Any] = []
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    sql += " ORDER BY m.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return [
        {"id": r[0], "item_id": r[1], "path": r[2], "meta": r[3]}
        for r in conn.execute(sql, params).fetchall()
    ]


def mark_media_pulled(
    conn: psycopg.Connection, media_id: int, path: str
) -> None:
    conn.execute(
        "UPDATE media SET path = %s, meta = meta || %s::jsonb WHERE id = %s",
        (path, Jsonb({"file_present": True, "pulled_at": _now_iso()}), media_id),
    )
    conn.commit()


def mark_media_error(conn: psycopg.Connection, media_id: int, error: str) -> None:
    conn.execute(
        "UPDATE media SET meta = meta || %s::jsonb WHERE id = %s",
        (Jsonb({"pull_error": error}), media_id),
    )
    conn.commit()
