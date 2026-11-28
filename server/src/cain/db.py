"""Database access: a process-wide psycopg pool, a tiny SQL-file migration runner, helpers.

Use `with db.conn() as c:` (autocommits on success, rolls back on exception). Rows come back as dicts.
"""
from __future__ import annotations

import atexit
import contextlib
import pathlib
from collections.abc import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from cain.config import settings

MIGRATIONS_DIR = pathlib.Path(__file__).resolve().parents[2] / "migrations"

_pool: ConnectionPool | None = None

__all__ = ["Jsonb", "conn", "migrate", "reset_pool"]


def _get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            settings().database_url,
            min_size=1,
            max_size=settings().db_pool_size,
            kwargs={"row_factory": dict_row, "autocommit": False},
            open=True,
        )
    return _pool


def _close_at_exit() -> None:
    try:
        reset_pool()
    except Exception:  # noqa: BLE001, S110 — best effort at interpreter shutdown
        pass


atexit.register(_close_at_exit)


def reset_pool() -> None:
    """Close the pool (tests switch databases between sessions)."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextlib.contextmanager
def conn() -> Iterator[psycopg.Connection]:
    with _get_pool().connection() as c:
        yield c  # pool commits on clean exit, rolls back on exception


def migrate(database_url: str | None = None) -> list[str]:
    """Apply pending migrations/NNNN_*.sql in order. Returns the names applied."""
    url = database_url or settings().database_url
    applied: list[str] = []
    with psycopg.connect(url, autocommit=False) as c:
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
        c.execute("SELECT pg_advisory_xact_lock(7262001)")
        done = {r[0] for r in c.execute("SELECT name FROM schema_migrations").fetchall()}
        for f in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
            if f.name in done:
                continue
            c.execute(f.read_text())
            c.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
            applied.append(f.name)
        c.commit()
    return applied
