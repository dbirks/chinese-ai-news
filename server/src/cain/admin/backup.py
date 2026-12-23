"""Portable database backup and restore: one gzip'd ``COPY`` stream (NFR-09, AC-28).

Why not ``pg_dump``: its text output is tied to the *server* major version, so a backup taken with
one ``pg_dump`` can fail to restore into a newer Postgres (and vice versa). This module uses only
the client ``COPY`` protocol and plain SQL, so a dump written by any supported server restores into
any other, with no extra binary in the worker image.

File format (gzip'd, one UTF-8 line per record)::

    {"format": "cain-backup", "version": 1, "created_at": …, "schema_migrations": […], "tables": […]}
    #TABLE <name> <column,column,…>
    <COPY text-format row>
    …
    #END

Table order is derived from the ``pg_catalog`` foreign-key graph (parents first), so a restore
needs no superuser: ``SET session_replication_role = replica`` is deliberately *not* used, because
the database role is not a superuser in production. Rows that point at other rows of the *same*
table (``articles.duplicate_of``, the ``supersedes`` chains, ``event_clusters.merged_into``,
``glossary_entries.redirect_to``) need no special ordering either: a table is loaded by one
``COPY`` statement and immediate foreign keys are checked at the end of the statement, so a child
row listed before its parent is fine as long as the whole table arrives together — which it does.

**A dump is private data.** It holds everything the database knows about sources: fetched page text
in ``source_segments``, model output, run diagnostics, editorial notes. It carries no credentials —
the only secret-bearing table, ``admin_sessions`` (live session token hashes), is skipped, so a
restore can never resurrect a logged-in session — but treat the file like the database: private
storage, never committed, never attached to a ticket.
"""
from __future__ import annotations

import gzip
import json
import os
import pathlib
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg import IsolationLevel
from psycopg.rows import dict_row
from psycopg.sql import SQL, Identifier

from cain import db, log
from cain.config import settings
from cain.db import MIGRATIONS_DIR

logger = log.get("admin.backup")

FORMAT = "cain-backup"
FORMAT_VERSION = 1
TABLE_PREFIX = "#TABLE "
TABLE_END = "#END"

#: Never dumped. ``schema_migrations`` is described in the header instead; ``admin_sessions`` holds
#: live session token hashes, which must not survive a restore.
SKIP_TABLES = frozenset({"schema_migrations", "admin_sessions"})

__all__ = ["FORMAT", "SKIP_TABLES", "BackupError", "dump", "restore"]


class BackupError(RuntimeError):
    """Refused or failed backup/restore: wrong format, newer schema, non-empty target, FK cycle."""


def _resolve(database_url: str | None) -> str:
    return database_url or settings().database_url


def _connect(url: str, *, read_only: bool = False) -> psycopg.Connection:
    """A dedicated connection; with ``read_only`` every transaction is REPEATABLE READ READ ONLY.

    Executes nothing, so the caller's first ``with conn.transaction():`` really is the ``BEGIN``.
    """
    conn = psycopg.connect(url, autocommit=False, row_factory=dict_row)
    try:
        if read_only:  # must be set before any statement opens a transaction
            conn.isolation_level = IsolationLevel.REPEATABLE_READ
            conn.read_only = True
    except Exception:
        conn.close()
        raise
    return conn


def _pin_text_format(c: psycopg.Connection) -> None:
    """Pin the GUCs that decide how text ``COPY`` renders values.

    Dates and timestamps come out according to ``DateStyle``/``TimeZone``; pinning them on dump *and*
    restore means a file produced on one server reads back identically on another. Transaction-local,
    because these connections are otherwise used at their defaults.
    """
    c.execute("SET LOCAL datestyle = 'ISO, MDY'")
    c.execute("SET LOCAL timezone = 'UTC'")


def _copy_query(conn: psycopg.Connection, op: str, table: str, columns: list[str]) -> str:
    """``COPY <t> (<cols>) TO STDOUT`` / ``FROM STDIN`` with catalog names quoted."""
    return SQL(f"COPY {{}} ({{}}) {op}").format(
        Identifier(table), SQL(", ").join(Identifier(c) for c in columns)
    ).as_string(conn)


def _public_tables(c: psycopg.Connection) -> list[str]:
    rows = c.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    ).fetchall()
    return [r["tablename"] for r in rows if r["tablename"] not in SKIP_TABLES]


