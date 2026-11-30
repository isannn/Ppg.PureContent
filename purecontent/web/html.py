"""Minimal HTML helpers — string-built pages, no Jinja (FR-012)."""

from __future__ import annotations

import html as _html
from typing import Any, Iterable


def esc(s: Any) -> str:
    return _html.escape("" if s is None else str(s))


def opt_int(v: str | None) -> int | None:
    """Parse an optional int query param; '' or garbage -> None."""
    try:
        return int(v) if v else None
    except (TypeError, ValueError):
        return None


def badge(status: str | None) -> str:
    colors = {
        "new": "#888", "extracting": "#b60", "extracted": "#07a",
        "summarized": "#0a0", "failed": "#c00", "needs_ocr": "#a6a",
        "ok": "#0a0", "error": "#c00", "running": "#b60",
    }
    c = colors.get(status or "", "#888")
    return f'<span style="color:{c};font-weight:600">{esc(status)}</span>'


def table(headers: Iterable[str], rows: Iterable[Iterable[str]]) -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>"
        for row in rows
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>PureContent — {esc(title)}</title>
<style>
 body {{ font: 14px/1.45 Consolas,monospace; margin: 24px; max-width: 1200px }}
 table {{ border-collapse: collapse; margin: 12px 0 }}
 th, td {{ border: 1px solid #ccc; padding: 4px 10px; text-align: left;
          vertical-align: top }}
 th {{ background: #f0f0f0 }}
 nav a {{ margin-right: 16px }}
 pre {{ background: #f7f7f7; padding: 10px; white-space: pre-wrap;
       max-height: 400px; overflow: auto }}
 form.retry {{ display: inline }}
 .pager a {{ margin-right: 10px }}
</style></head><body>
<nav><a href="/">dashboard</a><a href="/sources">sources</a>
<a href="/items">items</a><a href="/runs">runs</a></nav><hr>
<h2>{esc(title)}</h2>
{body}
</body></html>"""
