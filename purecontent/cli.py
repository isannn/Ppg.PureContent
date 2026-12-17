from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import asdict

from . import __version__, db
from .config import Config, load_config
from .db import db_status, init_db
from .log import setup_logging

log = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="purecontent",
        description="PureContent content catalog CLI",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "init-db",
        help="apply db/schema.sql to the catalog database (idempotent)",
    )
    p_st = sub.add_parser(
        "status",
        help="check the database connection and print table row counts",
    )
    p_st.add_argument("--progress", action="store_true",
                      help="coverage + ETA report (FR-024)")
    sources = sub.add_parser(
        "sources", help="manage content sources (YouTube ingest, FR-002)"
    )
    sources_sub = sources.add_subparsers(dest="sources_cmd", required=True)
    p_add = sources_sub.add_parser(
        "add", help="resolve a video/playlist/channel URL into the catalog"
    )
    p_add.add_argument("url")
    sources_sub.add_parser("list", help="list sources with item counts")
    p_sync = sources_sub.add_parser(
        "sync", help="re-resolve sources and pick up new items"
    )
    p_sync.add_argument(
        "source_id",
        nargs="?",
        type=int,
        help="sync a single source; omitted = all enabled yt_* sources",
    )
    extract = sub.add_parser(
        "extract", help="content extraction steps (transcripts, FR-003)"
    )
    extract_sub = extract.add_subparsers(dest="extract_cmd", required=True)
    p_tr = extract_sub.add_parser(
        "transcripts", help="pull subtitles / transcribe audio into chunks"
    )
    p_tr.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_tr.add_argument(
        "--source", type=int, dest="source_id", help="items of one source"
    )
    p_tr.add_argument("--limit", type=int, help="max items to process")
    p_tr.add_argument(
        "--force",
        action="store_true",
        help="reprocess items incl. 'failed' and replace existing chunks",
    )
    p_fr = extract_sub.add_parser(
        "frames", help="extract keyframes from videos (FR-004)"
    )
    p_fr.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_fr.add_argument(
        "--source", type=int, dest="source_id", help="items of one source"
    )
    p_fr.add_argument("--limit", type=int, help="max items to process")
    p_fr.add_argument(
        "--force",
        action="store_true",
        help="re-extract frames and replace existing media rows",
    )
    p_ch = extract_sub.add_parser(
        "chapters", help="extract book chapters into chunks (FR-007)"
    )
    p_ch.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_ch.add_argument(
        "--source", type=int, dest="source_id", help="items of one source"
    )
    p_ch.add_argument("--limit", type=int, help="max items to process")
    p_ch.add_argument(
        "--force",
        action="store_true",
        help="re-extract chapters incl. failed/needs_ocr",
    )
    p_ocr = extract_sub.add_parser(
        "ocr", help="OCR scanned pdf books via OCR_CMD (FR-013)"
    )
    p_ocr.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_ocr.add_argument(
        "--source", type=int, dest="source_id", help="items of one source"
    )
    p_ocr.add_argument("--limit", type=int, help="max items to process")
    p_ocr.add_argument(
        "--force",
        action="store_true",
        help="also retry failed items",
    )
    p_fo = extract_sub.add_parser(
        "frameocr", help="OCR video keyframes via OCR_CMD (FR-014)"
    )
    p_fo.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_fo.add_argument(
        "--source", type=int, dest="source_id", help="items of one source"
    )
    p_fo.add_argument("--limit", type=int, help="max items to process")
    p_fo.add_argument(
        "--force",
        action="store_true",
        help="re-ocr all frames incl. done/error",
    )
    p_set = sources_sub.add_parser(
        "set", help="set per-source flags (keyframes FR-004, drain FR-028)"
    )
    p_set.add_argument("source_id", type=int)
    p_set.add_argument(
        "--frames",
        choices=("on", "off"),
        help="opt the source in/out of keyframe extraction",
    )
    p_set.add_argument(
        "--drain",
        choices=("on", "off"),
        help="opt a Watch-Later source in/out of post-processing removal",
    )
    p_sum = sub.add_parser(
        "summarize", help="LLM map-reduce summaries of items (FR-005)"
    )
    p_sum.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_sum.add_argument(
        "--source", type=int, dest="source_id", help="items of one source"
    )
    p_sum.add_argument("--limit", type=int, help="max items to process")
    p_sum.add_argument(
        "--kind", default="video",
        help="item kind to summarize: video|book|post|digest (FR-016)",
    )
    p_sum.add_argument(
        "--force",
        action="store_true",
        help="recompute all sections and the item summary",
    )
    roots = sub.add_parser(
        "roots", help="book library roots registry (FR-006)"
    )
    roots_sub = roots.add_subparsers(dest="roots_cmd", required=True)
    p_radd = roots_sub.add_parser("add", help="register a library root")
    p_radd.add_argument("path")
    p_rm = roots_sub.add_parser("remove", help="disable a root (history kept)")
    p_rm.add_argument("root_id", type=int)
    roots_sub.add_parser("list", help="list book_dir sources")
    p_scan = sub.add_parser(
        "scan", help="walk book roots for files -> book items (FR-006)"
    )
    p_scan.add_argument(
        "root_id", nargs="?", type=int, help="single root; omitted = all enabled"
    )
    imp = sub.add_parser(
        "import", help="import external catalogs (SubScope, FR-008)"
    )
    imp_sub = imp.add_subparsers(dest="import_cmd", required=True)
    p_sub = imp_sub.add_parser(
        "subscope", help="import tg-channel posts from db_subscope"
    )
    p_sub.add_argument(
        "source_id", nargs="?", type=int,
        help="single tg source id; omitted = all enabled",
    )
    p_exp = sub.add_parser(
        "export", help="JSON dump of catalog items (FR-010)"
    )
    p_exp.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_exp.add_argument("--source", type=int, dest="source_id", help="items of one source")
    p_exp.add_argument("--kind", help="item kind: video|book|post")
    p_exp.add_argument("--status", help="item status filter")
    p_exp.add_argument("--limit", type=int, help="max items")
    p_exp.add_argument("-o", "--output", help="write JSON to file instead of stdout")
    p_exp.add_argument("--no-chunks", action="store_true", help="omit chunks")
    p_exp.add_argument("--no-summaries", action="store_true", help="omit summaries")
    p_exp.add_argument("--no-media", action="store_true", help="omit media")
    p_exp.add_argument("--since", help="only items created after ISO dt (FR-021)")
    p_exp.add_argument("--watermark", help="state json file with last_export (FR-021)")
    p_exp.add_argument("--format", default="json",
                       choices=["json", "ig", "cn"],
                       help="json|ig(InterviewGrocker)|cn(CurriculumNova) (FR-021)")
    p_ret = sub.add_parser(
        "retry", help="reset failed items back to new (FR-009)"
    )
    p_ret.add_argument("--kind", help="item kind: video|book|post")
    p_ret.add_argument("--source", type=int, dest="source_id", help="items of one source")
    p_ret.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_ret.add_argument("--stage", help="drop only this meta error key")
    p_ret.add_argument("--dry", action="store_true", help="report only, no changes")
    p_runs = sub.add_parser("runs", help="runs audit list/cleanup (FR-009)")
    runs_sub = p_runs.add_subparsers(dest="runs_cmd", required=True)
    p_rl = runs_sub.add_parser("list", help="list recent runs")
    p_rl.add_argument("--kind", help="run kind filter")
    p_rl.add_argument("--status", help="run status filter")
    p_rl.add_argument("--limit", type=int, default=20)
    p_rc = runs_sub.add_parser("cleanup", help="close stale running runs")
    p_rc.add_argument("--hours", type=int, default=2, help="stale threshold")
    p_run = sub.add_parser(
        "run", help="one full pipeline pass — for OS schedulers (FR-011)"
    )
    p_run.add_argument("--only", help="comma-separated stage names")
    p_run.add_argument("--skip", help="comma-separated stage names to skip")
    p_run.add_argument("--limit", type=int, help="max items per extract/summarize stage")
    p_run.add_argument("--force", action="store_true", help="override the run lock")
    p_run.add_argument("--dry", action="store_true", help="print stages only")
    p_pr = sub.add_parser(
        "process", help="item-scoped pipeline for triaged items (FR-035)"
    )
    p_pr.add_argument(
        "--item", type=int, dest="item_ids", action="append", required=True,
        help="item id; repeat for several",
    )
    p_web = sub.add_parser("web", help="catalog web UI (FR-012)")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8765)
    p_dg = sub.add_parser(
        "digest", help="daily digest items from tg posts (FR-016)"
    )
    p_dg.add_argument("--source", type=int, dest="source_id")
    p_dg.add_argument("--date", help="single day YYYY-MM-DD")
    p_dg.add_argument("--force", action="store_true", help="rebuild existing digests")
    p_al = sub.add_parser(
        "album", help="album items from tg grouped_id posts (FR-017)"
    )
    p_al.add_argument("--source", type=int, dest="source_id")
    p_al.add_argument("--force", action="store_true", help="rebuild existing albums")
    p_md = sub.add_parser(
        "media", help="tg post media register/pull (FR-018)"
    )
    md_sub = p_md.add_subparsers(dest="media_cmd", required=True)
    p_mreg = md_sub.add_parser("register", help="register media rows from meta.media")
    p_mreg.add_argument("--source", type=int, dest="source_id")
    p_mpull = md_sub.add_parser("pull", help="copy files from SUBSCOPE_MEDIA_DIR")
    p_mpull.add_argument("--source", type=int, dest="source_id")
    p_mpull.add_argument("--limit", type=int)
    p_srch = sub.add_parser(
        "search", help="full-text search over chunks (FR-019)"
    )
    p_srch.add_argument("query", help="search query (websearch syntax)")
    p_srch.add_argument("--kind", help="chunk kind: transcript|chapter|post_text")
    p_srch.add_argument("--item-kind", dest="item_kind", help="item kind filter")
    p_srch.add_argument("--source", type=int, dest="source_id")
    p_srch.add_argument("--limit", type=int, default=20)
    p_ins = sub.add_parser(
        "install", help="register `run` in OS scheduler (FR-022)"
    )
    p_ins.add_argument("--schedule", default="daily",
                       choices=["daily", "hourly", "weekly"])
    p_ins.add_argument("--time", dest="time_str", default="03:00")
    p_ins.add_argument("--name", default="PureContent")
    p_ins.add_argument("--dry", action="store_true", help="print only")
    p_ins.add_argument("--uninstall", action="store_true", help="remove task")
    p_dd = sub.add_parser(
        "dedup", help="mark cross-source duplicates (FR-025)"
    )
    p_dd.add_argument("--source", type=int, dest="source_id")
    p_dd.add_argument("--dry", action="store_true", help="report only")
    p_lg = sub.add_parser(
        "lang", help="detect chunk language -> items.lang (FR-026)"
    )
    p_lg.add_argument("--source", type=int, dest="source_id")
    p_lg.add_argument("--limit", type=int)
    p_lg.add_argument("--force", action="store_true")
    p_dr = sub.add_parser(
        "drain", help="remove processed items from Watch Later (FR-028)"
    )
    p_dr.add_argument("--item", type=int, dest="item_id", help="single item id")
    p_dr.add_argument(
        "--source", type=int, dest="source_id", help="items of one source"
    )
    p_dr.add_argument("--limit", type=int, help="max items to remove")
    p_dr.add_argument(
        "--dry", action="store_true", help="print eligible items, no removals"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config()
    setup_logging(config.log_level)
    try:
        if args.command == "init-db":
            init_db(config.pg_conn)
            print("db schema applied")
        elif args.command == "status":
            from . import ops

            conn = db.get_conn(config.pg_conn)
            try:
                if args.progress:
                    print(ops.build_progress_report(conn))
                else:
                    print(ops.build_status_report(conn))
            finally:
                conn.close()
        elif args.command == "sources":
            return _cmd_sources(args, config)
        elif args.command == "extract":
            return _cmd_extract(args, config)
        elif args.command == "summarize":
            return _cmd_summarize(args, config)
        elif args.command == "roots":
            return _cmd_roots(args, config)
        elif args.command == "scan":
            return _cmd_scan(args, config)
        elif args.command == "import":
            return _cmd_import(args, config)
        elif args.command == "export":
            return _cmd_export(args, config)
        elif args.command == "retry":
            return _cmd_retry(args, config)
        elif args.command == "runs":
            return _cmd_runs(args, config)
        elif args.command == "run":
            return _cmd_run(args, config)
        elif args.command == "process":
            return _cmd_process(args, config)
        elif args.command == "web":
            return _cmd_web(args, config)
        elif args.command == "digest":
            return _cmd_digest(args, config)
        elif args.command == "album":
            return _cmd_album(args, config)
        elif args.command == "media":
            return _cmd_media(args, config)
        elif args.command == "search":
            return _cmd_search(args, config)
        elif args.command == "install":
            return _cmd_install(args, config)
        elif args.command == "dedup":
            return _cmd_dedup(args, config)
        elif args.command == "lang":
            return _cmd_lang(args, config)
        elif args.command == "drain":
            return _cmd_drain(args, config)
    except RuntimeError as exc:
        log.error("%s", exc)
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


# --- sources commands (FR-002) -------------------------------------------------


def _cmd_sources(args: argparse.Namespace, config: Config) -> int:
    conn = db.get_conn(config.pg_conn)
    try:
        if args.sources_cmd == "list":
            _sources_list(conn)
        elif args.sources_cmd == "add":
            _sources_add(conn, args.url, config)
        elif args.sources_cmd == "set":
            _sources_set(conn, args.source_id, args.frames, args.drain)
        else:  # sync
            return _sources_sync(conn, args.source_id, config)
    finally:
        conn.close()
    return 0


def _resolve_and_store(conn, url: str, config: Config, run_id: int) -> int:
    """Resolve url, upsert the source, insert new items, finish the run."""
    from .ingest import youtube  # lazy: yt-dlp needed only for ingest
    from .ytcookies import cookie_opts

    try:
        src = youtube.resolve_source(
            url, config.pc_proxy, cookies=cookie_opts(config)
        )
        source_id = db.upsert_source(conn, src.kind, src.ref, src.title, src.meta)
        new_items = youtube.filter_new(src.items, db.existing_ext_ids(conn, source_id))
        inserted = db.insert_items(conn, source_id, (asdict(i) for i in new_items))
        stats = {
            "items_total": len(src.items),
            "items_new": inserted,
            "items_skipped_shorts": src.skipped_shorts,
        }
        db.run_finish(conn, run_id, "ok", stats, source_id=source_id)
        log.info("%s %s: %s", src.kind, src.ref, stats)
        print(
            f"{src.kind}\t{src.ref}\titems_total={stats['items_total']}"
            f"\titems_new={inserted}\tskipped_shorts={src.skipped_shorts}"
        )
        return source_id
    except Exception as exc:
        db.run_finish(conn, run_id, "error", error=str(exc))
        raise


def _sources_add(conn, url: str, config: Config) -> None:
    run_id = db.run_start(conn, "resolve")
    _resolve_and_store(conn, url, config, run_id)


def _sources_sync(conn, source_id: int | None, config: Config) -> int:
    yt_kinds = ("yt_video", "yt_playlist", "yt_channel")
    if source_id is not None:
        rows = conn.execute(
            "SELECT id, ref FROM sources WHERE id = %s", (source_id,)
        ).fetchall()
        if not rows:
            raise RuntimeError(f"source {source_id} not found")
    else:
        rows = conn.execute(
            "SELECT id, ref FROM sources WHERE enabled AND kind = ANY(%s) "
            "ORDER BY id",
            (list(yt_kinds),),
        ).fetchall()
        if not rows:
            print("no enabled yt_* sources")
            return 0
    rc = 0
    for sid, ref in rows:
        run_id = db.run_start(conn, "resolve", sid)
        try:
            _resolve_and_store(conn, ref, config, run_id)
        except Exception as exc:
            log.error("sync of source %s failed: %s", sid, exc)
            print(f"error: source {sid}: {exc}", file=sys.stderr)
            rc = 1
    return rc


def _sources_list(conn) -> None:
    print("id\tkind\tenabled\titems\tlast_seen_at\tref\ttitle")
    for s in db.list_sources(conn):
        ts = s["last_seen_at"].isoformat() if s["last_seen_at"] else ""
        print(
            f"{s['id']}\t{s['kind']}\t{int(s['enabled'])}\t{s['items']}"
            f"\t{ts}\t{s['ref']}\t{s['title'] or ''}"
        )


def _sources_set(
    conn, source_id: int, frames: str | None, drain: str | None
) -> None:
    if frames is None and drain is None:
        raise RuntimeError("nothing to set — pass --frames and/or --drain")
    src = db.get_source(conn, source_id)
    if src is None:
        raise RuntimeError(f"source {source_id} not found")
    if frames is not None:
        enabled = frames == "on"
        db.set_source_frames(conn, source_id, enabled)
        print(f"source {source_id}\tframes={'on' if enabled else 'off'}")
    if drain is not None:
        enabled = drain == "on"
        if enabled and not _is_watch_later_source(src):
            raise RuntimeError(
                f"source {source_id}: drain is supported only for a "
                "Watch-Later playlist (kind=yt_playlist, ref=…list=WL)"
            )
        db.set_source_drain(conn, source_id, enabled)
        print(f"source {source_id}\tdrain={'on' if enabled else 'off'}")


def _is_watch_later_source(src: dict) -> bool:
    return src["kind"] == "yt_playlist" and str(src["ref"]).endswith("list=WL")


# --- drain command (FR-028) ------------------------------------------------------


def _cmd_drain(args: argparse.Namespace, config: Config) -> int:
    from .ingest import drain

    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "drain")
        try:
            stats = drain.run_drain(
                conn,
                config,
                item_id=args.item_id,
                source_id=args.source_id,
                limit=args.limit,
                dry=args.dry,
            )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        failed = stats.get("failed", 0)
        status = (
            "error"
            if failed > 0 and stats["removed"] + stats["already_absent"] == 0
            else "ok"
        )
        db.run_finish(conn, run_id, status, stats)
        log.info("drain done: %s", stats)
        return 0 if status == "ok" else 1
    finally:
        conn.close()


