"""Ops/reporting layer: status report, retry of failed items (FR-009).

Read-mostly commands assembling human-readable output over the
catalog; retry resets failed items back into the `new` queue.
"""

from __future__ import annotations

import json
from typing import Any

from . import db

_RUNS_SHOWN = 8
_FAILED_SHOWN = 5


def _item_error(meta: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract (stage, error) from item meta error keys."""
    for key in db.STAGE_KEYS:
        node = meta.get(key)
        if isinstance(node, dict) and node.get("error"):
            return key, str(node["error"])[:80]
    return None, None


def _fmt_ts(ts: Any) -> str:
    return ts.strftime("%m-%d %H:%M") if ts else "-"


def build_status_report(conn) -> str:
    """Aggregate catalog state into a text report (FT-1)."""
    lines: list[str] = []
    # items kind x status matrix
    matrix = db.status_matrix(conn)
    kinds = sorted({k for k, _, _ in matrix})
    statuses = sorted({s for _, s, _ in matrix})
    lines.append("items:")
    lines.append("kind\t" + "\t".join(statuses))
    counts = {(k, s): c for k, s, c in matrix}
    for kind in kinds:
        lines.append(kind + "\t" + "\t".join(str(counts.get((kind, s), 0)) for s in statuses))
    lines.append("")
    # chunks by kind
    lines.append("chunks:")
    for kind, cnt in db.chunk_counts(conn):
        lines.append(f"{kind}\t{cnt}")
    lines.append("")
    # recent runs
    lines.append("recent runs:")
    lines.append("id\tkind\tstatus\tstarted\tstats")
    for run in db.recent_runs(conn, _RUNS_SHOWN):
        stats = json.dumps(run["stats"], ensure_ascii=False)[:60]
        err = f"  err: {str(run['error'])[:40]}" if run["error"] else ""
        lines.append(
            f"{run['id']}\t{run['kind']}\t{run['status']}\t"
            f"{_fmt_ts(run['started_at'])}\t{stats}{err}"
        )
    lines.append("")
    # top failed items
    failed = db.top_failed_items(conn, _FAILED_SHOWN)
    if failed:
        lines.append("recent failed items:")
        lines.append("id\tkind\tstatus\tstage\ttitle\terror")
        for item in failed:
            stage, error = _item_error(item["meta"])
            lines.append(
                f"{item['id']}\t{item['kind']}\t{item['status']}\t"
                f"{stage or '-'}\t{(item['title'] or '')[:40]}\t{error or '-'}"
            )
    else:
        lines.append("no failed items")
    return "\n".join(lines)


def run_retry(
    conn,
    kind: str | None = None,
    source_id: int | None = None,
    item_id: int | None = None,
    stage: str | None = None,
    dry: bool = False,
) -> tuple[int, list[int]]:
    """Reset failed items to `new`; returns (count, ids) (FT-2)."""
    if stage is not None and stage not in db.STAGE_KEYS:
        raise ValueError(f"unknown stage: {stage} (one of {db.STAGE_KEYS})")
    return db.retry_items(
        conn, kind=kind, source_id=source_id, item_id=item_id,
        stage=stage, dry=dry,
    )
