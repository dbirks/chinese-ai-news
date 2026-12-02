"""Public projection: build ``publication_snapshots.public_doc`` (ARCHITECTURE §8 ``ArticleView``).

This is the allowlist (API-01). Nothing else may reach a public response, and nothing that the
rights mode does not permit may enter the document in the first place:

* ``summary_only`` / ``link_only`` never copy a single character of source text or unshipped
  translation text into the document — not into ``reading``, ``tldr``, ``annotations``, ``related``
  or ``search_text`` (RIGHTS-02, AC-20). :func:`assert_no_forbidden` is the test-side proof.
* annotations are re-validated against the *exact* text being shipped (ANN-02): code-point offsets
  are checked against the string that will actually appear in ``public_doc``, so a stale annotation
  or one attached to a segment that rights excluded is dropped instead of leaking.
* ``related`` cards are re-projected from StoryCard fields only.

Timestamps are ISO-8601 UTC with ``Z``; unknown stays ``null`` (§2).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any

import psycopg

from cain.extract.boilerplate import trim_published_segments
from cain.glossary import lookup
from cain.pipeline.article_text import short_id
from cain.publish import extras, gate
from cain.publish.gate import EXCERPT, FULL, LINK_ONLY, SUMMARY_ONLY

__all__ = ["STORY_CARD_KEYS", "assert_no_forbidden", "build_public_doc", "story_card_view"]

#: ARCHITECTURE §8 StoryCard — the only fields a re-projected card may carry.
STORY_CARD_KEYS: tuple[str, ...] = (
    "id", "title_en", "title_zh", "source", "author", "forms", "section", "topics",
    "published_at", "discovered_at", "is_archival", "teaser", "mode", "original_url",
    "why_selected", "score", "dither_seed", "pull_quote", "author_role", "lead_appeal", "body_chars",
)

MAX_TEASER = 3
MAX_RELATED = 4
MAX_ENTITIES = 12
RELATED_WINDOW_DAYS = 7
_WHY_SELECTED_MIN_SCORE = 0.6
_FORBIDDEN_MIN_LEN = 12

_CTX_SQL = """
    SELECT a.id, a.source_id, a.canonical_url, a.original_title, a.author_name, a.published_at,
           a.discovered_at, a.language, a.status, a.is_archival,
           s.id AS source_id_ref, s.name AS source_name, s.name_zh AS source_name_zh,
           s.source_type AS source_type, s.homepage AS source_homepage,
           s.section_hint AS section_hint, s.max_excerpt_chars AS max_excerpt_chars,
           r.id AS revision_id, r.ordinal AS revision_ordinal, r.extraction_scope AS extraction_scope
      FROM articles a
      JOIN sources s ON s.id = a.source_id
      JOIN article_revisions r ON r.id = %s
     WHERE a.id = %s
"""


_CJK = "\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef"
_CJK_PAREN = re.compile(rf"\s*[（(][^()（）]*[{_CJK}][^()（）]*[)）]")
_CJK_RUN = re.compile(rf"[{_CJK}]+")
#: Han characters only (pinyin is meaningless for a Latin name or punctuation).
_HAN_CHARS = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
#: Compound surnames are two characters; every other Chinese surname we meet is one. Both scripts.
_COMPOUND_SURNAMES = frozenset((
    "欧阳", "歐陽", "欧陽", "司马", "司馬", "上官", "东方", "東方", "诸葛", "諸葛", "南宫", "南宮",
    "西门", "西門", "东郭", "東郭", "独孤", "獨孤", "慕容", "夏侯", "长孙", "長孫", "宇文", "轩辕", "軒轅",
    "司徒", "司空", "申屠", "呼延", "闻人", "聞人", "左丘", "夹谷", "夾谷", "颛孙", "顓孫", "仲孙", "仲孫",
    "公孙", "公孫", "公羊", "公冶", "澹台", "太史", "端木", "百里", "百裡",
))


_PINYIN_SYLLABLE = re.compile(r"[A-Za-z\u00c0-\u024f]+")


_LATIN_GLOSS = re.compile(r"\s*[（(][^（）()\u3400-\u9fff]*[）)]\s*$")


def clean_name_zh(name_zh: str | None) -> str | None:
    """The Chinese name as a reader should see it (D-034): a trailing parenthesised Latin gloss the
    profile stage sometimes stores ("凯文·艾莫兹（Kévin Aymoz）") is dropped — the English name is
    already the card's first line, and the gloss also kept the name from getting its pinyin."""
    if name_zh is None:
        return None
    cleaned = _LATIN_GLOSS.sub("", name_zh).strip()
    return cleaned if cleaned and _HAN_CHARS.search(cleaned) else name_zh.strip() or None


