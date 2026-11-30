"""Entity resolution and per-article mentions (ENT-01/03/04, AC-15 data level).

Two hard rules from the spec shape this module:

* **Never merge by name (ENT-01).** Chinese names are shared by many people, so :func:`resolve`
  returns an entity only when an *approved* profile of the *same kind* matches the surface exactly
  once. Zero matches → unresolved; two matches → ambiguous. Both become ``entity_id = NULL``.
* **No invented biography (ENT-04/ANN-05/ANN-07).** A mention stores only what the article (or the
  model's contextual note about this article) says, never a generated profile, and nothing that
  reads like a citation we did not retrieve — URL-bearing notes are dropped rather than published.

Nothing here creates an ``entities`` row: profiles come from the editor/admin path, where a human
attaches evidence. An unresolved mention is a first-class outcome, and the public projection shows
it as a card with no id and only the article-internal context (``EntityCard{id:null}``).
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from cain import ids

__all__ = ["CONF_RESOLVED", "CONF_UNCERTAIN", "CONF_UNRESOLVED", "clean_note", "record_mentions",
           "resolve"]

CONF_RESOLVED = 0.9
CONF_UNRESOLVED = 0.7
CONF_UNCERTAIN = 0.5

_KINDS = ("person", "organization", "model", "project")
#: a contextual note must not smuggle in a citation the pipeline never fetched (ANN-07)
_CITATION_RE = re.compile(r"https?://|www\.|\[\d+\]|\(source:|\bacquired at\b", re.IGNORECASE)
_WS_RE = re.compile(r"\s+")


def resolve(conn: Any, surface: str, kind: str) -> str | None:
    """The approved entity this exact name refers to — but only when the match is unique (ENT-01).

    Matches ``name_zh``, ``name_en`` or an alias, same kind, ``status='approved'``. Any ambiguity
    returns ``None``: an unresolved mention is honest, a merged profile is not (ENT-04). Auto profiles
    (D-031) are never matched by name: two people can share one, so each article's mention is checked in
    its own context by profile_entities, which reuses an auto entity only through the same source URL.
    """
    name = (surface or "").strip()
    if not name or kind not in _KINDS:
        return None
    rows = conn.execute(
        """
        SELECT id FROM entities
         WHERE status = 'approved' AND kind = %s
           AND (name_zh = %s OR name_en = %s OR (status = 'approved' AND %s = ANY(aliases)))
         LIMIT 2
        """,
        (kind, name, name, name),
    ).fetchall()
    if len(rows) == 1:
        return str(rows[0]["id"])
    return None  # zero (unknown) or several (ambiguous) — never merge by name


def clean_note(note: Any) -> str | None:
    """Whitespace-normalised contextual note; dropped when it looks like an invented citation."""
    if not isinstance(note, str):
        return None
    text = _WS_RE.sub(" ", note).strip()
    if not text or len(text) > 400 or _CITATION_RE.search(text):
        return None
    return text


def _segments_with(segments: Sequence[tuple[str, str]], surface: str) -> list[str]:
    """Where the name actually appears in the stored text — evidence, never guessed (ENT-02)."""
    if not surface:
        return []
    return [sid for sid, text in segments if surface in text]


def _upsert(conn: Any, *, revision_id: str, entity_id: str | None, surface: str, role: str,
            context_note: str | None, segment_ids: list[str], confidence: float,
            name_en: str | None = None) -> dict[str, Any]:
    conn.execute(
        """
        INSERT INTO article_entities (id, revision_id, entity_id, surface, role, context_note,
                                      segment_ids, confidence, name_en)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (revision_id, surface, role) DO UPDATE
           SET entity_id   = COALESCE(article_entities.entity_id, EXCLUDED.entity_id),
               context_note = COALESCE(article_entities.context_note, EXCLUDED.context_note),
               segment_ids  = EXCLUDED.segment_ids,
               confidence   = EXCLUDED.confidence,
               name_en = COALESCE(EXCLUDED.name_en, article_entities.name_en)
        """,
        (ids.new_id("ae"), revision_id, entity_id, surface, role, context_note, segment_ids, confidence, name_en),
    )
    row = conn.execute(
        "SELECT entity_id, context_note, confidence FROM article_entities "
        "WHERE revision_id = %s AND surface = %s AND role = %s",
        (revision_id, surface, role),
    ).fetchone()
    return dict(row) if row else {"entity_id": entity_id, "context_note": context_note,
                                  "confidence": confidence}


def record_mentions(conn: Any, revision_id: str, summary_entities: Any, picks: Any, *,
                    max_mentions: int = 20) -> list[dict[str, Any]]:
    """Write ``article_entities`` rows for this revision and return them for annotation use.

    ``summary_entities`` are the StructuredSummary ``entities`` entries (surface/kind/role);
    ``picks`` are the annotate stage's picks, which may add a contextual note for a name. Roles stay
    distinct (ENT-03): a byline ``author``, a ``quoted`` speaker and a ``subject`` never collapse
    into one row, and the byline is recorded even when no profile exists.

    Returns one dict per mention: ``{surface, kind, role, entity_id, context_note, uncertain,
    confidence, extra_surfaces, segment_ids}`` — ``extra_surfaces`` carries the approved English
    spelling so the summary layer can find the name in English bullets.
    """
    note_by_surface: dict[str, dict[str, Any]] = {}
    for pick in picks or []:
        if isinstance(pick, dict):
            kind, surface, note = pick.get("kind"), pick.get("surface"), pick.get("contextual_note")
            uncertain = bool(pick.get("uncertain"))
        else:
            kind, surface, note = pick.kind, pick.surface, pick.contextual_note
            uncertain = bool(pick.uncertain)
        if kind in ("person", "organization") and isinstance(surface, str) and surface.strip():
            note_by_surface[surface.strip()] = {"note": clean_note(note), "uncertain": uncertain}

    stored = conn.execute(
        "SELECT id, text FROM source_segments WHERE revision_id = %s ORDER BY ordinal ASC",
        (revision_id,),
    ).fetchall()
    segments_in = [(r["id"], r["text"] or "") for r in stored]

    author = conn.execute(
        "SELECT a.author_name FROM articles a JOIN article_revisions r ON r.article_id = a.id "
        "WHERE r.id = %s",
        (revision_id,),
    ).fetchone()

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(surface: str, kind: str, role: str, pick: dict[str, Any] | None,
            name_en: str | None = None) -> None:
        surface = (surface or "").strip()
        if not surface or (surface, role) in seen or len(out) >= max_mentions:
            return
        seen.add((surface, role))
        entity_id = resolve(conn, surface, kind) if kind in _KINDS else None
        extra: list[str] = []
        if entity_id:
            profile = conn.execute(
                "SELECT name_en, name_zh, aliases FROM entities WHERE id = %s", (entity_id,)
            ).fetchone()
            if profile:
                extra = [p for p in [profile["name_en"], *(profile["aliases"] or [])]
                         if isinstance(p, str) and p.strip() and p.strip() != surface]
        uncertain = bool((pick or {}).get("uncertain"))
        note = (pick or {}).get("note")
        confidence = CONF_UNCERTAIN if uncertain else (CONF_RESOLVED if entity_id else CONF_UNRESOLVED)
        # Only segments where the name literally appears; no stored hit → no evidence ids.
        segments = _segments_with(segments_in, surface)
        row = _upsert(conn, revision_id=revision_id, entity_id=entity_id, surface=surface, role=role,
                      context_note=note, segment_ids=segments, confidence=confidence, name_en=name_en)
        out.append({
            "surface": surface, "name_en": name_en, "kind": kind, "role": role,
            "entity_id": row.get("entity_id", entity_id),
            "context_note": row.get("context_note") if row.get("context_note") is not None else note,
            "uncertain": uncertain, "confidence": row.get("confidence", confidence),
            "extra_surfaces": extra, "segment_ids": segments,
        })

    for entity in summary_entities or []:
        if isinstance(entity, dict):
            surface, kind, role = entity.get("surface"), entity.get("kind"), entity.get("role")
            name_en = entity.get("name_en")
        else:
            surface, kind, role = entity.surface, entity.kind, entity.role
            name_en = entity.name_en
        if not isinstance(surface, str) or not surface.strip() or kind not in _KINDS:
            continue
        surface = surface.strip()
        pick = note_by_surface.get(surface)
        add(surface, str(kind), str(role or "mentioned"), pick,
            name_en if isinstance(name_en, str) else None)

    if author and isinstance(author["author_name"], str) and author["author_name"].strip():
        # ENT-03: the byline is its own role; it gets a profile only if one is already approved.
        add(author["author_name"], "person", "author", None)

    return out
