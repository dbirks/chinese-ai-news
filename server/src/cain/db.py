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
import threading
from collections.abc import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolClosed

from cain import log
from cain.config import settings

MIGRATIONS_DIR = pathlib.Path(__file__).resolve().parents[2] / "migrations"

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()
logger = log.get("db")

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


def _close_pool(pool: ConnectionPool) -> None:
    """Best-effort close for a pool which has already been replaced."""
    try:
        pool.close()
    except Exception:  # noqa: BLE001, S110 — the replacement pool must still be usable
        pass


def _on_reconnect_failed(pool: ConnectionPool) -> None:
    """Forget a pool which exhausted its reconnect budget.

    psycopg calls this from one of its own maintenance threads.  Closing the pool synchronously
    there would make ``close()`` wait for that same thread, so close it from a short-lived daemon
    thread instead.  The identity check prevents an old pool's callback from discarding a newer
    pool installed by a concurrent request.
    """
    global _pool
    with _pool_lock:
        if _pool is not pool:
            return
        _pool = None
    logger.warning("database pool exhausted reconnect attempts; replacing it on next use")
    threading.Thread(
        target=_close_pool, args=(pool,), name="cain-db-pool-close", daemon=True,
    ).start()


def _get_pool() -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is None or _pool.closed:
            s = settings()
            # Assign the pool before opening it: a very short reconnect timeout can invoke the
            # callback immediately, and the callback must be able to identify this pool.
            pool = ConnectionPool(
                s.database_url,
                min_size=1,
                max_size=s.db_pool_size,
                kwargs=_conn_kwargs(),
                # Fail fast when the pool is drained (psycopg waits 30 s by default) and refuse to
                # queue more waiters than there are connections.
                timeout=s.db_pool_timeout_s,
                max_waiting=s.db_pool_max_waiting,
                max_idle=s.db_pool_max_idle_s,
                reconnect_failed=_on_reconnect_failed,
                open=False,
            )
            _pool = pool
            try:
                pool.open()
            except BaseException:
                if _pool is pool:
                    _pool = None
                _close_pool(pool)
                raise
        return _pool


def _close_at_exit() -> None:
    try:
        reset_pool()
    except Exception:  # noqa: BLE001, S110 — best effort at interpreter shutdown
        pass


atexit.register(_close_at_exit)


def reset_pool() -> None:
    """Close and forget the current pool; the next connection opens a fresh one.

    Tests switch databases between sessions.  The identity swap is locked because reconnect
    callbacks run on psycopg's maintenance threads.
    """
    global _pool
    with _pool_lock:
        pool, _pool = _pool, None
    if pool is not None:
        pool.close()


@contextlib.contextmanager
def conn() -> Iterator[psycopg.Connection]:
    """A pooled connection: commits on success, rolls back on exception.

    Raises :class:`psycopg_pool.PoolTimeout` when the pool is drained (after
    ``CAIN_DB_POOL_TIMEOUT_S``) and :class:`psycopg.errors.QueryCanceled` when a statement runs
    past ``CAIN_DB_STATEMENT_TIMEOUT_MS``; the API turns both into a 503.
    """
    # Only retry acquisition, never an exception raised by the caller's SQL: a write must not be
    # repeated after its connection context has already been entered.
    with contextlib.ExitStack() as stack:
        pool = _get_pool()
        try:
            c = stack.enter_context(pool.connection())
        except PoolClosed:
            # The reconnect callback may have replaced and closed the pool after _get_pool returned.
            c = stack.enter_context(_get_pool().connection())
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
