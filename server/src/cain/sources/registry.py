"""Source registry: config/sources.yaml is the seed, the `sources` table is the truth (SRC-01/02).

``sync_from_yaml`` upserts by id and never touches health columns, so an operator re-syncing the
file cannot wipe etags, error backoffs or due slots accumulated by the poller. Keys the schema
does not know (``verified_at``, ``verification`` …) are preserved as JSON in ``editor_notes`` on
first insert only — later file edits to them are deliberately *not* rewritten over an editor's notes.
"""
from __future__ import annotations

import json
import pathlib
from datetime import date, datetime
from typing import Any

import psycopg
import yaml
from psycopg.types.json import Jsonb

from cain import db, ids, log
from cain.config import settings

logger = log.get("sources.registry")

__all__ = ["get_source", "list_sources", "set_enabled", "sync_from_yaml"]

#: columns maintained by the poller — sync must never reset them (SRC-02)
HEALTH_COLUMNS = frozenset({
    "etag", "last_modified", "last_attempt_at", "last_success_at", "last_error",
    "consecutive_errors", "next_due_at", "backoff_until", "item_count", "updated_at", "created_at",
})
REQUIRED = ("id", "name", "homepage", "source_type", "adapter")
#: D-038: the only rights modes that exist. A source we may not republish in full is `link_only`:
#: nothing of its articles is published.
RIGHTS_MODES = ("link_only", "full")


def _columns(c: psycopg.Connection) -> dict[str, str]:
    rows = c.execute(
        """
        SELECT column_name, data_type FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'sources'
        """
    ).fetchall()
    return {r["column_name"]: r["data_type"] for r in rows}


def _coerce(key: str, value: Any, data_type: str) -> Any:
    """yaml value -> a plain Python value that compares equal to what the DB returns.

    (jsonb is wrapped in :class:`Jsonb` only when the statement is bound, so a re-sync can tell
    “same content” from “changed content”.)
    """
    if isinstance(value, (datetime, date)):  # yaml may parse unquoted dates
        value = value.isoformat()
    if data_type == "jsonb":
        return value if isinstance(value, (dict, list)) else {}
    if data_type == "text[]":
        if value is None:
            return []
        return [str(v) for v in (value if isinstance(value, (list, tuple, set)) else [value])]
    if data_type == "boolean" and value is not None:
        return bool(value)
    if data_type == "integer" and value is not None:
        return int(value)
    return value


def _bind(values: dict[str, Any], columns: dict[str, str]) -> list[Any]:
    return [Jsonb(v) if columns[k] == "jsonb" else v for k, v in values.items()]


