"""D-033 additions to the public document: the glossed Chinese title, the Voices pull quote and author role, and
the author's profile card. Each reads only what its stage stored for the gated revision; nothing is invented here.

The stages that fill ``article_extras`` (``title_gloss``, ``voice_quote``) and the author intros
(``profile_entities`` for role ``author``) own the model calls; this module only projects.
"""
from __future__ import annotations

import re
from typing import Any

import psycopg

__all__ = ["author_profile", "normalize_for_match", "title_gloss", "voice_fields"]


def _extra(c: psycopg.Connection, revision_id: str, kind: str) -> tuple[dict[str, Any] | None, str]:
    row = c.execute(
        "SELECT x.data, coalesce(r.resolved_model, r.requested_model, '') AS model FROM article_extras x "
        "LEFT JOIN processing_runs r ON r.id = x.run_id WHERE x.revision_id = %s AND x.kind = %s",
        (revision_id, kind),
    ).fetchone()
    if row is None or not isinstance(row["data"], dict):
        return None, ""
    return row["data"], row["model"] or ""


def title_gloss(c: psycopg.Connection, revision_id: str, original_title: str | None) -> dict[str, Any] | None:
    """The stored word split, only while it still spells the current Chinese title exactly."""
    data, model = _extra(c, revision_id, "title_words")
    words = (data or {}).get("words")
    if not words or not original_title:
        return None
    if "".join(str(w.get("zh") or "") for w in words).replace(" ", "") != original_title.replace(" ", ""):
        return None
    return {"words": [{"zh": str(w["zh"]), "pinyin": w.get("pinyin") or None, "en": w.get("en") or None}
                      for w in words], "made_by": model}


def normalize_for_match(text: str) -> str:
    """Compare quotes across typographic variants: curly vs straight quotes, dashes, whitespace."""
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = text.replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def voice_fields(c: psycopg.Connection, revision_id: str, english_text: str) -> dict[str, Any]:
    """``pull_quote`` only while it is still verbatim in the published translation; ``author_role`` as stored."""
    data, _ = _extra(c, revision_id, "voice_quote")
    data = data or {}
    quote = str(data.get("quote") or "").strip()
    if not quote or normalize_for_match(quote) not in normalize_for_match(english_text):
        quote = ""
    role = str(data.get("author_role") or "").strip()
    return {"pull_quote": quote or None, "author_role": role or None}


def author_profile(c: psycopg.Connection, revision_id: str, card_for) -> dict[str, Any] | None:
    """The author's entity card (with its intro) when profile_entities linked one; else None.

    ``card_for(entity_id, context_note)`` is projection's own EntityCard builder, so roles and backgrounds are
    shown exactly as they are elsewhere.
    """
    row = c.execute(
        "SELECT entity_id, context_note FROM article_entities WHERE revision_id = %s AND role = 'author' "
        "AND entity_id IS NOT NULL ORDER BY confidence DESC NULLS LAST, id LIMIT 1",
        (revision_id,),
    ).fetchone()
    if row is None:
        return None
    return card_for(row["entity_id"], row["context_note"])