# --- extract commands (FR-003) -------------------------------------------------


def _cmd_extract(args: argparse.Namespace, config: Config) -> int:
    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "extract")
        try:
            if args.extract_cmd == "transcripts":
                from .extract import transcripts  # lazy: yt-dlp only for extract

                stats = transcripts.run_extract(
                    conn,
                    config,
                    item_id=args.item_id,
                    source_id=args.source_id,
                    limit=args.limit,
                    force=args.force,
                )
            elif args.extract_cmd == "frames":  # FR-004
                from .extract import frames as frames_mod

                stats = frames_mod.run_frames(
                    conn,
                    config,
                    item_id=args.item_id,
                    source_id=args.source_id,
                    limit=args.limit,
                    force=args.force,
                )
            elif args.extract_cmd == "chapters":  # FR-007
                from .extract import chapters

                stats = chapters.run_chapters(
                    conn,
                    config,
                    item_id=args.item_id,
                    source_id=args.source_id,
                    limit=args.limit,
                    force=args.force,
                )
            elif args.extract_cmd == "ocr":  # FR-013
                from .extract import ocr

                stats = ocr.run_ocr(
                    conn,
                    config,
                    item_id=args.item_id,
                    source_id=args.source_id,
                    limit=args.limit,
                    force=args.force,
                )
            else:  # frameocr (FR-014)
                from .extract import frameocr

                stats = frameocr.run_frameocr(
                    conn,
                    config,
                    item_id=args.item_id,
                    source_id=args.source_id,
                    limit=args.limit,
                    force=args.force,
                )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        # FT-7/FT-8: exit 1 only when everything processed failed (full fail)
        status = "error" if stats["items_failed"] > 0 and stats["items_done"] == 0 else "ok"
        db.run_finish(conn, run_id, status, stats)
        log.info("extract %s done: %s", args.extract_cmd, stats)
        return 0 if status == "ok" else 1
    finally:
        conn.close()


