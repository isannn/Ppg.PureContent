"""REST API v1 read-only endpoints for consumers (FR-020).

JSON contract on top of the same db helpers the HTML pages use;
mounted under /api/v1 inside create_app.
"""

from __future__ import annotations

from typing import Any, Iterator

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from .. import db
from ..config import Config
from .html import opt_int


def _conn(config: Config) -> Iterator[Any]:
    conn = db.get_conn(config.pg_conn)
    try:
        yield conn
    finally:
        conn.close()


def _enc(rows: Any) -> Any:
    """Make psycopg rows JSON-safe: Decimal->float, datetime->iso."""
    if isinstance(rows, list):
        return [_enc(r) for r in rows]
    if isinstance(rows, dict):
        return {k: _enc(v) for k, v in rows.items()}
    if hasattr(rows, "isoformat"):
        return rows.isoformat()
    try:
        import decimal

        if isinstance(rows, decimal.Decimal):
            return float(rows)
    except Exception:
        pass
    return rows


def api_router(config: Config) -> APIRouter:
    """Build the /api/v1 router bound to the app's config."""
    router = APIRouter(prefix="/api/v1")

    def conn_ctx():
        return db.get_conn(config.pg_conn)

    @router.get("/status")
    def status() -> JSONResponse:
        with conn_ctx() as conn:
            matrix = db.status_matrix(conn)
            counts = db.chunk_counts(conn)
            runs = db.list_runs(conn, limit=10)
        return JSONResponse(_enc({
            "items": [{"kind": k, "status": s, "count": c} for k, s, c in matrix],
            "chunks": [{"kind": k, "count": c} for k, c in counts],
            "runs": runs,
        }))

    @router.get("/sources")
    def sources() -> JSONResponse:
        with conn_ctx() as conn:
            rows = conn.execute(
                """
                SELECT s.id, s.kind, s.ref, s.title, s.enabled, s.meta,
                       COUNT(i.id) AS items_count
                FROM sources s LEFT JOIN items i ON i.source_id = s.id
                GROUP BY s.id ORDER BY s.id
                """
            ).fetchall()
        return JSONResponse(_enc([
            {"id": r[0], "kind": r[1], "ref": r[2], "title": r[3],
             "enabled": r[4], "meta": r[5], "items_count": r[6]}
            for r in rows
        ]))

    @router.get("/items")
    def items(
        kind: str = Query(""), status: str = Query(""),
        source_id: str = Query(""), q: str = Query(""),
        limit: str = Query(""), offset: str = Query(""),
    ) -> JSONResponse:
        lim = opt_int(limit) or 50
        off = opt_int(offset) or 0
        with conn_ctx() as conn:
            rows, total = db.items_page(
                conn, kind or None, status or None,
                opt_int(source_id), q or None,
                off // lim, lim,
            )
        return JSONResponse(_enc({"total": total, "items": rows}))

    @router.get("/items/{item_id}")
    def item(item_id: int) -> JSONResponse:
        with conn_ctx() as conn:
            detail = db.item_detail(conn, item_id)
        if not detail:
            return JSONResponse({"error": "item not found"}, status_code=404)
        return JSONResponse(_enc(detail))

    @router.get("/search")
    def search(
        q: str = Query(""), kind: str = Query(""),
        item_kind: str = Query(""), limit: str = Query(""),
    ) -> JSONResponse:
        from .. import search as fts

        with conn_ctx() as conn:
            hits = fts.search_chunks(
                conn, q, kind or None, None, item_kind or None,
                opt_int(limit) or 20,
            )
        return JSONResponse(_enc({"hits": hits}))

    @router.get("/summaries")
    def summaries(
        item_id: str = Query(""), level: str = Query(""),
        limit: str = Query(""),
    ) -> JSONResponse:
        iid = opt_int(item_id)
        sql = """
            SELECT id, item_id, level, seq, model, created_at, text
            FROM summaries WHERE TRUE
        """
        params: list[Any] = []
        if iid:
            sql += " AND item_id = %s"
            params.append(iid)
        if level:
            sql += " AND level = %s"
            params.append(level)
        sql += " ORDER BY id LIMIT %s"
        params.append(opt_int(limit) or 100)
        with conn_ctx() as conn:
            rows = conn.execute(sql, params).fetchall()
        return JSONResponse(_enc([
            {"id": r[0], "item_id": r[1], "level": r[2], "seq": r[3],
             "model": r[4], "created_at": r[5], "text": r[6]}
            for r in rows
        ]))

    return router