def _unknown_notes(entry: dict[str, Any], known: set[str]) -> str | None:
    """Non-schema keys kept as readable JSON so the verification metadata is not silently lost."""
    leftovers = {k: v for k, v in entry.items() if k not in known}
    if not leftovers:
        return None
    try:
        return json.dumps(leftovers, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return json.dumps({k: str(v) for k, v in leftovers.items()}, ensure_ascii=False)


def _check_rights_mode(entry: dict[str, Any], file_path: pathlib.Path) -> None:
    """Reject a removed rights mode with a clear message, before touching the database."""
    mode = entry.get("rights_mode")
    if mode is None or mode in RIGHTS_MODES:
        return
    raise ValueError(
        f"{file_path}: source {entry.get('id') or '(no id)'}: rights_mode {str(mode)!r} no longer "
        f"exists — since D-038 the only modes are {', '.join(RIGHTS_MODES)} "
        "(summary_only/excerpt were mapped to link_only by migration 0007)"
    )


def sync_from_yaml(path: str | pathlib.Path | None = None) -> dict:
    """Upsert every yaml source by id. Returns {'inserted': n, 'updated': n, 'unchanged': n}."""
    # default comes from settings() so CAIN_SOURCES_FILE works in ops tooling
    file_path = pathlib.Path(path) if path else pathlib.Path(settings().sources_file)
    doc = yaml.safe_load(file_path.read_text(encoding="utf-8")) or {}
    entries = doc.get("sources") if isinstance(doc, dict) else doc
    if not isinstance(entries, list):
        raise TypeError(f"{file_path}: expected a mapping with a 'sources' list, got "
                        f"{type(entries).__name__}")
    if not all(isinstance(e, dict) for e in entries):
        raise TypeError(f"{file_path}: source entries must be mappings")
    for entry in entries:
        _check_rights_mode(entry, file_path)

    counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    with db.conn() as c:
        cols = _columns(c)
        known = set(cols)
        for entry in entries:
            if not isinstance(entry, dict):
                raise TypeError(f"{file_path}: source entries must be mappings, got "
                                f"{type(entry).__name__}")
            missing = [k for k in REQUIRED if not entry.get(k)]
            sid = str(entry.get("id") or "")
            if missing:
                raise ValueError(f"source {sid or '(no id)'}: missing required key(s) {missing}")

            values = {k: _coerce(k, v, cols[k]) for k, v in entry.items() if k in cols}
            existing = c.execute("SELECT * FROM sources WHERE id = %s", (sid,)).fetchone()

            if existing is None:
                notes = entry.get("editor_notes") or _unknown_notes(entry, known)
                columns = dict(values)
                if notes is not None and "editor_notes" not in columns:
                    columns["editor_notes"] = str(notes)
                keys = list(columns)
                c.execute(
                    f"INSERT INTO sources ({', '.join(keys)}) VALUES "
                    f"({', '.join(['%s'] * len(keys))})",
                    _bind(columns, cols),
                )
                counts["inserted"] += 1
                continue

            old = dict(existing)
            # update only what actually differs, and never the health columns
            changes = {k: v for k, v in values.items()
                       if k not in HEALTH_COLUMNS and old.get(k) != v}
            if not changes:
                counts["unchanged"] += 1
                continue
            set_sql = ", ".join(f"{k} = %s" for k in changes)
            c.execute(
                f"UPDATE sources SET {set_sql}, updated_at = now() WHERE id = %s",
                [*_bind(changes, cols), sid],
            )
            counts["updated"] += 1
        total = sum(counts.values())
    logger.info("source registry synced", extra={"path": str(file_path), **counts})
    assert total == len(entries)
    return counts


def list_sources(*, enabled_only: bool = False) -> list[dict]:
    """Full source rows (native psycopg types: dicts for jsonb, datetimes for timestamps)."""
    with db.conn() as c:
        rows = c.execute(
            "SELECT * FROM sources" + (" WHERE enabled" if enabled_only else "")
            + " ORDER BY priority DESC, name"
        ).fetchall()
    return [dict(r) for r in rows]


def get_source(source_id: str) -> dict | None:
    """One source row as a plain dict — the exact shape adapters accept (SRC-04)."""
    with db.conn() as c:
        row = c.execute("SELECT * FROM sources WHERE id = %s", (source_id,)).fetchone()
    return dict(row) if row else None


def set_enabled(source_id: str, enabled: bool, actor: str, reason: str) -> bool:
    """Enable/disable a source with an editorial_actions trail (SRC-01). False if unknown id."""
    with db.conn() as c:
        row = c.execute("SELECT enabled, name FROM sources WHERE id = %s FOR UPDATE",
                        (source_id,)).fetchone()
        if row is None:
            return False
        c.execute(
            "UPDATE sources SET enabled = %s, updated_at = now() WHERE id = %s",
            (bool(enabled), source_id),
        )
        c.execute(
            """
            INSERT INTO editorial_actions (id, actor, action, target_type, target_id, reason, before, after)
            VALUES (%s, %s, %s, 'source', %s, %s, %s, %s)
            """,
            (
                ids.new_id("act"),
                actor,
                "enable" if enabled else "disable",
                source_id,
                reason,
                Jsonb({"enabled": bool(row["enabled"])}),
                Jsonb({"enabled": bool(enabled)}),
            ),
        )
    logger.info("source enabled flag changed",
                extra={"source_id": source_id, "enabled": bool(enabled), "actor": actor})
    return True
