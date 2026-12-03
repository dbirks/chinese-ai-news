"""Database access: a process-wide psycopg pool, a tiny SQL-file migration runner, helpers.

Use `with db.conn() as c:` (autocommits on success, rolls back on exception). Rows come back as dicts.

In the API process (``cain api`` applies ``config.API_DB_DEFAULTS``) every pooled connection carries a
server-side ``statement_timeout`` (10 s), a short
``connect_timeout`` and a bounded pool wait, so a saturated or unreachable Postgres produces a fast
``PoolTimeout``/``OperationalError`` — which :mod:`cain.api.app` turns into a 503 — instead of a
request that hangs until the client gives up. (SEC)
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

__all__ = ["Jsonb", "conn", "migrate", "reset_pool", "statement_timeout_ms"]


def statement_timeout_ms() -> int:
    """The per-statement timeout the pool asks Postgres for (0 = no timeout)."""
    return settings().db_statement_timeout_ms


def _conn_kwargs() -> dict:
    """libpq options for pooled connections.

    ``options`` is used instead of a ``configure`` callback: a callback runs inside the pool's own
    transaction and psycopg discards the connection afterwards ("left in status INTRANS by
    configure function"), whereas a startup parameter applies to every session the pool opens,
    including reconnects after a database restart.
    """
    s = settings()
    kwargs: dict = {"row_factory": dict_row, "autocommit": False,
                    "connect_timeout": s.db_connect_timeout_s,
                    # Don't sit on a half-dead TCP connection forever.
                    "keepalives": 1, "keepalives_idle": 30, "keepalives_interval": 10,
                    "keepalives_count": 3}
    if s.db_statement_timeout_ms > 0:
        kwargs["options"] = f"-c statement_timeout={s.db_statement_timeout_ms}"
    return kwargs


def _get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        s = settings()
        _pool = ConnectionPool(
            s.database_url,
            min_size=1,
            max_size=s.db_pool_size,
            kwargs=_conn_kwargs(),
            # Fail fast when the pool is drained (psycopg waits 30 s by default) and refuse to
            # queue more waiters than there are connections.
            timeout=s.db_pool_timeout_s,
            max_waiting=s.db_pool_max_waiting,
            max_idle=s.db_pool_max_idle_s,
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
    """A pooled connection: commits on success, rolls back on exception.

    Raises :class:`psycopg_pool.PoolTimeout` when the pool is drained (after
    ``CAIN_DB_POOL_TIMEOUT_S``) and :class:`psycopg.errors.QueryCanceled` when a statement runs
    past ``CAIN_DB_STATEMENT_TIMEOUT_MS``; the API turns both into a 503.
    """
    with _get_pool().connection() as c:
        yield c  # pool commits on clean exit, rolls back on exception


def migrate(database_url: str | None = None) -> list[str]:
    """Apply pending migrations/NNNN_*.sql in order. Returns the names applied.

    Runs on its own connection with ``statement_timeout`` off: a schema change is operator work,
    not a request, and must not be killed halfway through.
    """
    url = database_url or settings().database_url
    applied: list[str] = []
    with psycopg.connect(url, autocommit=False, options="-c statement_timeout=0",
                         connect_timeout=settings().db_connect_timeout_s) as c:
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