def _columns(c: psycopg.Connection, table: str) -> list[str]:
    # Generated columns (publication_snapshots.card) are derived on load and cannot be COPYed.
    rows = c.execute(
        """
        SELECT attname FROM pg_attribute
        WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped AND attgenerated = ''
        ORDER BY attnum
        """,
        (table,),
    ).fetchall()
    return [r["attname"] for r in rows]


def _fk_pairs(c: psycopg.Connection) -> list[tuple[str, str]]:
    """(child, parent) table pairs of every public foreign key, self-references included."""
    rows = c.execute(
        """
        SELECT ch.relname AS child, ph.relname AS parent
        FROM pg_constraint con
        JOIN pg_class ch ON ch.oid = con.conrelid
        JOIN pg_class ph ON ph.oid = con.confrelid
        JOIN pg_namespace ns ON ns.oid = con.connamespace
        WHERE con.contype = 'f' AND ns.nspname = 'public'
        ORDER BY ch.relname, ph.relname
        """
    ).fetchall()
    return [(r["child"], r["parent"]) for r in rows]


def _toposort(tables: list[str], parents: dict[str, set[str]]) -> list[str]:
    """Parents before children, alphabetically among equals; BackupError on a cycle."""
    known = set(tables)
    pending = {t: {p for p in parents.get(t, set()) if p in known and p != t} for t in tables}
    remaining = set(tables)
    out: list[str] = []
    while remaining:
        ready = sorted(t for t in remaining if not pending[t])
        if not ready:
            raise BackupError("foreign-key cycle between tables: " + ", ".join(sorted(remaining)))
        for table in ready:
            out.append(table)
            remaining.discard(table)
        for deps in pending.values():
            deps.difference_update(ready)
    return out


def _table_order(c: psycopg.Connection, tables: list[str]) -> list[str]:
    """FK-safe load order: every table after the tables it references."""
    parents: dict[str, set[str]] = {}
    for child, parent in _fk_pairs(c):
        parents.setdefault(child, set()).add(parent)
    return _toposort(tables, parents)


def _applied_migrations(c: psycopg.Connection) -> list[str]:
    return [r["name"] for r in c.execute("SELECT name FROM schema_migrations ORDER BY name").fetchall()]


def _copy_out(c: psycopg.Connection, table: str, columns: list[str], fh: Any) -> int:
    """Stream every row of one table as text-format ``COPY`` data into ``fh``; return the row count.

    Streams chunk by chunk so memory stays flat however big the table is (D-039: buffering the whole
    database OOM-killed the 512 MiB backup job once publication_snapshots passed ~460 MB).
    """
    rows = 0
    prev_last = b"\n"  # a table's data starts at the beginning of a line
    with c.cursor() as cur, cur.copy(_copy_query(c, "TO STDOUT", table, columns)) as cp:
        while True:
            chunk = cp.read()
            if not chunk:
                break
            data = bytes(chunk)
            # '#' opens a marker line and COPY does not escape it. Every dumped first column is a
            # generated id/slug/date, so this is unreachable in practice — refuse loudly rather than
            # write a file that would restore as something else. Checked across chunk boundaries.
            if (prev_last == b"\n" and data.startswith(b"#")) or b"\n#" in data:
                raise BackupError(f"table {table}: a row starts with '#', which this dump format cannot frame")
            prev_last = data[-1:]
            rows += data.count(b"\n")
            fh.write(data)
    return rows