# --- summarize command (FR-005) ------------------------------------------------


def _cmd_summarize(args: argparse.Namespace, config: Config) -> int:
    from .summarize import summarize as sm  # lazy

    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "summarize")
        try:
            stats = sm.run_summarize(
                conn,
                config,
                item_id=args.item_id,
                source_id=args.source_id,
                limit=args.limit,
                force=args.force,
                kind=args.kind,
            )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        status = "error" if stats["items_failed"] > 0 and stats["items_done"] == 0 else "ok"
        db.run_finish(conn, run_id, status, stats)
        log.info("summarize done: %s", stats)
        return 0 if status == "ok" else 1
    finally:
        conn.close()


def _cmd_process(args: argparse.Namespace, config: Config) -> int:
    from . import ops
    from .pipeline import RunLock

    conn = db.get_conn(config.pg_conn)
    try:
        # same serialization as the pipeline: no overlap with `run` (FR-035 NFT)
        with RunLock(config.media_dir):
            stats = ops.run_process(conn, config, args.item_ids)
    finally:
        conn.close()
    print(
        f"process done={stats['items_done']} failed={stats['items_failed']}"
        f" skipped={stats['items_skipped']}"
    )
    return 0 if stats["items_failed"] == 0 else 1


# --- digest command (FR-016) ----------------------------------------------------


