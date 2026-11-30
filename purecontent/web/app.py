"""FastAPI application: read-mostly catalog browser (FR-012)."""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
)

from .. import db, ops
from ..config import Config
from .html import badge, esc, opt_int, page, table

log = logging.getLogger(__name__)

PAGE_SIZE = 50
_CHUNKS_PREVIEW = 5


@contextmanager
def _conn(config: Config) -> Iterator[Any]:
    conn = db.get_conn(config.pg_conn)
    try:
        yield conn
    finally:
        conn.close()


def create_app(config: Config) -> FastAPI:
    app = FastAPI(title="PureContent")
    app.state.config = config

    @app.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        with _conn(config) as conn:
            matrix = db.status_matrix(conn)
            chunks = db.chunk_counts(conn)
            runs = db.recent_runs(conn, 8)
            failed = db.top_failed_items(conn, 5)
        kinds = sorted({k for k, _, _ in matrix})
        statuses = sorted({s for _, s, _ in matrix})
        counts = {(k, s): c for k, s, c in matrix}
        rows = [
            [f"<b>{esc(k)}</b>"] + [str(counts.get((k, s), 0)) for s in statuses]
            for k in kinds
        ]
        body = (
            '<form method="post" action="/run">'
            'stages: <input name="stages" size="40" '
            'placeholder="sync,scan,subscope,transcripts,frames,chapters,summarize (empty=all)">'
            '<button type="submit">run pipeline</button></form>'
        )
        body += "<h3>items</h3>" + table(["kind"] + statuses, rows)
        body += "<h3>chunks</h3>" + table(["kind", "count"], chunks)
        body += "<h3>recent runs</h3>" + table(
            ["id", "kind", "status", "started", "stats", "error"],
            [
                [
                    r["id"], esc(r["kind"]), badge(r["status"]),
                    esc(r["started_at"].strftime("%m-%d %H:%M") if r["started_at"] else ""),
                    esc(json.dumps(r["stats"], ensure_ascii=False)[:60]),
                    esc(r["error"] or ""),
                ]
                for r in runs
            ],
        )
        if failed:
            body += "<h3>recent failed items</h3>" + table(
                ["id", "kind", "status", "title"],
                [
                    [
                        f'<a href="/items/{i["id"]}">{i["id"]}</a>',
                        esc(i["kind"]), badge(i["status"]),
                        esc((i["title"] or "")[:60]),
                    ]
                    for i in failed
                ],
            )
        return page("dashboard", body)

    @app.get("/sources", response_class=HTMLResponse)
    def sources() -> str:
        with _conn(config) as conn:
            rows = conn.execute(
                """SELECT s.id, s.kind, s.ref, s.title, s.enabled,
                          COUNT(i.id) AS items, s.last_seen_at
                   FROM sources s LEFT JOIN items i ON i.source_id = s.id
                   GROUP BY s.id ORDER BY s.id"""
            ).fetchall()
        add_form = (
            '<form method="post" action="/sources">'
            '<input name="kind" size="12" placeholder="yt_video">'
            '<input name="ref" size="30" placeholder="url/path/@chan">'
            '<input name="title" size="20" placeholder="title">'
            '<button type="submit">+add</button></form>'
        )
        return page("sources", add_form + table(
            ["id", "kind", "ref", "title", "enabled", "items", "last_seen", "actions"],
            [
                [
                    r[0], esc(r[1]), esc(r[2]), esc(r[3]), r[4], r[5],
                    esc(r[6].strftime("%m-%d %H:%M") if r[6] else ""),
                    f'<form method="post" action="/sources/{r[0]}/retry" style="display:inline"><button>retry</button></form>'
                    f'<form method="post" action="/sources/{r[0]}/toggle" style="display:inline"><button>{"off" if r[4] else "on"}</button></form>',
                ]
                for r in rows
            ],
        ))

    @app.get("/items", response_class=HTMLResponse)
    def items(
        kind: str | None = Query(None),
        status: str | None = Query(None),
        source_id: str | None = Query(None),
        q: str | None = Query(None),
        page_: str | None = Query(None, alias="page"),
    ) -> str:
        sid = opt_int(source_id)
        page_no = opt_int(page_) or 0
        with _conn(config) as conn:
            rows, total = db.items_page(
                conn, kind=kind, status=status, source_id=sid,
                q=q, page=page_no, size=PAGE_SIZE,
            )
        body = f"<p>total: {total}</p>" + table(
            ["id", "kind", "status", "title", "ext_id", "source"],
            [
                [
                    f'<a href="/items/{r["id"]}">{r["id"]}</a>',
                    esc(r["kind"]), badge(r["status"]),
                    esc((r["title"] or "")[:70]), esc(r["ext_id"][:30]),
                    esc(r["source_ref"][:40]),
                ]
                for r in rows
            ],
        )
        qs = f"kind={kind or ''}&status={status or ''}&source_id={sid or ''}&q={q or ''}"
        body += '<p class="pager">'
        if page_no > 0:
            body += f'<a href="/items?page={page_no-1}&{qs}">← prev</a>'
        if (page_no + 1) * PAGE_SIZE < total:
            body += f'<a href="/items?page={page_no+1}&{qs}">next →</a>'
        body += "</p>"
        return page(f"items — {total}", body)

    @app.get("/items/{item_id}", response_class=HTMLResponse)
    def item(request: Request, item_id: int, full: str | None = Query(None)) -> str:
        show_all = bool(opt_int(full))
        with _conn(config) as conn:
            it = db.item_detail(conn, item_id)
        if not it:
            return HTMLResponse(page("not found", "<p>item not found</p>"), status_code=404)
        retry = (
            f'<form class="retry" method="post" action="/items/{item_id}/retry">'
            f'<button>retry → new</button></form>'
            if it["status"] in ("failed", "needs_ocr")
            else ""
        )
        body = table(["field", "value"], [
            ["id", it["id"]],
            ["kind", esc(it["kind"])],
            ["status", badge(it["status"]) + " " + retry],
            ["title", esc(it["title"])],
            ["author", esc(it["author"])],
            ["lang", esc(it["lang"])],
            ["source", esc(it["source_ref"])],
            ["ext_id", esc(it["ext_id"])],
            ["published_at", esc(it["published_at"])],
            ["path", esc(it["path"])],
            ["meta", f"<pre>{esc(json.dumps(it['meta'], ensure_ascii=False, indent=2, default=str)[:3000])}</pre>"],
        ])
        if it["summaries"]:
            body += "<h3>summaries</h3>" + "".join(
                f"<h4>{esc(s['level'])} seq={s['seq']}</h4><pre>{esc(s['text'][:4000])}</pre>"
                for s in it["summaries"]
            )
        if it["media"]:
            body += "<h3>media</h3>" + "".join(
                f'<p><img src="/media/{m["id"]}" style="max-width:320px"> '
                f"t={m['t_ms']}ms {esc(m['path'])}</p>"
                for m in it["media"][:20]
            )
        chunks = it["chunks"] if show_all else it["chunks"][:_CHUNKS_PREVIEW]
        if chunks:
            body += f"<h3>chunks ({len(it['chunks'])})</h3>"
            body += "".join(
                f"<h4>#{c['seq']} {esc(c['kind'])} {esc(c.get('heading') or '')}</h4>"
                f"<pre>{esc(c['text'][:3000])}</pre>"
                for c in chunks
            )
            if not show_all and len(it["chunks"]) > _CHUNKS_PREVIEW:
                body += f'<p><a href="/items/{item_id}?full=1">show all {len(it["chunks"])} chunks</a></p>'
        return page(f"item {item_id}", body)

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
    def retry(item_id: int) -> RedirectResponse:
        with _conn(config) as conn:
            ops.run_retry(conn, item_id=item_id)
        return RedirectResponse(f"/items/{item_id}", status_code=303)

    # --- actions (FR-023) -------------------------------------------------------

    @app.post("/run")
    def run_pipeline(stages: str = Form("")):
        from pathlib import Path as P

        lock = P(config.media_dir) / ".run.lock"
        if lock.exists():
            return JSONResponse(
                {"error": "pipeline already running"}, status_code=409
            )
        import subprocess
        import sys

        args = [sys.executable, "-m", "purecontent", "run"]
        if stages.strip():
            args += ["--only", stages.strip()]
        logf = open(
            P("logs") / "web-run.log", "a", encoding="utf-8"
        ) if P("logs").is_dir() else subprocess.DEVNULL
        subprocess.Popen(args, stdout=logf, stderr=subprocess.STDOUT,
                         cwd=str(P.cwd()))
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
    def runs(limit: str | None = Query(None)) -> str:
        with _conn(config) as conn:
            rows = db.list_runs(conn, limit=opt_int(limit) or 50)
        return page("runs", table(
            ["id", "kind", "status", "started", "finished", "stats", "error"],
            [
                [
                    r["id"], esc(r["kind"]), badge(r["status"]),
                    esc(r["started_at"].strftime("%m-%d %H:%M") if r["started_at"] else ""),
                    esc(r["finished_at"].strftime("%m-%d %H:%M") if r["finished_at"] else ""),
                    esc(json.dumps(r["stats"], ensure_ascii=False)[:60]),
                    esc(r["error"] or ""),
                ]
                for r in rows
            ],
        ))

    @app.get("/search", response_class=HTMLResponse)
    def search(
        q: str = Query(""),
        kind: str = Query(""),
        item_kind: str = Query(""),
        limit: str | None = Query(None),
    ) -> str:
        from .. import search as fts

        lim = opt_int(limit) or 20

        form = (
            '<form method="get" action="/search">'
            f'<input name="q" value="{esc(q)}" size="40" placeholder="search chunks">'
            f'<input name="kind" value="{esc(kind)}" size="12" placeholder="chunk kind">'
            f'<input name="item_kind" value="{esc(item_kind)}" size="10" placeholder="item kind">'
            '<button type="submit">search</button></form>'
        )
        rows: list[list[Any]] = []
        if q.strip():
            with _conn(config) as conn:
                hits = fts.search_chunks(
                    conn, q, kind or None, None, item_kind or None, lim
                )
            rows = [
                [
                    f'<a href="/items/{h["item_id"]}">{h["item_id"]}</a>',
                    esc(h["item_kind"]), esc((h["title"] or "")[:50]),
                    esc(h["source_ref"]), esc(h["chunk_kind"]),
                    esc(str(h["rank"])),
                    h["snippet"],  # already-escaped << >> markers safe
                ]
                for h in hits
            ]
        return page(
            "search",
            form + table(
                ["item", "kind", "title", "source", "chunk", "rank", "snippet"],
                rows,
            ),
        )

    @app.get("/progress", response_class=HTMLResponse)
    def progress() -> str:
        with _conn(config) as conn:
            cov = ops.coverage_report(conn)
            eta = ops.eta_report(conn)
        body = "<h3>coverage</h3>" + table(
            ["kind", "total", "chunks", "summary", "media", "%summ"],
            [
                [
                    esc(r["kind"]), r["total"], r["with_chunks"],
                    r["with_summary"], r["with_media"],
                    f"{100 * r['with_summary'] // max(r['total'], 1)}%",
                ]
                for r in cov
            ],
        )
        body += (
            f"<h3>eta</h3><p>{eta['items_per_hour']} items/h; "
            f"pending {sum(eta['pending'].values())}"
            + (f" → ~{eta['eta_hours']['all']}h" if eta["eta_hours"] else "")
            + "</p>"
        )
        return page("progress", body)

    from .api import api_router

    app.include_router(api_router(config))
    return app
