"""FastAPI application: catalog browser + pipeline control (FR-012/023/034)."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, Form, Header, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import db, ops
from ..config import Config
from .html import opt_int

log = logging.getLogger(__name__)

PAGE_SIZE = 50
_CHUNKS_PREVIEW = 5
_LOG_TAIL = 14
_WEB_DIR = Path(__file__).parent
_ALL_STATUSES = [
    "new", "extracting", "extracted", "summarized", "needs_ocr", "failed",
]
_ALL_KINDS = ["video", "book", "post", "digest", "album"]
_SOURCE_STAGES = {
    "transcripts": "extract transcripts",
    "frames": "extract frames",
    "summarize": "summarize",
    "drain": "drain",
}


@contextmanager
def _conn(config: Config) -> Iterator[Any]:
    conn = db.get_conn(config.pg_conn)
    try:
        yield conn
    finally:
        conn.close()


def _lock_path(config: Config) -> Path:
    return Path(config.media_dir) / ".run.lock"


def _lock_info(config: Config) -> str | None:
    p = _lock_path(config)
    return p.read_text(encoding="utf-8", errors="replace").strip() if p.exists() else None


def _log_tail(n: int = _LOG_TAIL) -> str:
    logf = Path("logs") / "web-run.log"
    if not logf.is_file():
        return ""
    lines = logf.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-n:])


def _build_run_cmd(
    config: Config, stages: list[str], limit: int | None, source_id: int | None
) -> list[str]:
    """Shell command string list for cmd /c (lock-aware when per-source)."""
    py = sys.executable
    lim = f" --limit {limit}" if limit else ""
    if source_id:
        cmds = [
            f'"{py}" -m purecontent {_SOURCE_STAGES[s]} --source {source_id}{lim}'
            for s in stages if s in _SOURCE_STAGES
        ]
        lock = _lock_path(config)
        chain = " && ".join(cmds) or "echo no-op"
        return [f'echo.>"{lock}" & ({chain}) & del "{lock}"']
    args = f'"{py}" -m purecontent run'
    if stages:
        args += f" --only {','.join(stages)}"
    args += lim
    return [args]


def _spawn(cmd: str) -> None:
    logf = Path("logs")
    out = (
        open(logf / "web-run.log", "a", encoding="utf-8")
        if logf.is_dir() else subprocess.DEVNULL
    )
    subprocess.Popen(
        ["cmd", "/c", cmd], stdout=out, stderr=subprocess.STDOUT,
        cwd=str(Path.cwd()),
    )


def create_app(config: Config) -> FastAPI:
    app = FastAPI(title="PureContent")
    app.state.config = config
    tpl = Jinja2Templates(directory=str(_WEB_DIR / "templates"))
    tpl.env.filters["tojson"] = (
        lambda v, indent=None: json.dumps(
            v, ensure_ascii=False, default=str, indent=indent
        )
    )
    app.mount(
        "/static", StaticFiles(directory=str(_WEB_DIR / "static")),
        name="static",
    )

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        with _conn(config) as conn:
            matrix = db.status_matrix(conn)
            chunks = db.chunk_counts(conn)
            runs = db.recent_runs(conn, 8)
            failed = db.top_failed_items(conn, 5)
            inbox_n = db.inbox_count(conn)
        kinds = sorted({k for k, _, _ in matrix})
        statuses = sorted({s for _, s, _ in matrix})
        counts = {(k, s): c for k, s, c in matrix}
        rows = [
            {"kind": k,
             "counts": {s: counts.get((k, s), 0) for s in statuses}}
            for k in kinds
        ]
        return tpl.TemplateResponse(
            request, "dashboard.html",
            {"title": "dashboard", "statuses": statuses, "matrix": rows,
             "chunks": chunks, "runs": runs, "failed": failed,
             "inbox_n": inbox_n},
        )

    @app.get("/sources", response_class=HTMLResponse)
    def sources(request: Request):
        with _conn(config) as conn:
            rows = conn.execute(
                """SELECT s.id, s.kind, s.ref, s.title, s.enabled,
                          COUNT(i.id) AS items, s.last_seen_at
                   FROM sources s LEFT JOIN items i ON i.source_id = s.id
                   GROUP BY s.id ORDER BY s.id"""
            ).fetchall()
        return tpl.TemplateResponse(
            request, "sources.html", {"title": "sources", "rows": rows}
        )

    def _items_ctx(
        kind: str | None, status: str | None, sid: int | None,
        q: str | None, page_no: int, triage: str | None = None,
    ) -> dict[str, Any]:
        with _conn(config) as conn:
            rows, total = db.items_page(
                conn, kind=kind, status=status, source_id=sid,
                q=q, page=page_no, size=PAGE_SIZE, triage=triage,
            )
        qs = (
            f"kind={kind or ''}&status={status or ''}"
            f"&source_id={sid or ''}&q={q or ''}&triage={triage or ''}"
        )
        return {
            "rows": rows, "total": total, "qs": qs, "page_no": page_no,
            "page_size": PAGE_SIZE, "kind": kind, "status": status,
            "source_id": sid, "q": q, "triage": triage,
            "kinds": _ALL_KINDS, "all_statuses": _ALL_STATUSES,
            "all_triages": ["inbox", "queued", "done", "skipped"],
        }

    @app.get("/items", response_class=HTMLResponse)
    def items(
        request: Request,
        kind: str | None = Query(None),
        status: str | None = Query(None),
        source_id: str | None = Query(None),
        q: str | None = Query(None),
        triage: str | None = Query(None),
        page_: str | None = Query(None, alias="page"),
    ):
        ctx = _items_ctx(
            kind, status, opt_int(source_id), q, opt_int(page_) or 0, triage
        )
        return tpl.TemplateResponse(
            request, "items.html", {"title": f"items — {ctx['total']}", **ctx}
        )

    @app.get("/partials/items", response_class=HTMLResponse)
    def items_partial(
        request: Request,
        kind: str | None = Query(None),
        status: str | None = Query(None),
        source_id: str | None = Query(None),
        q: str | None = Query(None),
        triage: str | None = Query(None),
        page_: str | None = Query(None, alias="page"),
    ):
        ctx = _items_ctx(
            kind, status, opt_int(source_id), q, opt_int(page_) or 0, triage
        )
        return tpl.TemplateResponse(
            request, "partials/items_table.html", ctx
        )

    @app.get("/partials/run_status", response_class=HTMLResponse)
    def run_status(request: Request):
        info = _lock_info(config)
        return tpl.TemplateResponse(
            request, "partials/run_status.html",
            {"running": info is not None, "lock_info": info,
             "tail": _log_tail() if info else ""},
        )

    @app.get("/items/{item_id}", response_class=HTMLResponse)
    def item(
        request: Request, item_id: int, full: str | None = Query(None)
    ):
        show_all = bool(opt_int(full))
        with _conn(config) as conn:
            it = db.item_detail(conn, item_id)
        if not it:
            return HTMLResponse(
                tpl.get_template("notfound.html").render(
                    request=request, title="not found",
                ),
                status_code=404,
            )
        chunks = it["chunks"] if show_all else it["chunks"][:_CHUNKS_PREVIEW]
        return tpl.TemplateResponse(
            request, "item.html",
            {"title": f"item {item_id}", "it": it, "chunks": chunks,
             "show_all": show_all, "preview": _CHUNKS_PREVIEW},
        )

    @app.get("/media/{media_id}")
    def media(media_id: int) -> FileResponse:
        with _conn(config) as conn:
            m = db.media_row(conn, media_id)
        if not m:
            return HTMLResponse("not found", status_code=404)
        root = Path(config.media_dir).resolve()
        path = (root / m["path"]).resolve()
        if root not in path.parents or not path.is_file():
            return HTMLResponse("not found", status_code=404)
        return FileResponse(path)

    @app.post("/items/{item_id}/retry")
    def retry(request: Request, item_id: int) -> RedirectResponse:
        with _conn(config) as conn:
            ops.run_retry(conn, item_id=item_id)
        back = request.headers.get("referer") or f"/items/{item_id}"
        return RedirectResponse(back, status_code=303)


    # --- inbox (FR-035) ---------------------------------------------------------

    def _inbox_ctx(
        kind: str | None, sid: int | None, page_no: int
    ) -> dict[str, Any]:
        with _conn(config) as conn:
            rows, total = db.inbox_page(
                conn, kind=kind, source_id=sid, page=page_no, size=PAGE_SIZE
            )
        qs = f"kind={kind or ''}&source_id={sid or ''}"
        return {
            "rows": rows, "total": total, "qs": qs, "page_no": page_no,
            "page_size": PAGE_SIZE, "kind": kind, "source_id": sid,
            "kinds": _ALL_KINDS,
        }

    @app.get("/inbox", response_class=HTMLResponse)
    def inbox(
        request: Request,
        kind: str | None = Query(None),
        source_id: str | None = Query(None),
        page_: str | None = Query(None, alias="page"),
    ):
        ctx = _inbox_ctx(kind, opt_int(source_id), opt_int(page_) or 0)
        return tpl.TemplateResponse(
            request, "inbox.html", {"title": f"inbox — {ctx['total']}", **ctx}
        )

    @app.get("/partials/inbox", response_class=HTMLResponse)
    def inbox_partial(
        request: Request,
        kind: str | None = Query(None),
        source_id: str | None = Query(None),
        page_: str | None = Query(None, alias="page"),
    ):
        ctx = _inbox_ctx(kind, opt_int(source_id), opt_int(page_) or 0)
        return tpl.TemplateResponse(
            request, "partials/inbox_table.html", ctx
        )

    def _triage_redirect(hx_request: str | None):
        if hx_request:
            return HTMLResponse(
                "", headers={"HX-Redirect": "/inbox"}, status_code=200
            )
        return RedirectResponse("/inbox", status_code=303)

    @app.post("/inbox/process")
    def inbox_process(
        ids: list[int] = Form(...),
        hx_request: str | None = Header(default=None, alias="hx-request"),
    ):
        with _conn(config) as conn:
            moved = db.triage_inbox_transition(conn, ids, "queued")
        if not moved:
            return _triage_redirect(hx_request)
        if _lock_path(config).exists():
            # pipeline/process busy — items stay queued, a later run picks them
            log.warning("process spawn deferred: lock held, ids=%s", moved)
            return _triage_redirect(hx_request)
        items = " ".join(f"--item {i}" for i in moved)
        _spawn(f'"{sys.executable}" -m purecontent process {items}')
        return _triage_redirect(hx_request)

    @app.post("/inbox/skip")
    def inbox_skip(
        ids: list[int] = Form(...),
        hx_request: str | None = Header(default=None, alias="hx-request"),
    ):
        with _conn(config) as conn:
            db.triage_inbox_transition(conn, ids, "skipped")
        return _triage_redirect(hx_request)

    # --- actions (FR-023/034) -------------------------------------------------

    @app.post("/run")
    def run_pipeline(
        stages: str = Form(""), limit: str = Form(""),
        source_id: str = Form(""),
    ):
        if _lock_path(config).exists():
            return JSONResponse(
                {"error": "pipeline already running"}, status_code=409
            )
        from ..pipeline import STAGES

        wanted = [s.strip() for s in stages.split(",") if s.strip()]
        known = set(STAGES)
        if source_id.strip():
            unknown = [s for s in wanted if s not in _SOURCE_STAGES]
            if unknown:
                return JSONResponse(
                    {"error": f"unsupported stages for --source: {unknown}"
                     f" (allowed: {sorted(_SOURCE_STAGES)})"},
                    status_code=400,
                )
            wanted = wanted or list(_SOURCE_STAGES)
        else:
            unknown = [s for s in wanted if s not in known]
            if unknown:
                return JSONResponse(
                    {"error": f"unknown stages: {unknown}"}, status_code=400
                )
        lim = opt_int(limit)
        sid = opt_int(source_id)
        for cmd in _build_run_cmd(config, wanted, lim, sid):
            _spawn(cmd)
        return RedirectResponse("/", status_code=303)

    @app.post("/sources")
    def add_source(
        kind: str = Form(...), ref: str = Form(...), title: str = Form("")
    ) -> RedirectResponse:
        with _conn(config) as conn:
            db.upsert_source(conn, kind, ref, title or None, {})
        return RedirectResponse("/sources", status_code=303)

    @app.post("/sources/{source_id}/retry")
    def retry_source(source_id: int) -> RedirectResponse:
        with _conn(config) as conn:
            ops.run_retry(conn, source_id=source_id)
        return RedirectResponse("/sources", status_code=303)

    @app.post("/sources/{source_id}/toggle")
    def toggle_source(source_id: int) -> RedirectResponse:
        with _conn(config) as conn:
            row = conn.execute(
                "SELECT enabled FROM sources WHERE id = %s", (source_id,)
            ).fetchone()
            if row:
                db.set_source_enabled(conn, source_id, not row[0])
        return RedirectResponse("/sources", status_code=303)

    @app.get("/runs", response_class=HTMLResponse)
    def runs(request: Request, limit: str | None = Query(None)):
        with _conn(config) as conn:
            rows = db.list_runs(conn, limit=opt_int(limit) or 50)
        return tpl.TemplateResponse(
            request, "runs.html", {"title": "runs", "rows": rows}
        )

    @app.get("/search", response_class=HTMLResponse)
    def search(
        request: Request,
        q: str = Query(""),
        kind: str = Query(""),
        item_kind: str = Query(""),
        limit: str | None = Query(None),
    ):
        from .. import search as fts

        lim = opt_int(limit) or 20
        hits = None
        if q.strip():
            with _conn(config) as conn:
                hits = fts.search_chunks(
                    conn, q, kind or None, None, item_kind or None, lim
                )
        return tpl.TemplateResponse(
            request, "search.html",
            {"title": "search", "q": q, "kind": kind,
             "item_kind": item_kind, "hits": hits},
        )

    @app.get("/progress", response_class=HTMLResponse)
    def progress(request: Request):
        with _conn(config) as conn:
            cov = ops.coverage_report(conn)
            eta = ops.eta_report(conn)
        return tpl.TemplateResponse(
            request, "progress.html",
            {"title": "progress", "cov": cov, "eta": eta,
             "pending": sum(eta["pending"].values())},
        )

    from .api import api_router

    app.include_router(api_router(config))
    return app