def _cmd_digest(args: argparse.Namespace, config: Config) -> int:
    from .ingest import digest

    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "digest")
        try:
            stats = digest.run_digest(
                conn, config, args.source_id, args.date, args.force
            )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        db.run_finish(conn, run_id, "ok", stats)
        log.info("digest done: %s", stats)
        return 0
    finally:
        conn.close()


# --- album command (FR-017) -----------------------------------------------------


def _cmd_album(args: argparse.Namespace, config: Config) -> int:
    from .ingest import albums

    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "album")
        try:
            stats = albums.run_album(
                conn, config, args.source_id, args.force
            )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        db.run_finish(conn, run_id, "ok", stats)
        log.info("album done: %s", stats)
        return 0
    finally:
        conn.close()


# --- media command (FR-018) -----------------------------------------------------


def _cmd_media(args: argparse.Namespace, config: Config) -> int:
    from .ingest import postmedia

    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "media")
        try:
            stats = postmedia.run_media(
                conn, config, args.media_cmd, args.source_id,
                getattr(args, "limit", None),
            )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        db.run_finish(conn, run_id, "ok", stats)
        log.info("media %s done: %s", args.media_cmd, stats)
        return 0
    finally:
        conn.close()


# --- search command (FR-019) ----------------------------------------------------