def name_pinyin(name_zh: str | None, kind: str = "") -> str | None:
    """Tone-marked pinyin of a stored Chinese name (D-034), shown under it in the reader's card.

    People are written the way a reader looks them up — surname first, then the given name as one
    word ("Wáng Shuāng", "Zhāng Sānfēng"); organizations are spaced by word ("Zìjié Tiàodòng").
    ``None`` when the name is absent or holds no Han characters: we never invent a romanisation for
    "OpenAI", and a rare character pypinyin cannot read stays unromanised rather than echoed.
    """
    name = (clean_name_zh(name_zh) or "").strip()
    if not name or not _HAN_CHARS.search(name):
        return None
    from pypinyin import Style
    from pypinyin import pinyin as _pinyin

    syllables = [item[0] for item in _pinyin(name, style=Style.TONE, heteronym=False)]
    # one syllable per character, each of them really romanised: pypinyin echoes what it cannot read
    # (a rare character, digits, a Latin run), and an echoed character is not a pronunciation
    if len(syllables) != len(name) or any(
            not _PINYIN_SYLLABLE.fullmatch(s) for s in syllables if s != "·"):
        return None
    if "·" in name:  # a transliterated foreign name: one word per ·-separated part ("Kǎiwén Àimòzī")
        parts, word = [], ""
        for s in syllables:
            if s == "·":
                parts.append(word)
                word = ""
            else:
                word += s
        parts.append(word)
        return " ".join(p.capitalize() for p in parts if p)
    if kind == "person":
        first = 2 if name[:2] in _COMPOUND_SURNAMES else 1
        first = min(first, max(len(syllables) - 1, 1))
        surname = "".join(syllables[:first]).capitalize()
        given = "".join(syllables[first:]).capitalize()
        return " ".join(p for p in (surname, given) if p)
    from pypinyin.seg.simpleseg import seg

    words = [w for w in seg(name) if _HAN_CHARS.search(w)] or [name]
    parts: list[str] = []
    for word in words:
        # the segmenter's words cover the name in order; pypinyin gave one syllable per character
        count = len(_HAN_CHARS.findall(word))
        chunk, syllables = "".join(syllables[:count]), syllables[count:]
        if chunk:
            parts.append(chunk.capitalize())
    return " ".join(parts) or None


