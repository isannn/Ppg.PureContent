from __future__ import annotations

import argparse
import logging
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
    sub.add_parser(
        "status",
        help="check the database connection and print table row counts",
    )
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
            for name, count in db_status(config.pg_conn):
                print(f"{name}\t{count}")
        elif args.command == "sources":
            return _cmd_sources(args, config)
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
        else:  # sync
            return _sources_sync(conn, args.source_id, config)
    finally:
        conn.close()
    return 0


def _resolve_and_store(conn, url: str, config: Config, run_id: int) -> int:
    """Resolve url, upsert the source, insert new items, finish the run."""
    from .ingest import youtube  # lazy: yt-dlp needed only for ingest

    try:
        src = youtube.resolve_source(url, config.pc_proxy)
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