def _cmd_search(args: argparse.Namespace, config: Config) -> int:
    from . import search

    conn = db.get_conn(config.pg_conn)
    try:
        stats = search.run_search(
            conn, config, args.query, args.kind, args.source_id,
            args.item_kind, args.limit,
        )
        log.info("search done: %s", stats)
        return 0
    finally:
        conn.close()


# --- install command (FR-022) ---------------------------------------------------


def _cmd_install(args: argparse.Namespace, config: Config) -> int:
    from . import install

    if args.uninstall:
        return install.uninstall(args.name)
    return install.install(
        args.schedule, args.time_str, args.name, args.dry
    )


# --- dedup command (FR-025) -----------------------------------------------------


def _cmd_dedup(args: argparse.Namespace, config: Config) -> int:
    from .ingest import dedup

    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "dedup")
        try:
            stats = dedup.run_dedup(
                conn, config, args.source_id, args.dry
            )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        db.run_finish(conn, run_id, "ok", stats)
        log.info("dedup done: %s", stats)
        return 0
    finally:
        conn.close()


# --- lang command (FR-026) ------------------------------------------------------


def _cmd_lang(args: argparse.Namespace, config: Config) -> int:
    from .ingest import langdetect

    conn = db.get_conn(config.pg_conn)
    try:
        run_id = db.run_start(conn, "lang")
        try:
            stats = langdetect.run_lang(
                conn, config, args.source_id, args.limit, args.force
            )
        except Exception as exc:
            db.run_finish(conn, run_id, "error", error=str(exc))
            raise
        db.run_finish(conn, run_id, "ok", stats)
        log.info("lang done: %s", stats)
        return 0
    finally:
        conn.close()