def english_only(text: str) -> str:
    """Background text is English for English readers (owner, 2026-11-30): drop parenthesised Chinese
    ("Sony (索尼)" → "Sony") and any stray Chinese run, then tidy the spacing."""
    out = _CJK_PAREN.sub("", text)
    out = _CJK_RUN.sub("", out)
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    out = re.sub(r",\s*(?:abbreviated as|also known as|or)\s*,", "", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def iso(value: datetime | None) -> str | None:
    """UTC ISO-8601 with ``Z`` (§2). Naive datetimes are assumed UTC; None stays None."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def dither_seed(article_id: str) -> int:
    """Deterministic per-article seed for the dither art (never random, never stored state)."""
    return int(hashlib.sha256(article_id.encode("utf-8")).hexdigest()[:8], 16) % (2 ** 31)


# ─────────────── pieces ───────────────

def _source_ref(ctx: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": ctx["source_id_ref"],
        "name": ctx["source_name"],
        "name_zh": ctx["source_name_zh"],
        "source_type": ctx["source_type"] or "",
        "homepage": ctx["source_homepage"] or "",
    }


def _claims(summary: dict[str, Any] | None) -> list[dict[str, Any]]:
    """TL;DR claims of the *displayed* summary version, in stored order."""
    if summary is None:
        return []
    data = summary["data"] or {}
    out: list[dict[str, Any]] = []
    for claim in data.get("tldr") or []:
        if not isinstance(claim, dict):
            continue
        text = claim.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        segs = [s for s in (claim.get("segment_ids") or []) if isinstance(s, str)]
        out.append({
            "text": text,
            "claim_type": claim.get("claim_type") or "reported_fact",
            "speaker": claim.get("speaker") if isinstance(claim.get("speaker"), str) else None,
            "segment_ids": segs,
        })
    return out


def _tldr(summary: dict[str, Any] | None, claims: list[dict[str, Any]]) -> dict[str, Any] | None:
    if summary is None:
        return None
    data = summary["data"] or {}
    thesis = data.get("thesis")
    # D-034: readers never see the summary's caveats (most were reflexive boilerplate), so the public
    # document does not carry them either; they stay in summary_versions for the admin and review.
    return {"input_scope": summary["input_scope"], "claims": claims,
            "thesis": thesis if isinstance(thesis, str) and thesis.strip() else None,
            "caveats": []}


def _translation_map(translation: dict[str, Any] | None) -> dict[str, str]:
    """short source-segment id → English text.

    A translation segment covering several source segments attaches its text to the **first** id
    and an empty string to the others, so no source segment silently gets text that was translated
    against a different span.
    """
    mapping: dict[str, str] = {}
    if translation is None:
        return mapping
    for seg in translation["segments"] or []:
        if not isinstance(seg, dict):
            continue
        ids = [i for i in (seg.get("source_segment_ids") or []) if isinstance(i, str)]
        if not ids and isinstance(seg.get("id"), str):
            ids = [seg["id"]]
        text = seg.get("text") if isinstance(seg.get("text"), str) else ""
        for pos, raw_id in enumerate(ids):
            sid = short_id(raw_id)
            if sid not in mapping:
                mapping[sid] = text if pos == 0 else ""
    return mapping


def _reading_segments(
    c: psycopg.Connection, revision_id: str, mode: str, max_excerpt_chars: int | None,
    translation: dict[str, Any] | None, title: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, str]]:
    """(segments to ship, zh text by short id, en text by short id).

    ``summary_only``/``link_only`` return no segments at all — the reader sees the summary, never the
    source text (RIGHTS-02, AC-20). ``excerpt`` keeps segments, in order, while their combined
    Chinese length stays within the source's ``max_excerpt_chars``.
    """
    if mode not in (EXCERPT, FULL):
        return [], {}, {}
    rows = c.execute(
        "SELECT id, kind, text FROM source_segments WHERE revision_id = %s ORDER BY ordinal ASC",
        (revision_id,),
    ).fetchall()
    en_map = _translation_map(translation)
    limit = int(max_excerpt_chars or 0)
    used = 0
    shipped: list[dict[str, Any]] = []
    zh_by_id: dict[str, str] = {}
    en_by_id: dict[str, str] = {}
    for row in rows:
        text = row["text"] or ""
        if mode == EXCERPT:
            if limit <= 0 or used + len(text) > limit:
                break
            used += len(text)
        sid = short_id(row["id"])
        en = en_map.get(sid)
        shipped.append({"id": sid, "kind": row["kind"] or "p", "zh": text, "en": en})
    # D-036: drop the page chrome at the edges (byline/promo lines, the sidebar "hot news" tail) by
    # the Chinese text, taking its paired English with it, so an already-published story loses the cruft
    # on re-projection without re-translation. The article's own title is passed so a headline repeated
    # as the first paragraph goes too. The maps are rebuilt from what ships, so no annotation can
    # reference a segment that is not displayed.
    shipped = trim_published_segments(shipped, title=title)
    for seg in shipped:
        sid = seg["id"]
        zh_by_id[sid] = seg["zh"]
        en_by_id[sid] = seg["en"] or ""
    return shipped, zh_by_id, en_by_id


def _claim_index(segment_id: str | None) -> int | None:
    """``c0``/``0`` → 0 (the frontend keys summary claims as ``c<i>``); anything else → None."""
    token = (segment_id or "").strip()
    if token.startswith("c") and token[1:].isdigit():
        return int(token[1:])
    if token.isdigit():
        return int(token)
    return None


def _glossary_api(c: psycopg.Connection, entry_id: str | None) -> dict[str, Any] | None:
    """GlossaryEntry for ``entry_id`` on the caller's connection (mirrors lookup.get_entry).

    Uses :func:`cain.glossary.lookup.as_api` for the shape; reads here rather than
    ``lookup.get_entry`` so the publisher never needs a second pool connection inside its own
    transaction. Follows ``redirect_to`` so a retired entry still resolves.
    """
    if not entry_id:
        return None
    seen: set[str] = set()
    current = entry_id
    row: dict[str, Any] | None = None
    for _ in range(6):
        if current in seen:
            break
        seen.add(current)
        fetched = c.execute(
            "SELECT id, simplified, traditional, pinyin, category, status, redirect_to "
            "FROM glossary_entries WHERE id = %s",
            (current,),
        ).fetchone()
        if fetched is None:
            break
        row = fetched
        if not row.get("redirect_to"):
            break
        current = row["redirect_to"]
    if row is None:
        return None
    senses = c.execute(
        "SELECT id, english, note, example_zh, example_en, example_kind FROM glossary_senses "
        "WHERE entry_id = %s ORDER BY ordinal ASC",
        (row["id"],),
    ).fetchall()
    return lookup.as_api({**row, "senses": senses})


def _unresolved_card(surface: str | None, context_note: str | None, *, kind: str = "unknown",
                     name_pinyin: str | None = None) -> dict[str, Any]:
    """A mention we could not resolve: no id, no invented identity, only what the article said."""
    return {"id": None, "kind": kind, "name_en": None, "name_zh": surface,
            "name_pinyin": name_pinyin,
            "context_note": context_note, "roles": [], "status": "unresolved", "background": None}


def _card_from_entity(
    c: psycopg.Connection, cache: dict[str, dict[str, Any] | None], entity_id: str,
    context_note: str | None,
) -> dict[str, Any]:
    """EntityCard — never a merged profile: roles are the stored, sourced ones only."""
    if entity_id not in cache:
        cache[entity_id] = c.execute(
            "SELECT id, kind, name_en, name_zh, profile, status FROM entities WHERE id = %s",
            (entity_id,),
        ).fetchone()
    entity = cache[entity_id]
    if entity is None:
        return _unresolved_card(None, context_note)
    profile = entity["profile"] or {}
    roles = []
    for role in profile.get("roles") or []:
        if not isinstance(role, dict):
            continue
        as_of = role.get("as_of")
        if isinstance(as_of, datetime):
            as_of = iso(as_of)
        roles.append({
            "role": role.get("role") or "",
            "org": role.get("org") if isinstance(role.get("org"), str) else None,
            "as_of": as_of if isinstance(as_of, str) else None,
            "source_url": role.get("source_url") if isinstance(role.get("source_url"), str) else None,
        })
    background = profile.get("background") if entity["status"] in ("auto", "approved") else None
    fields = ("text_en", "source_title", "source_url", "source_lang", "summarized_by")
    raw_background = background
    background = ({k: background[k] for k in fields} if isinstance(background, dict)
                  and all(isinstance(background.get(k), str) for k in fields) else None)
    if background:
        background["text_en"] = english_only(background["text_en"])
        # D-031: the sources the intro was written from (older Wikipedia-only backgrounds: that one page).
        sources = [{"title": str(s["title"]), "url": str(s["url"])}
                   for s in (raw_background.get("sources") or [])
                   if isinstance(s, dict) and isinstance(s.get("title"), str)
                   and isinstance(s.get("url"), str) and s["url"].startswith(("https://", "http://"))][:3]
        background["sources"] = sources or [{"title": background["source_title"], "url": background["source_url"]}]
    return {
        "background": background,
        "id": entity["id"], "kind": entity["kind"],
        "name_en": entity["name_en"], "name_zh": clean_name_zh(entity["name_zh"]),
        # D-034: how to say the stored Chinese name, so the card teaches the pronunciation too.
        "name_pinyin": name_pinyin(entity["name_zh"], entity["kind"]),
        "context_note": context_note, "roles": roles, "status": entity["status"],
    }


def _entity_card(
    c: psycopg.Connection, cache: dict[str, dict[str, Any] | None], row: dict[str, Any], *,
    kind_hint: str | None = None,
) -> dict[str, Any]:
    """EntityCard for an ``article_entities`` mention (unresolved ones carry ``id: null``).

    ``kind_hint`` is the annotation row's own kind: an unresolved mention has no stored kind, and
    D-034's pinyin needs one to know whether to split the name surname-first.
    """
    if row["entity_id"] is None:
        kind = kind_hint or "unknown"
        return _unresolved_card(row["surface"], row["context_note"], kind=kind,
                                name_pinyin=name_pinyin(row["surface"], kind))
    return _card_from_entity(c, cache, row["entity_id"], row["context_note"])


def _entities(c: psycopg.Connection, revision_id: str) -> list[dict[str, Any]]:
    rows = c.execute(
        """
        SELECT ae.surface, ae.role, ae.context_note, ae.entity_id,
               ae.id AS ae_id, ae.confidence
          FROM article_entities ae
         WHERE ae.revision_id = %s
         ORDER BY CASE ae.role WHEN 'author' THEN 0 WHEN 'subject' THEN 1
                               WHEN 'quoted' THEN 2 ELSE 3 END,
                  ae.confidence DESC NULLS LAST, ae.surface, ae.id
        """,
        (revision_id,),
    ).fetchall()
    cache: dict[str, dict[str, Any] | None] = {}
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        key = row["entity_id"] or f"surface:{row['role']}:{row['surface']}"
        if key in seen:
            continue
        seen.add(key)
        cards.append(_entity_card(c, cache, row))
        if len(cards) >= MAX_ENTITIES:
            break
    return cards


def _run_info(c: psycopg.Connection, run_id: str | None, *, stage: str,
              fallback_at: datetime | None) -> dict[str, Any] | None:
    """RunInfo with requested/resolved model **verbatim** (PROV-01/02): a null stays null."""
    if run_id is None:
        return None
    row = c.execute(
        "SELECT stage, provider, requested_model, resolved_model, started_at, completed_at, prompt_id "
        "FROM processing_runs WHERE id = %s",
        (run_id,),
    ).fetchone()
    if row is None:  # FK makes this unreachable; never invent provenance, say "unknown"
        return {"stage": stage, "provider": "unknown", "requested_model": "unknown",
                "resolved_model": None, "started_at": iso(fallback_at), "completed_at": None,
                "prompt_id": None}
    return {
        "stage": row["stage"], "provider": row["provider"],
        "requested_model": row["requested_model"], "resolved_model": row["resolved_model"],
        "started_at": iso(row["started_at"]), "completed_at": iso(row["completed_at"]),
        "prompt_id": row["prompt_id"],
    }


def _run_models(c: psycopg.Connection, run_id: str | None) -> set[str]:
    if run_id is None:
        return set()
    row = c.execute(
        "SELECT requested_model, resolved_model FROM processing_runs WHERE id = %s", (run_id,)
    ).fetchone()
    if row is None:
        return set()
    return {m for m in (row["requested_model"], row["resolved_model"]) if m}


def _review_info(
    c: psycopg.Connection, target_type: str, target_id: str, author_models: set[str]
) -> dict[str, Any] | None:
    """ReviewInfo for the review that approved *this exact artifact version* (VER-06).

    ``independent`` is AND-ed with "reviewer model differs from the authoring model": a same-model
    review must disclose the lack of cross-model independence even if the row says otherwise
    (PROV-02, AC-07).
    """
    row = c.execute(
        """
        SELECT result, reviewer_kind, reviewer, independent, scope, findings, created_at
          FROM review_versions
         WHERE target_type = %s AND target_id = %s
         ORDER BY created_at DESC, id DESC LIMIT 1
        """,
        (target_type, target_id),
    ).fetchone()
    if row is None or row["result"] not in gate.review_pass_results():
        # No current passing review for this exact version → no verified claim to display (VER-05).
        return None
    findings = row["findings"] or []
    minor = sum(1 for f in findings if isinstance(f, dict) and f.get("severity") == "minor")
    independent = bool(row["independent"]) and row["reviewer"] not in author_models
    return {
        "result": row["result"], "reviewer_kind": row["reviewer_kind"], "reviewer": row["reviewer"],
        "independent": independent, "scope": row["scope"],
        "completed_at": iso(row["created_at"]), "minor_findings": minor,
    }


def _corrections(c: psycopg.Connection, article_id: str) -> list[dict[str, Any]]:
    rows = c.execute(
        """
        SELECT public_note, COALESCE(resolved_at, created_at) AS at
          FROM corrections
         WHERE target_type = 'article' AND target_id = %s AND status = 'fixed'
           AND public_note IS NOT NULL AND public_note <> ''
         ORDER BY created_at ASC
        """,
        (article_id,),
    ).fetchall()
    return [{"public_note": r["public_note"], "at": iso(r["at"])} for r in rows]


def _classification_fields(c: psycopg.Connection, classification_id: str | None) -> dict[str, Any]:
    empty = {"forms": [], "section": None, "topics": [], "section_is_override": False}
    if classification_id is None:
        return empty
    row = c.execute(
        "SELECT forms, section, topics, override FROM classifications WHERE id = %s",
        (classification_id,),
    ).fetchone()
    if row is None:
        return empty
    fields = {"forms": list(row["forms"] or []), "section": row["section"],
              "topics": list(row["topics"] or []), "section_is_override": False}
    override = row.get("override") or {}
    if isinstance(override, dict):  # editor override wins over the model verdict
        for key in ("forms", "section", "topics"):
            if key in override:
                value = override[key]
                if key == "section":
                    if isinstance(value, str) and value:
                        fields["section"] = value
                        fields["section_is_override"] = True  # CLS-01: an editorial choice, not a model guess
                elif isinstance(value, list):
                    fields[key] = [v for v in value if isinstance(v, str)]
    return fields


def _lead_fields(c: psycopg.Connection, score_id: str | None, revision_id: str | None,
                 ) -> tuple[float | None, int | None]:
    """D-036 front-page lead inputs: screen v3's ``lead_appeal`` and the length of the source text."""
    appeal: float | None = None
    if score_id is not None:
        row = c.execute("SELECT dimensions->'lead_appeal' AS a FROM article_scores WHERE id = %s",
                        (score_id,)).fetchone()
        value = (row or {}).get("a")
        if isinstance(value, int | float) and not isinstance(value, bool):
            appeal = float(value)
    chars: int | None = None
    if revision_id is not None:
        row = c.execute("SELECT coalesce(sum(char_length(text)), 0) AS n FROM source_segments "
                        "WHERE revision_id = %s", (revision_id,)).fetchone()
        chars = int(row["n"]) if row else None
    return appeal, chars


def _score_fields(c: psycopg.Connection, score_id: str | None) -> tuple[float | None, str | None]:
    if score_id is None:
        return None, None
    row = c.execute("SELECT score, rationale FROM article_scores WHERE id = %s", (score_id,)).fetchone()
    if row is None:
        return None, None
    why = row["rationale"] if row["score"] is not None and row["score"] >= _WHY_SELECTED_MIN_SCORE else None
    return row["score"], (why if isinstance(why, str) and why.strip() else None)


def story_card_view(doc: dict[str, Any]) -> dict[str, Any]:
    """Project a stored public_doc down to StoryCard fields (used for ``related``)."""
    return {key: doc[key] for key in STORY_CARD_KEYS if key in doc}


def _related(c: psycopg.Connection, article_id: str, section: str | None) -> list[dict[str, Any]]:
    """Up to 4 current StoryCards: same event cluster, or same section within 7 days."""
    rows = c.execute(
        """
        SELECT s.public_doc AS doc
          FROM publication_snapshots s
          JOIN articles a ON a.current_snapshot_id = s.id
         WHERE s.withdrawn_at IS NULL AND NOT a.suppressed AND a.id <> %s
           AND (EXISTS (
                  SELECT 1 FROM cluster_memberships m1
                    JOIN cluster_memberships m2 ON m2.cluster_id = m1.cluster_id
                   WHERE m1.article_id = %s AND m2.article_id = a.id
                     AND m1.relation <> 'excluded' AND m2.relation <> 'excluded')
                OR (%s::text IS NOT NULL AND s.public_doc->>'section' = %s::text
                    AND COALESCE(NULLIF(s.public_doc->>'published_at', '')::timestamptz,
                                 a.discovered_at) >= now() - make_interval(days => %s)))
         ORDER BY COALESCE(NULLIF(s.public_doc->>'published_at', '')::timestamptz, a.discovered_at) DESC,
                  s.id DESC
         LIMIT %s
        """,
        (article_id, article_id, section, section, RELATED_WINDOW_DAYS, MAX_RELATED),
    ).fetchall()
    return [story_card_view(r["doc"]) for r in rows if isinstance(r["doc"], dict)]


def _annotations(
    c: psycopg.Connection, *, revision_id: str, summary_id: str | None,
    claims: list[dict[str, Any]], translation_id: str | None,
    zh_by_id: dict[str, str], en_by_id: dict[str, str],
) -> list[dict[str, Any]]:
    """Valid annotation occurrences for the exact displayed artifacts only (ANN-02).

    Offsets are Unicode code points into the text that this document ships; mismatches are dropped.

    D-034 (owner): a tap must open something, so a row that would open an empty or hedged card is
    dropped here rather than shipped — this also repairs already-published articles on re-projection:

    * ``uncertain`` rows never reach a reader ("Sense uncertain in this context").
    * a glossary row survives only when its entry resolves **and** it has a sense or a note.
    * a person/organization row survives only when the card has a sourced background; the old
      "context note only" underline is gone, and only the **first** mention per entity per layer
      keeps even that underline.
    * a row with neither glossary nor entity needs a non-empty contextual note.
    """
    rows = c.execute(
        """
        SELECT id, artifact_type, artifact_id, segment_id, start_cp, end_cp, surface, kind,
               glossary_entry_id, sense_id, entity_id, contextual_note, uncertain, learning_only
          FROM annotation_occurrences
         WHERE revision_id = %s AND valid
         ORDER BY artifact_type, segment_id, start_cp, id
        """,
        (revision_id,),
    ).fetchall()

    # D-031: names most US readers already know (OpenAI, Anthropic…) are not underlined.
    well_known = {
        str(name) for r in c.execute(
            "SELECT surface, name_en FROM article_entities WHERE revision_id = %s AND well_known", (revision_id,),
        ).fetchall() for name in (r["surface"], r["name_en"]) if name
    }
    # Reading order, not id order: the document ships zh segments in ``zh_by_id`` insertion order
    # (segment ids are random suffixes, so sorting them is meaningless), then the aligned English
    # of the same segments, then the TL;DR claims by index.
    zh_order = {sid: pos for pos, sid in enumerate(zh_by_id)}
    en_order = {sid: pos for pos, sid in enumerate(en_by_id)}
    layer_rank = {"zh": 0, "en": 1, "summary": 2}

    def _reading_key(row: dict[str, Any]) -> tuple[int, int, int, str]:
        artifact = row["artifact_type"]
        if artifact == "summary":
            return (layer_rank["summary"], int(str(row["segment_id"])[1:] or 0),
                    int(row["start_cp"]), str(row["id"]))
        if artifact == "translation":
            return (layer_rank["en"], en_order.get(short_id(row["segment_id"]), 10_000),
                    int(row["start_cp"]), str(row["id"]))
        sid = short_id(row["segment_id"])
        if sid not in zh_order:
            sid = short_id(row["artifact_id"])
        return (layer_rank["zh"], zh_order.get(sid, 10_000), int(row["start_cp"]), str(row["id"]))

    entity_cache: dict[str, dict[str, Any] | None] = {}
    glossary_cache: dict[str, dict[str, Any] | None] = {}
    candidates: list[dict[str, Any]] = []
    for row in sorted(rows, key=_reading_key):
        if row["kind"] in ("person", "organization") and row["surface"] in well_known:
            continue
        if bool(row["uncertain"]):
            continue  # D-034: never ship a card that begins "we are not sure"
        kind_artifact = row["artifact_type"]
        if kind_artifact == "summary":
            if summary_id is None or row["artifact_id"] != summary_id:
                continue
            index = _claim_index(row["segment_id"])
            if index is None:
                # The builder may key a summary note by the evidence segment it cites (SUM-02);
                # attach it to the first claim that cites that segment, as the reader does.
                index = next((i for i, claim in enumerate(claims)
                              if row["segment_id"] in claim["segment_ids"]), None)
            if index is None or index >= len(claims):
                continue
            layer, segment_id, text = "summary", f"c{index}", claims[index]["text"]
        elif kind_artifact == "source_segment":
            segment_id = short_id(row["segment_id"])
            if segment_id not in zh_by_id:
                segment_id = short_id(row["artifact_id"])
            if segment_id not in zh_by_id:
                continue  # the segment it annotates is not in this document
            if row["artifact_id"] != revision_id and short_id(row["artifact_id"]) != segment_id:
                continue  # attached to a different artifact than the one displayed
            layer, text = "zh", zh_by_id[segment_id]
        elif kind_artifact == "translation":
            if translation_id is None or row["artifact_id"] != translation_id:
                continue
            segment_id = short_id(row["segment_id"])
            text = en_by_id.get(segment_id, "")
            if not text:
                continue  # its English text is not displayed
            layer = "en"
        else:
            continue

        start, end, surface = int(row["start_cp"]), int(row["end_cp"]), row["surface"]
        if not (0 <= start < end <= len(text)) or text[start:end] != surface:
            continue  # ANN-02: offsets do not match the shipped text
        note = row["contextual_note"]
        note = note.strip() if isinstance(note, str) and note.strip() else None
        entity = None
        if row["entity_id"]:
            entity_row = c.execute(
                "SELECT surface, context_note, entity_id FROM article_entities "
                "WHERE revision_id = %s AND entity_id = %s ORDER BY confidence DESC NULLS LAST LIMIT 1",
                (revision_id, row["entity_id"]),
            ).fetchone()
            if entity_row is not None:
                entity = _entity_card(c, entity_cache, entity_row, kind_hint=row["kind"])
            else:
                entity = _card_from_entity(c, entity_cache, row["entity_id"], None)
        elif row["kind"] in ("person", "organization"):
            # D-034: an underlined name with no profile is exactly the dead tap the owner complained
            # about — the name is not underlined at all, so no card lookup is needed for anything else.
            continue
        entry_id = row["glossary_entry_id"]
        if entry_id:
            if entry_id not in glossary_cache:
                glossary_cache[entry_id] = _glossary_api(c, entry_id)
            glossary = glossary_cache[entry_id]
        else:
            glossary = None
        if entry_id:
            has_sense = bool(row["sense_id"]) or bool((glossary or {}).get("senses"))
            if glossary is None or not (has_sense or note):
                continue  # D-034: a word with neither a sense nor a note opens nothing
        elif entity is None and not note:
            continue
        candidates.append({
            "row": row, "entity": entity, "note": note, "layer": layer,
            "value": {
                "id": row["id"], "sense_id": row["sense_id"], "segment_id": segment_id, "layer": layer,
                "start": start, "end": end, "surface": surface, "kind": row["kind"],
                "learning_only": bool(row["learning_only"]), "uncertain": False,
                "note": note, "glossary": glossary, "entity": entity,
            },
        })

    out: list[dict[str, Any]] = []
    named: set[str] = set()  # first mention per entity (per surface when unresolved) per layer
    for cand in candidates:
        row, entity = cand["row"], cand["entity"]
        if row["kind"] in ("person", "organization"):
            if not (entity or {}).get("background"):
                continue  # D-034: no sourced intro → no underline, no empty card
            if entity.get("kind") in ("person", "organization") and entity["kind"] != row["kind"]:
                # D-034: a mislinked mention (an app named "Agora" resolved to its developer's person
                # entity) would open somebody else's card — no underline beats the wrong one.
                continue
            key = f"{cand['layer']}|{row['entity_id'] or f'surface:{row['surface']}'}"

            if key in named:
                continue  # D-034: a name is underlined at its first appearance, not in every paragraph
            named.add(key)
        out.append(cand["value"])
    return out


# ─────────────── the document ───────────────

def _section_for_source(section: str | None, ctx: dict[str, Any], *, editorial: bool = False) -> str | None:
    """D-034: ``voices`` is reserved for personal blogs (``source_type = independent_blog``).

    When the *screener* filed a non-blog at voices, use the source's own ``section_hint``; if that
    hint is itself voices (or missing) fall back to ``industry_society``. Every other section — and
    a blog's own ``voices`` verdict — is the screener's and stays untouched. ``editorial`` (an
    override) is a human decision and is never moved: CLS-01 says the override wins.
    """
    if section != "voices" or editorial:
        return section
    if (ctx["source_type"] or "") == "independent_blog":
        return section
    hint = ctx.get("section_hint")
    return hint if isinstance(hint, str) and hint and hint != "voices" else "industry_society"


def byline(raw: str | None) -> str | None:
    """The author field as a name, or None: some feeds put a profile URL or an email address there."""
    name = (raw or "").strip()
    if not name or re.match(r"https?://", name, re.IGNORECASE) or re.search(r"\S+@\S+\.\S+", name) or len(name) > 80:
        return None
    return name


def build_public_doc(
    conn: psycopg.Connection, article_id: str, decision: gate.GateDecision
) -> dict[str, Any]:
    """Assemble ``{"doc": <ArticleView>, "search_text": <rights-safe text>}`` for one decision.

    Reads only through the ids the gate approved, so a document can never reference an artifact the
    gate did not pass. Runs inside the publisher's transaction (``conn`` is the caller's).
    """
    c = conn
    ctx = c.execute(_CTX_SQL, (decision.revision_id, article_id)).fetchone()
    if ctx is None:
        raise ValueError(f"cannot project article {article_id}: missing revision {decision.revision_id}")

    summary = None
    if decision.summary_id:
        summary = c.execute(
            "SELECT id, version, input_scope, title_en, data, run_id, created_at, status "
            "FROM summary_versions WHERE id = %s",
            (decision.summary_id,),
        ).fetchone()
    translation = None
    if decision.translation_id:
        translation = c.execute(
            "SELECT id, version, scope, segments, complete, status, run_id, created_at "
            "FROM translation_versions WHERE id = %s",
            (decision.translation_id,),
        ).fetchone()

    mode = decision.mode
    reason = decision.reason
    segments, zh_by_id, en_by_id = _reading_segments(
        c, ctx["revision_id"], mode, ctx["max_excerpt_chars"], translation,
        title=ctx["original_title"],
    )
    if mode == EXCERPT and not segments:
        # The source's excerpt budget did not fit any segment: fall back, don't ship an empty "excerpt".
        mode = SUMMARY_ONLY if summary is not None else LINK_ONLY
        reason = ("Summary only: the source's terms don't allow republishing the full text."
                  if mode == SUMMARY_ONLY else "No text was available to display.")

    shows_summary = summary is not None and mode != LINK_ONLY
    claims = _claims(summary) if shows_summary else []
    teaser = [claim["text"] for claim in claims[:MAX_TEASER]]
    tldr = _tldr(summary, claims) if shows_summary else None

    fields = _classification_fields(c, decision.classification_id)
    # D-034 (owner): Voices is *personal blogs* only. A newsroom or community post that reads like an
    # opinion piece is filed under its source's own section instead, so the shelf keeps its meaning.
    section = _section_for_source(fields["section"], ctx, editorial=fields["section_is_override"])
    score, why_selected = _score_fields(c, decision.score_id)
    lead_appeal, body_chars = _lead_fields(c, decision.score_id, decision.revision_id)
    screen_title = None
    if decision.classification_id:
        row = c.execute("SELECT evidence->>'title_en' AS t FROM classifications WHERE id = %s",
                        (decision.classification_id,)).fetchone()
        screen_title = (row or {}).get("t")
    # Link-only cards still get the screener's faithful English headline (a title is metadata, not body text).
    title_en = (summary["title_en"] if summary is not None and shows_summary else None) \
        or screen_title or ctx["original_title"]

    doc: dict[str, Any] = {
        "id": article_id,
        "title_en": title_en,
        "title_zh": ctx["original_title"] if (ctx["language"] or "").startswith("zh") else None,
        "source": _source_ref(ctx),
        "author": byline(ctx["author_name"]),
        "forms": fields["forms"],
        "section": section,
        "topics": fields["topics"],
        "published_at": iso(ctx["published_at"]),
        "discovered_at": iso(ctx["discovered_at"]),
        "is_archival": bool(ctx["is_archival"]),
        "teaser": teaser,
        "mode": mode,
        "original_url": ctx["canonical_url"],
        "why_selected": why_selected,
        "score": score,
        "lead_appeal": lead_appeal,
        "body_chars": body_chars,
        "dither_seed": dither_seed(article_id),
        "tldr": tldr,
        "reading": {"mode": mode, "reason": reason, "segments": segments},
        "annotations": _annotations(
            c, revision_id=ctx["revision_id"], summary_id=summary["id"] if shows_summary else None,
            claims=claims, translation_id=translation["id"] if translation is not None else None,
            zh_by_id=zh_by_id, en_by_id=en_by_id,
        ),
        "entities": _entities(c, ctx["revision_id"]),
        "provenance": _provenance(c, ctx, summary, translation, mode),
        "corrections": _corrections(c, article_id),
        "related": _related(c, article_id, section),  # the reader's section, after the D-034 voices rule
    }
    # D-033 extras (each null until its stage has run; see cain.publish.extras).
    english = " ".join(str(seg.get("en") or "") for seg in segments)
    doc.update(extras.voice_fields(c, ctx["revision_id"], english))
    doc["title_gloss"] = extras.title_gloss(c, ctx["revision_id"], doc["title_zh"])
    cards: dict[str, dict[str, Any] | None] = {}
    doc["author_profile"] = extras.author_profile(
        c, ctx["revision_id"], lambda entity_id, note: _card_from_entity(c, cards, entity_id, note))

    search_text = _search_text(doc, segments)
    doc = {key: doc[key] for key in _DOC_ORDER}
    return {"doc": doc, "search_text": search_text}


_DOC_ORDER: tuple[str, ...] = (
    "id", "title_en", "title_zh", "source", "author", "forms", "section", "topics", "published_at",
    "discovered_at", "is_archival", "teaser", "mode", "original_url", "why_selected", "score",
    "lead_appeal", "body_chars", "dither_seed", "tldr", "reading", "annotations", "entities", "provenance", "corrections",
    "related", "pull_quote", "author_role", "title_gloss", "author_profile",
)


def _provenance(
    c: psycopg.Connection, ctx: dict[str, Any], summary: dict[str, Any] | None,
    translation: dict[str, Any] | None, mode: str,
) -> dict[str, Any]:
    now_iso = iso(datetime.now(UTC))
    summary_prov = None
    if summary is not None and mode != LINK_ONLY:
        models = _run_models(c, summary["run_id"])
        summary_prov = {
            "version": summary["version"],
            "run": _run_info(c, summary["run_id"], stage="summarize", fallback_at=summary["created_at"]),
            "review": _review_info(c, "summary", summary["id"], models),
        }
    translation_prov = None
    if translation is not None and mode in (EXCERPT, FULL):
        models = _run_models(c, translation["run_id"])
        translation_prov = {
            "version": translation["version"],
            "source_revision": ctx["revision_ordinal"],
            "scope": translation["scope"],
            "run": _run_info(c, translation["run_id"], stage="translate",
                             fallback_at=translation["created_at"]),
            "review": _review_info(c, "translation", translation["id"], models),
            "status": translation["status"],
        }
    return {
        # PROV-03: distinct events, never collapsed into "now" to fake recency.
        "source_published_at": iso(ctx["published_at"]),
        "discovered_at": iso(ctx["discovered_at"]),
        "last_updated_at": now_iso,
        "summary": summary_prov,
        "translation": translation_prov,
    }


def _search_text(doc: dict[str, Any], segments: list[dict[str, Any]]) -> str:
    """Public, rights-safe text for search (AC-27): source/translation text only when it is displayed."""
    parts: list[str] = [doc["title_en"] or ""]
    if doc["title_zh"]:
        parts.append(doc["title_zh"])
    parts.extend(doc["teaser"])
    if doc["author"]:
        parts.append(doc["author"])
    if doc["source"]["name"]:
        parts.append(doc["source"]["name"])
    if doc["mode"] in (EXCERPT, FULL):
        for seg in segments:
            if seg.get("zh"):
                parts.append(seg["zh"])
            if seg.get("en"):
                parts.append(seg["en"])
    return " ".join(p for p in parts if p).strip()


# ─────────────── rights guard used by the tests ───────────────

def assert_no_forbidden(doc: dict[str, Any], revision: dict[str, Any]) -> None:
    """Fail if any source-segment text is present in a document that may not show source text.

    ``doc`` is a public_doc (or the wrapped ``{"doc": …}`` result). ``revision`` describes what was
    withheld: ``{"mode": <displayed mode>, "segments": [{"text": …}], "revision_id": …}`` — the
    segments list may be the raw ``source_segments`` rows. When ``segments`` is absent they are
    loaded from the database by ``revision_id``. Used with modes ``summary_only``/``link_only``
    (AC-20); with ``full``/``excerpt`` the text is *supposed* to be there, so it only checks the
    segments that rights excluded (those not listed under ``displayed_ids``).
    """
    payload = doc["doc"] if isinstance(doc, dict) and isinstance(doc.get("doc"), dict) else doc
    mode = payload.get("mode") if isinstance(payload, dict) else None
    if isinstance(revision, dict):
        mode = revision.get("mode") or mode
        segments = revision.get("segments")
        if segments is None:
            from cain import db  # local import: the helper is also used with a fake revision dict

            with db.conn() as c:
                segments = c.execute(
                    "SELECT id, text FROM source_segments WHERE revision_id = %s ORDER BY ordinal",
                    (revision.get("revision_id"),),
                ).fetchall()
        displayed = revision.get("displayed_ids")
    else:  # bare mode string
        mode, segments, displayed = str(revision), None, None

    if mode in (FULL, EXCERPT) and displayed is None:
        return

    blob = json.dumps(payload, ensure_ascii=False)
    for seg in segments or []:
        text = seg["text"] if isinstance(seg, dict) else seg[1]
        seg_id = seg["id"] if isinstance(seg, dict) else seg[0]
        if displayed is not None and (seg_id in displayed or short_id(str(seg_id)) in displayed):
            continue
        if text and len(text) >= _FORBIDDEN_MIN_LEN and text in blob:
            raise AssertionError(
                f"rights leak: source segment text appears in a {mode} document: {text[:40]!r}…"
            )

    reading = (payload.get("reading") or {}) if isinstance(payload, dict) else {}
    shipped = reading.get("segments") or []
    if mode in (LINK_ONLY, SUMMARY_ONLY) and shipped:
        raise AssertionError(f"rights leak: {mode} document carries {len(shipped)} reading segments")
    if mode == EXCERPT:
        limit = revision.get("max_excerpt_chars") if isinstance(revision, dict) else None
        if limit is not None:
            used = sum(len(seg.get("zh") or "") for seg in shipped if isinstance(seg, dict))
            assert used <= int(limit), f"excerpt of {used} chars exceeds the source budget {limit}"