def dump(path: str, *, database_url: str | None = None) -> dict[str, Any]:
    """Write one gzip'd backup of the whole database to ``path``; return row counts and size.

    The read happens in a single REPEATABLE READ READ ONLY transaction, so the file is a consistent
    snapshot of one moment instead of a race against the worker. Rows stream straight into a
    temporary gzip file (constant memory) that is atomically renamed at the end, so an interrupted
    dump never leaves a half-written file that looks restorable.
    """
    target = pathlib.Path(path)
    parent = target.parent
    try:
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"cannot write backup file {target}: {exc}") from exc
    staging = target.with_name(target.name + ".tmp")
    counts: dict[str, int] = {}
    conn = _connect(_resolve(database_url), read_only=True)
    try:
        with gzip.open(staging, "wb", compresslevel=6) as fh:
            with conn.transaction():
                _pin_text_format(conn)
                order = _table_order(conn, _public_tables(conn))
                header = {
                    "format": FORMAT,
                    "version": FORMAT_VERSION,
                    "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "database": conn.info.dbname,
                    "server_version": conn.info.server_version,
                    "schema_migrations": _applied_migrations(conn),
                    "tables": order,
                }
                fh.write((json.dumps(header, ensure_ascii=False) + "\n").encode("utf-8"))
                for table in order:
                    columns = _columns(conn, table)
                    fh.write(f"{TABLE_PREFIX}{table} {','.join(columns)}\n".encode())
                    counts[table] = _copy_out(conn, table, columns, fh)
                    fh.write(TABLE_END.encode("utf-8") + b"\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(staging, target)
    except psycopg.Error as exc:
        staging.unlink(missing_ok=True)
        raise BackupError(f"backup read failed ({type(exc).__name__}): {exc}") from exc
    except OSError as exc:
        staging.unlink(missing_ok=True)
        raise BackupError(f"cannot write backup file {target}: {exc}") from exc
    except BaseException:
        staging.unlink(missing_ok=True)
        raise
    finally:
        conn.close()

    size = target.stat().st_size
    logger.info("backup written", extra={"path": str(target), "tables": len(counts), "bytes": size})
    return {"format": FORMAT, "version": FORMAT_VERSION, "path": str(target),
            "bytes": size, "tables": counts}


# ─────────────── restore ───────────────

def _parse(payload: bytes) -> tuple[dict[str, Any], dict[str, tuple[list[str], list[bytes]]]]:
    """Header plus ``{table: (columns, row lines)}``; the header keeps the original table order."""
    head, _, _ = payload.partition(b"\n")
    try:
        header = json.loads(head)
    except (json.JSONDecodeError, ValueError) as exc:
        raise BackupError(f"not a {FORMAT} file: unreadable header line") from exc
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise BackupError(f"not a {FORMAT} file (header is {head[:60]!r})")
    if int(header.get("version") or 0) != FORMAT_VERSION:
        raise BackupError(f"unsupported {FORMAT} version {header.get('version')!r}"
                          f" (this build reads version {FORMAT_VERSION})")

    tables: dict[str, tuple[list[str], list[bytes]]] = {}
    name: str | None = None
    columns: list[str] = []
    rows: list[bytes] = []
    prefix = TABLE_PREFIX.encode()
    end = TABLE_END.encode()
    for line in payload.split(b"\n")[1:]:  # [0] is the header, parsed above
        if not line:
            continue
        if line.startswith(prefix):
            if name is not None:
                raise BackupError(f"table {name}: missing {TABLE_END} marker")
            table, _, col_csv = line.decode("utf-8")[len(TABLE_PREFIX):].partition(" ")
            if not table or not col_csv:
                raise BackupError(f"malformed table marker: {line[:80]!r}")
            name, columns, rows = table, col_csv.split(","), []
        elif line == end:
            if name is None:
                raise BackupError(f"stray {TABLE_END} marker outside a table block")
            tables[name] = (columns, rows)
            name = None
        elif line.startswith(b"#"):
            raise BackupError(f"unknown marker line: {line[:80]!r}")
        elif name is None:
            raise BackupError(f"data outside a table block: {line[:80]!r}")
        else:
            rows.append(line)
    if name is not None:
        raise BackupError(f"table {name}: truncated dump (missing {TABLE_END})")
    return header, tables


def _refuse_newer(header: dict[str, Any]) -> None:
    """Loading a newer dump with older code would silently drop whatever its migration added."""
    here = {f.name for f in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))}
    unknown = [m for m in header.get("schema_migrations") or [] if m not in here]
    if unknown:
        raise BackupError("dump was written by a newer version of this code: migrations "
                          + ", ".join(unknown) + " are unknown here")


def _check_rows(table: str, columns: list[str], rows: list[bytes]) -> None:
    """Guard against a truncated or hand-edited file before handing rows to ``COPY``."""
    for n, row in enumerate(rows, start=1):
        if len(parts := row.split(b"\t")) != len(columns):
            raise BackupError(f"table {table}: row {n} has {len(parts)} fields,"
                              f" expected {len(columns)} (corrupt dump)")