# --- roots / scan commands (FR-006) ------------------------------------------


def _cmd_roots(args: argparse.Namespace, config: Config) -> int:
    from .ingest import books  # lazy

    conn = db.get_conn(config.pg_conn)
    try:
        if args.roots_cmd == "add":
            ref = books.canonical_root(args.path)
            if not os.path.isdir(ref):
                raise RuntimeError(f"not a directory: {ref}")
            sid = db.upsert_source(
                conn, "book_dir", ref, os.path.basename(ref) or ref, {}
            )
            print(f"book_dir\tid={sid}\t{ref}")
        elif args.roots_cmd == "remove":
            if not db.set_source_enabled(conn, args.root_id, False):
                raise RuntimeError(f"source {args.root_id} not found")
            print(f"source {args.root_id}\tenabled=off")
        else:  # list
            rows = conn.execute(
                "SELECT s.id, s.ref, s.title, s.enabled, s.last_seen_at, "
                "COUNT(i.id) FROM sources s LEFT JOIN items i ON i.source_id = s.id "
                "WHERE s.kind = 'book_dir' GROUP BY s.id ORDER BY s.id"
            ).fetchall()
            print("id\tenabled\titems\tlast_seen_at\tref")
            for sid, ref, title, enabled, seen, cnt in rows:
                ts = seen.isoformat() if seen else ""
                print(f"{sid}\t{int(enabled)}\t{cnt}\t{ts}\t{ref}")
        return 0
    finally:
        conn.close()


