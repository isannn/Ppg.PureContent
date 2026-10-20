from __future__ import annotations

from pathlib import Path

import psycopg

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"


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
