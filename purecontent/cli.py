from __future__ import annotations

import argparse
import logging
import sys

from . import __version__
from .config import load_config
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
    except RuntimeError as exc:
        log.error("%s", exc)
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