def _cmd_scan(args: argparse.Namespace, config: Config) -> int:
    from .ingest import books

    conn = db.get_conn(config.pg_conn)
    try:
        totals = books.run_scan(conn, config, args.root_id)
        log.info("scan done: %s", totals)
        return 0
    finally:
        conn.close()


# --- import commands (FR-008) --------------------------------------------------


def _cmd_import(args: argparse.Namespace, config: Config) -> int:
    from .ingest import subscope

    if not config.subscope_conn:
        raise RuntimeError("SUBSCOPE_CONN is not set — fill it in .env")
    cconn = db.get_conn(config.pg_conn)
    sconn = None
    try:
        sconn = db.get_conn(config.subscope_conn)
        totals = subscope.run_import(cconn, sconn, args.source_id)
        log.info("import done: %s", totals)
        return 0
    finally:
        cconn.close()
        if sconn is not None:
            sconn.close()


# --- export command (FR-010) --------------------------------------------------


def _cmd_export(args: argparse.Namespace, config: Config) -> int:
    from . import export as export_mod

    conn = db.get_conn(config.pg_conn)
    try:
        payload = export_mod.run_export(
            conn,
            item_id=args.item_id,
            source_id=args.source_id,
            kind=args.kind,
            status=args.status,
            limit=args.limit,
            no_chunks=args.no_chunks,
            no_summaries=args.no_summaries,
            no_media=args.no_media,
            since=args.since,
            watermark=args.watermark,
            fmt=args.format,
        )
    finally:
        conn.close()
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(payload)
        print(f"wrote {args.output}")
    else:
        print(payload)
    return 0


# --- ops commands (FR-009) ------------------------------------------------------


def _cmd_retry(args: argparse.Namespace, config: Config) -> int:
    from . import ops

    conn = db.get_conn(config.pg_conn)
    try:
        count, ids = ops.run_retry(
            conn, kind=args.kind, source_id=args.source_id,
            item_id=args.item_id, stage=args.stage, dry=args.dry,
        )
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    finally:
        conn.close()
    mode = "would reset" if args.dry else "reset"
    print(f"{mode} {count} item(s)" + (f": {ids[:10]}{'…' if len(ids) > 10 else ''}" if ids else ""))
    return 0


def _cmd_runs(args: argparse.Namespace, config: Config) -> int:
    conn = db.get_conn(config.pg_conn)
    try:
        if args.runs_cmd == "cleanup":
            n = db.close_stale_runs(conn, hours=args.hours)
            print(f"closed {n} stale run(s)")
            return 0
        rows = db.list_runs(conn, kind=args.kind, status=args.status, limit=args.limit)
        print("id\tkind\tstatus\tstarted\tfinished\tstats\terror")
        for r in rows:
            stats = json.dumps(r["stats"], ensure_ascii=False)[:50]
            st = r["started_at"].strftime("%m-%d %H:%M") if r["started_at"] else "-"
            ft = r["finished_at"].strftime("%m-%d %H:%M") if r["finished_at"] else "-"
            print(f"{r['id']}\t{r['kind']}\t{r['status']}\t{st}\t{ft}\t{stats}\t{r['error'] or ''}")
        return 0
    finally:
        conn.close()


# --- pipeline run (FR-011) ------------------------------------------------------


def _cmd_run(args: argparse.Namespace, config: Config) -> int:
    from . import pipeline

    conn = db.get_conn(config.pg_conn)
    try:
        pipeline.run_pipeline(
            conn, config,
            only=args.only, skip=args.skip, limit=args.limit,
            force=args.force, dry=args.dry,
        )
    except pipeline.PipelineFailed as exc:
        log.error("pipeline: %s", exc)
        return 1
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    finally:
        conn.close()
    return 0


# --- web UI (FR-012) ------------------------------------------------------------


def _cmd_web(args: argparse.Namespace, config: Config) -> int:
    import uvicorn

    from .web.app import create_app

    uvicorn.run(create_app(config), host=args.host, port=args.port, log_level="info")
    return 0
