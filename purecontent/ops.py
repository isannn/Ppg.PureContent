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


# --- progress dashboard (FR-024) ----------------------------------------------


def coverage_report(conn) -> list[dict[str, Any]]:
    """Per-kind coverage: total items, with chunks/summaries/media."""
    sql = """
        SELECT i.kind,
               COUNT(*) AS total,
               COUNT(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM chunks c WHERE c.item_id = i.id)) AS with_chunks,
               COUNT(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM summaries s WHERE s.item_id = i.id
                     AND s.level = 'item')) AS with_summary,
               COUNT(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM media m WHERE m.item_id = i.id)) AS with_media
        FROM items i GROUP BY i.kind ORDER BY i.kind
    """
    return [
        {"kind": r[0], "total": r[1], "with_chunks": r[2],
         "with_summary": r[3], "with_media": r[4]}
        for r in conn.execute(sql).fetchall()
    ]


def eta_report(conn) -> dict[str, Any]:
    """Items/hour from last 5 completed extract/summarize runs → ETA."""
    rows = conn.execute(
        """
        SELECT kind, stats,
               EXTRACT(EPOCH FROM (finished_at - started_at)) / 3600.0 AS hours
        FROM runs
        WHERE kind IN ('extract', 'summarize') AND status = 'ok'
        ORDER BY finished_at DESC LIMIT 5
        """
    ).fetchall()
    out = {"items_per_hour": 0.0, "pending": {}, "eta_hours": {}}
    total_items = total_hours = 0.0
    for kind, stats, hours in rows or []:
        done = (stats or {}).get("items_done", 0)
        if hours and hours > 0:
            total_items += done
            total_hours += float(hours)
    if total_hours > 0:
        out["items_per_hour"] = round(total_items / total_hours, 2)
    pend = conn.execute(
        "SELECT kind, COUNT(*) FROM items WHERE status != 'summarized' "
        "GROUP BY kind"
    ).fetchall()
    out["pending"] = {k: c for k, c in pend}
    if out["items_per_hour"] > 0:
        total_pending = sum(out["pending"].values())
        out["eta_hours"]["all"] = round(
            total_pending / out["items_per_hour"], 2
        )
    return out


def build_progress_report(conn) -> str:
    """Human-readable coverage+ETA block for `status --progress`."""
    lines = ["== coverage =="]
    lines.append(f"{'kind':<8} {'total':>7} {'chunks':>7} {'summary':>8} {'media':>7}")
    for r in coverage_report(conn):
        pct = (100 * r["with_summary"] / r["total"]) if r["total"] else 0
        lines.append(
            f"{r['kind']:<8} {r['total']:>7} {r['with_chunks']:>7} "
            f"{r['with_summary']:>8} {r['with_media']:>7}  ({pct:.0f}% summ)"
        )
    eta = eta_report(conn)
    lines.append(f"== eta == {eta['items_per_hour']} items/h")
    if eta["eta_hours"]:
        lines.append(f"pending total {sum(eta['pending'].values())} "
                     f"→ ~{eta['eta_hours']['all']}h")
    return "\n".join(lines)


def run_process(conn, config, item_ids: list[int]) -> dict[str, int]:
    """Item-scoped processing pipeline for triaged items (FR-035 FT-3).

    For every queued item run the extraction/summarization chain matching
    its kind, then flip triage queued -> done when the final status is a
    processed one. Non-queued items are skipped (idempotent re-runs);
    failures keep triage='queued' so the item stays retryable.
    """
    import logging

    from .extract import chapters, frames, transcripts
    from .summarize import summarize as summarize_mod

    log = logging.getLogger(__name__)
    stats = {"items_done": 0, "items_failed": 0, "items_skipped": 0}
    rows = db.items_by_ids(conn, item_ids)
    found = {r["id"] for r in rows}
    missing = [i for i in item_ids if i not in found]
    if missing:
        log.warning("process: unknown item ids %s", missing)
        stats["items_skipped"] += len(missing)
    for row in rows:
        if row["triage"] != "queued":
            log.info(
                "process item %s: triage=%s — skipped", row["id"], row["triage"]
            )
            stats["items_skipped"] += 1
            continue
        run_id = db.run_start(conn, "process", source_id=row["source_id"])
        try:
            kind = row["kind"]
            if kind == "video":
                transcripts.run_extract(conn, config, item_id=row["id"])
                if row["src_frames"]:
                    frames.run_frames(conn, config, item_id=row["id"])
                summarize_mod.run_summarize(
                    conn, config, item_id=row["id"], kind="video"
                )
            elif kind == "book":
                chapters.run_chapters(conn, config, item_id=row["id"])
                summarize_mod.run_summarize(
                    conn, config, item_id=row["id"], kind="book"
                )
            else:
                # post/digest/album: text chunks arrive with the ingest,
                # single-item summarize needs force past the status gate.
                summarize_mod.run_summarize(
                    conn, config, item_id=row["id"], kind=kind, force=True
                )
            status = conn.execute(
                "SELECT status FROM items WHERE id = %s", (row["id"],)
            ).fetchone()[0]
            if status in ("extracted", "summarized"):
                db.set_triage(conn, [row["id"]], "done")
                stats["items_done"] += 1
                db.run_finish(conn, run_id, "ok", {"item_id": row["id"], "final_status": status})
                log.info("process item %s done (%s)", row["id"], status)
            else:
                stats["items_failed"] += 1
                db.run_finish(
                    conn, run_id, "error", {"item_id": row["id"]},
                    error=f"final status {status}",
                )
                log.warning("process item %s: final status %s", row["id"], status)
        except Exception as exc:
            stats["items_failed"] += 1
            db.run_finish(
                conn, run_id, "error", {"item_id": row["id"]}, error=str(exc)[:500]
            )
            log.error("process item %s failed: %s", row["id"], exc)
    return stats
