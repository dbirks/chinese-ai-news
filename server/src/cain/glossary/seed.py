"""Seed loader for config/glossary.yaml (idempotent upsert by (simplified, pinyin))."""
from __future__ import annotations

import pathlib
from typing import Any

import yaml

from cain import db
from cain.config import REPO_SERVER_DIR
from cain.glossary import lookup
from cain.glossary import pinyin as pinyin_utils
from cain.ids import new_id

DEFAULT_GLOSSARY_PATH = REPO_SERVER_DIR / "config" / "glossary.yaml"


def _opt_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s or None


def _normalize_senses(raw_senses: list[dict[str, Any]]) -> list[tuple[int, str, str | None, str | None, str | None, str | None, str | None]]:
    out: list[tuple[int, str, str | None, str | None, str | None, str | None, str | None]] = []
    for idx, s in enumerate(raw_senses):
        out.append((
            idx,
            str(s["english"]).strip(),
            _opt_str(s.get("note")),
            _opt_str(s.get("example_zh")),
            _opt_str(s.get("example_en")),
            _opt_str(s.get("example_kind")),
            _opt_str(s.get("example_source_url")),
        ))
    return out


def load_seed(path: str | pathlib.Path | None = None) -> dict[str, int]:
    """Upsert glossary entries from YAML by (simplified, pinyin) without deleting missing entries."""
    seed_path = pathlib.Path(path) if path is not None else DEFAULT_GLOSSARY_PATH
    data = yaml.safe_load(seed_path.read_text(encoding="utf-8")) or {}
    entries = data.get("entries") or []

    inserted = 0
    updated = 0
    unchanged = 0

    with db.conn() as c:
        for raw in entries:
            simplified = str(raw["simplified"]).strip()
            pinyin_str = str(raw["pinyin"]).strip()
            traditional = _opt_str(raw.get("traditional"))
            category = str(raw.get("category") or "vocab").strip()
            pinyin_plain = pinyin_utils.plain(pinyin_str)
            desired_senses = _normalize_senses(raw.get("senses") or [])

            existing = c.execute(
                """
                SELECT id, traditional, category, category_legacy, pinyin_plain
                FROM glossary_entries
                WHERE simplified = %s AND pinyin = %s
                """,
                (simplified, pinyin_str),
            ).fetchone()

            if existing is None:
                entry_id = new_id("gls")
                c.execute(
                    """
                    INSERT INTO glossary_entries
                      (id, simplified, traditional, pinyin, pinyin_plain, category, status, source)
                    VALUES (%s, %s, %s, %s, %s, %s, 'approved', 'seed')
                    """,
                    (entry_id, simplified, traditional, pinyin_str, pinyin_plain, category),
                )
                for ordinal, english, note, example_zh, example_en, example_kind, example_source_url in desired_senses:
                    c.execute(
                        """
                        INSERT INTO glossary_senses
                          (id, entry_id, ordinal, english, note, example_zh, example_en, example_kind, example_source_url)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            new_id("sns"),
                            entry_id,
                            ordinal,
                            english,
                            note,
                            example_zh,
                            example_en,
                            example_kind,
                            example_source_url,
                        ),
                    )
                inserted += 1
                continue

            entry_id = existing["id"]
            existing_senses_rows = c.execute(
                """
                SELECT ordinal, english, note, example_zh, example_en, example_kind, example_source_url
                FROM glossary_senses
                WHERE entry_id = %s
                ORDER BY ordinal ASC
                """,
                (entry_id,),
            ).fetchall()
            existing_senses = [
                (
                    r["ordinal"],
                    r["english"],
                    r["note"],
                    r["example_zh"],
                    r["example_en"],
                    r["example_kind"],
                    r["example_source_url"],
                )
                for r in existing_senses_rows
            ]

            # D-033: a recategorised entry (old value kept in category_legacy) keeps its reader-facing category;
            # the seed file still carries the legacy value and must not undo the recategorisation on every deploy.
            if existing.get("category_legacy") is not None:
                category = existing["category"]
            meta_same = (
                existing["traditional"] == traditional
                and existing["category"] == category
                and existing["pinyin_plain"] == pinyin_plain
            )
            if meta_same and existing_senses == desired_senses:
                unchanged += 1
                continue

            c.execute(
                """
                UPDATE glossary_entries
                SET traditional = %s,
                    category = %s,
                    pinyin_plain = %s,
                    version = version + 1,
                    updated_at = now()
                WHERE id = %s
                """,
                (traditional, category, pinyin_plain, entry_id),
            )
            for ordinal, english, note, example_zh, example_en, example_kind, example_source_url in desired_senses:
                c.execute(
                    """
                    INSERT INTO glossary_senses
                      (id, entry_id, ordinal, english, note, example_zh, example_en, example_kind, example_source_url)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (entry_id, ordinal) DO UPDATE SET
                      english = EXCLUDED.english,
                      note = EXCLUDED.note,
                      example_zh = EXCLUDED.example_zh,
                      example_en = EXCLUDED.example_en,
                      example_kind = EXCLUDED.example_kind,
                      example_source_url = EXCLUDED.example_source_url
                    """,
                    (
                        new_id("sns"),
                        entry_id,
                        ordinal,
                        english,
                        note,
                        example_zh,
                        example_en,
                        example_kind,
                        example_source_url,
                    ),
                )
            if len(existing_senses) > len(desired_senses):
                c.execute(
                    """
                    UPDATE annotation_occurrences
                    SET sense_id = NULL
                    WHERE sense_id IN (
                        SELECT id FROM glossary_senses WHERE entry_id = %s AND ordinal >= %s
                    )
                    """,
                    (entry_id, len(desired_senses)),
                )
                c.execute(
                    "DELETE FROM glossary_senses WHERE entry_id = %s AND ordinal >= %s",
                    (entry_id, len(desired_senses)),
                )
            updated += 1

    if inserted or updated:
        lookup.invalidate_cache()

    return {"inserted": inserted, "updated": updated, "unchanged": unchanged}
