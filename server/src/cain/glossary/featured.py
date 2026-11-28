"""Daily featured word selection and editor override."""
from __future__ import annotations

import hashlib
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from cain import db
from cain.config import pipeline_config
from cain.db import Jsonb
from cain.glossary import lookup
from cain.ids import new_id


def _featured_tz() -> ZoneInfo:
    tz_name = pipeline_config().get("schedule", {}).get("featured_word_tz", "Asia/Shanghai")
    return ZoneInfo(tz_name)


def _normalize_day(day: date | datetime | str | None) -> date:
    if day is None:
        return datetime.now(_featured_tz()).date()
    if isinstance(day, datetime):
        return day.date()
    if isinstance(day, str):
        return date.fromisoformat(day)
    return day


def _pick_hash(day: date, entry_id: str) -> str:
    return hashlib.sha256(f"{day.isoformat()}{entry_id}".encode()).hexdigest()


def _format_result(row: dict[str, Any]) -> dict[str, Any]:
    entry = lookup.get_entry(row["entry_id"])
    return {
        "day": row["day"].isoformat(),
        "entry": entry,
        "article_id": row["article_id"],
        "reason": row["reason"],
    }


def pick_for_day(day: date | datetime | str | None = None) -> dict[str, Any]:
    """Select (idempotently) the featured glossary word for the given day."""
    target_day = _normalize_day(day)
    tz = _featured_tz()
    window_start = target_day - timedelta(days=30)
    window_end = target_day + timedelta(days=30)
    article_cutoff = datetime.combine(target_day, time(23, 59, 59, 999999), tzinfo=tz) - timedelta(days=7)

    with db.conn() as c:
        existing = c.execute(
            "SELECT day, entry_id, article_id, reason FROM featured_words WHERE day = %s",
            (target_day,),
        ).fetchone()
        if existing is not None:
            return _format_result(existing)

        recent_rows = c.execute(
            """
            SELECT DISTINCT ON (ge.id)
                   ge.id AS entry_id,
                   a.id AS article_id
            FROM glossary_entries ge
            JOIN annotation_occurrences ao
              ON ao.glossary_entry_id = ge.id
             AND ao.valid = true
            JOIN publication_snapshots ps
              ON ps.revision_id = ao.revision_id
             AND ps.withdrawn_at IS NULL
            JOIN articles a
              ON a.current_snapshot_id = ps.id
             AND a.status = 'published'
            WHERE ge.status = 'approved'
              AND COALESCE(a.published_at, a.discovered_at) >= %s
              AND ge.id NOT IN (
                  SELECT fw.entry_id
                  FROM featured_words fw
                  WHERE fw.day BETWEEN %s AND %s
              )
            ORDER BY ge.id, COALESCE(a.published_at, a.discovered_at) DESC, ps.published_at DESC, a.id ASC
            """,
            (article_cutoff, window_start, window_end),
        ).fetchall()

        if recent_rows:
            chosen = min(recent_rows, key=lambda r: _pick_hash(target_day, r["entry_id"]))
            chosen_entry_id = chosen["entry_id"]
            chosen_article_id = chosen["article_id"]
            reason = "recent_article"
        else:
            fallback_rows = c.execute(
                """
                SELECT ge.id AS entry_id
                FROM glossary_entries ge
                WHERE ge.status = 'approved'
                  AND ge.id NOT IN (
                      SELECT fw.entry_id
                      FROM featured_words fw
                      WHERE fw.day BETWEEN %s AND %s
                  )
                """,
                (window_start, window_end),
            ).fetchall()

            if not fallback_rows:
                fallback_rows = c.execute(
                    "SELECT id AS entry_id FROM glossary_entries WHERE status = 'approved'"
                ).fetchall()

            if not fallback_rows:
                raise LookupError("No approved glossary entries available for featured word")

            chosen = min(fallback_rows, key=lambda r: _pick_hash(target_day, r["entry_id"]))
            chosen_entry_id = chosen["entry_id"]
            chosen_article_id = None
            reason = "fallback_reuse"

        inserted = c.execute(
            """
            INSERT INTO featured_words (day, entry_id, article_id, reason)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (day) DO NOTHING
            RETURNING day, entry_id, article_id, reason
            """,
            (target_day, chosen_entry_id, chosen_article_id, reason),
        ).fetchone()

        if inserted is None:
            inserted = c.execute(
                "SELECT day, entry_id, article_id, reason FROM featured_words WHERE day = %s",
                (target_day,),
            ).fetchone()

    return _format_result(inserted)


def override(day: date | datetime | str, entry_id: str, actor: str, reason: str) -> dict[str, Any]:
    """Editor override for a day's featured word, recording an editorial_actions audit row."""
    target_day = _normalize_day(day)
    if not reason or not reason.strip():
        raise ValueError("Override reason is required")

    with db.conn() as c:
        target_entry = c.execute(
            "SELECT id FROM glossary_entries WHERE id = %s",
            (entry_id,),
        ).fetchone()
        if target_entry is None:
            raise LookupError(f"Glossary entry not found: {entry_id}")

        prev = c.execute(
            "SELECT day, entry_id, article_id, reason FROM featured_words WHERE day = %s",
            (target_day,),
        ).fetchone()
        before_doc = (
            {
                "day": prev["day"].isoformat(),
                "entry_id": prev["entry_id"],
                "article_id": prev["article_id"],
                "reason": prev["reason"],
            }
            if prev is not None
            else None
        )

        row = c.execute(
            """
            INSERT INTO featured_words (day, entry_id, article_id, reason)
            VALUES (%s, %s, NULL, 'editor_override')
            ON CONFLICT (day) DO UPDATE SET
              entry_id = EXCLUDED.entry_id,
              article_id = NULL,
              reason = 'editor_override'
            RETURNING day, entry_id, article_id, reason
            """,
            (target_day, entry_id),
        ).fetchone()

        after_doc = {
            "day": target_day.isoformat(),
            "entry_id": entry_id,
            "article_id": None,
            "reason": "editor_override",
        }
        c.execute(
            """
            INSERT INTO editorial_actions
              (id, actor, action, target_type, target_id, reason, before, after)
            VALUES (%s, %s, 'feature_word', 'featured_word', %s, %s, %s, %s)
            """,
            (
                new_id("act"),
                actor,
                target_day.isoformat(),
                reason.strip(),
                Jsonb(before_doc) if before_doc is not None else None,
                Jsonb(after_doc),
            ),
        )

    return _format_result(row)