def _reset_sequences(c: psycopg.Connection, tables: list[str]) -> list[str]:
    """Point every serial/identity sequence past the restored rows, or the next insert collides."""
    rows = c.execute(
        """
        SELECT cl.relname AS table_name, a.attname AS column_name
        FROM pg_attribute a
        JOIN pg_class cl ON cl.oid = a.attrelid
        JOIN pg_namespace ns ON ns.oid = cl.relnamespace
        WHERE ns.nspname = 'public' AND a.attnum > 0 AND NOT a.attisdropped
          AND pg_get_serial_sequence(cl.oid::regclass::text, a.attname) IS NOT NULL
          AND cl.relname = ANY(%s)
        ORDER BY cl.relname, a.attnum
        """,
        (tables,),
    ).fetchall()
    reset: list[str] = []
    for r in rows:
        table, column = r["table_name"], r["column_name"]
        t, col = Identifier(table), Identifier(column)
        c.execute(
            SQL("SELECT setval(pg_get_serial_sequence(%s, %s),"
                " COALESCE((SELECT max({}) FROM {}), 1),"
                " (SELECT max({}) IS NOT NULL FROM {}))").format(col, t, col, t),
            (table, column),
        )
        reset.append(f"{table}.{column}")
    return reset


def restore(path: str, *, database_url: str | None = None, force: bool = False) -> dict[str, Any]:
    """Load a dump written by :func:`dump` into an empty database; return the row counts.

    The target is migrated first, then the tables are loaded in FK order inside one transaction
    (all-or-nothing: a failed restore leaves the target exactly as it found it), and finally every
    ``bigserial`` sequence is advanced past the restored rows. ``force`` also accepts a target that
    already holds data, truncating the tables the dump reloads — there is no merge mode, because a
    half-merged publication database is worse than an outage.
    """
    target = pathlib.Path(path)
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise BackupError(f"cannot read backup file {target}: {exc}") from exc
    try:
        payload = gzip.decompress(raw)
    except (OSError, EOFError) as exc:
        raise BackupError(f"backup file {target} is not gzip data: {exc}") from exc

    header, tables = _parse(payload)
    _refuse_newer(header)
    if not tables:
        raise BackupError("dump contains no tables")

    url = _resolve(database_url)
    db.migrate(url)  # the target must have this build's schema before any COPY
    counts: dict[str, int] = {}
    conn = _connect(url)
    try:
        present = set(_public_tables(conn))
        unknown = sorted(t for t in tables if t not in present)
        if unknown:
            raise BackupError("target database has no table(s): " + ", ".join(unknown))
        order = [t for t in _table_order(conn, sorted(present)) if t in tables]

        dumped = {t: _columns(conn, t) for t in order}
        for table in order:
            if dumped[table] != tables[table][0]:
                raise BackupError(f"table {table}: dump columns {tables[table][0]}"
                                  f" differ from the target's {dumped[table]}")
        # Never merge into data we did not dump.
        nonempty = [t for t in order if conn.execute(
            SQL("SELECT EXISTS (SELECT 1 FROM {}) AS n").format(Identifier(t))).fetchone()["n"]]
        if nonempty and not force:
            raise BackupError("target database already has data in " + ", ".join(nonempty)
                              + " (refusing to merge; pass --force to truncate and reload)")
        conn.commit()  # end the read transaction so the load below is the real BEGIN … COMMIT

        with conn.transaction():
            _pin_text_format(conn)
            if nonempty:
                conn.execute(SQL("TRUNCATE {} RESTART IDENTITY CASCADE")
                             .format(SQL(", ").join(Identifier(t) for t in nonempty)))
            for table in order:
                columns, rows = tables[table]
                _check_rows(table, columns, rows)
                with conn.cursor() as cur, cur.copy(_copy_query(conn, "FROM STDIN", table, columns)) as cp:
                    if rows:
                        cp.write(b"\n".join(rows) + b"\n")
                counts[table] = len(rows)
            sequences = _reset_sequences(conn, order)
    except BackupError:
        conn.rollback()
        raise
    except psycopg.Error as exc:
        conn.rollback()
        raise BackupError(f"restore into {conn.info.dbname} failed ({type(exc).__name__}): {exc}") from exc
    finally:
        conn.close()

    logger.info("backup restored", extra={"path": str(target), "tables": len(counts)})
    return {"format": FORMAT, "version": FORMAT_VERSION, "path": str(target), "bytes": len(raw),
            "tables": counts, "sequences_reset": sequences}
