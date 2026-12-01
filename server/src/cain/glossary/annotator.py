"""Occurrence builder for glossary annotations (ANN-01/02/07/08, VOC-05/06 data side).

Three layers of anchors are produced, all of them **validated against the exact target text**
before anything is returned (ANN-02):

* ``source_segment`` — the Chinese segment the reader sees. Candidates come from
  :func:`cain.glossary.lookup.find_in_text` (leftmost-longest, so overlapping forms such as
  大语言模型 vs 语言模型 are already deconflicted in favour of the longest meaningful expression,
  ANN-08). Only the *first* occurrence of an entry is annotated in normal mode (ANN-01); later
  occurrences, and entries the reader did not get a card for, become ``learning_only`` rows that
  the "Mandarin highlights" toggle reveals (VOC-05/06).
* ``translation`` — the aligned English text of that segment. Anchoring is a *search for a
  dictionary gloss*, never a guessed word-for-word mapping (ANN-02): when no sense gloss appears
  in the English text, no row is produced.
* ``summary`` — person/organization names inside the English TL;DR claims. Exact substring
  matches only.

Model output is untrusted: an unknown ``glossary_entry_id``, a surface that is not in the text or
a sense that belongs to another entry is **dropped, never repaired** (ANN-07). Offsets are Python
``str`` indices = Unicode code points (§6), so astral characters (𠮷, emoji) cannot split a surface
into a broken span.
"""
from __future__ import annotations

import contextlib
import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from cain import db
from cain.glossary import lookup

__all__ = [
    "DEFAULT_MAX_LEARNING",
    "DEFAULT_MAX_NORMAL",
    "MAX_OCCURRENCES_PER_ENTRY",
    "candidates",
    "deconflict",
    "density_cap",
    "entry_info",
    "occurrence",
    "segment_texts",
    "select",
    "summary_layer",
    "terms_prompt",
    "translation_layer",
]

#: ANN-08: a typical article gets ~10 contextual annotations, +1 per 1500 chars, never more than 16.
DEFAULT_MAX_NORMAL = 10
MAX_NORMAL_CAP = 16
DENSITY_STEP_CHARS = 1500
#: VOC-05/06: learning mode may show more, but the payload stays bounded.
DEFAULT_MAX_LEARNING = 40
MAX_OCCURRENCES_PER_ENTRY = 3

#: annotation_occurrences.kind for each glossary category (spec §9 categories). D-033's four reader
#: shelves (technical/industry/policy/culture) map too, so a recategorised word keeps its old underline kind.
KIND_BY_CATEGORY = {
    "technical": "term",
    "vocab": "vocab",
    "cultural": "cultural",
    "culture": "cultural",
    "industry": "term",
    "policy": "term",
    "idiom": "cultural",
    "contested": "contested",
}
TERM_KINDS = ("term", "vocab", "cultural", "contested")

_GLOSS_SPLIT = re.compile(r"[;,()/()\[\]]|\s[–—]\s")
_HEADWORD_EXTRAS = re.compile(r"\((?:lit\.|literally)[^)]*\)", re.IGNORECASE)
_ACRONYM_RE = re.compile(r"[A-Z]{2,6}")


# --------------------------------------------------------------------------- loading


@contextlib.contextmanager
def _read(conn: Any = None):
    """The caller's connection when given (the stage writes inside one transaction), else a reader."""
    if conn is not None:
        yield conn
    else:
        with db.conn() as c:
            yield c


def segment_texts(revision_id: str, *, conn: Any = None) -> dict[str, str]:
    """{segment_id: text} for every non-code segment of the revision (ANN-03: no code anchors)."""
    with _read(conn) as c:
        rows = c.execute(
            "SELECT id, text FROM source_segments WHERE revision_id = %s AND kind <> 'code'",
            (revision_id,),
        ).fetchall()
        return {r["id"]: r["text"] or "" for r in rows}


def entry_info(entry_ids: Iterable[str], *, conn: Any = None) -> dict[str, dict[str, Any]]:
    """{entry_id: {simplified, traditional, category, status, senses:[{id,ordinal,english,note}]}}."""
    ids = [i for i in dict.fromkeys(entry_ids) if i]
    if not ids:
        return {}
    with _read(conn) as c:
        rows = c.execute(
            "SELECT id, simplified, traditional, category, status FROM glossary_entries "
            "WHERE id = ANY(%s)",
            (ids,),
        ).fetchall()
        out = {r["id"]: {**dict(r), "senses": []} for r in rows}
        senses = c.execute(
            "SELECT id, entry_id, ordinal, english, note FROM glossary_senses "
            "WHERE entry_id = ANY(%s) ORDER BY entry_id, ordinal ASC",
            (ids,),
        ).fetchall()
    for s in senses:
        if s["entry_id"] in out:
            out[s["entry_id"]]["senses"].append(dict(s))
    return out


def candidates(revision_id: str, *, conn: Any = None,
               per_entry: int = MAX_OCCURRENCES_PER_ENTRY) -> list[dict[str, Any]]:
    """Every glossary form found in the revision's Chinese text, capped per entry.

    Returns ``{entry_id, surface, segment_id, start, end, ordinal, simplified, category, revision_id}``
    in reading order; ``ordinal`` is the 0-based occurrence index of that entry (0 = first, the only
    one normal mode annotates). Code blocks are never annotated (ANN-03).
    """
    with _read(conn) as c:
        found = _scan(c, revision_id, per_entry)
        info = entry_info([x["entry_id"] for x in found], conn=c)
    for cand in found:
        e = info.get(cand["entry_id"]) or {}
        cand["simplified"] = e.get("simplified")
        cand["category"] = e.get("category")
    return found


def _scan(conn: Any, revision_id: str, per_entry: int) -> list[dict[str, Any]]:
    segs = conn.execute(
        "SELECT id, text FROM source_segments WHERE revision_id = %s AND kind <> 'code' "
        "ORDER BY ordinal ASC",
        (revision_id,),
    ).fetchall()
    found: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for seg in segs:
        text = seg["text"] or ""
        for start, end, entry_id in lookup.find_in_text(text):
            n = counts.get(entry_id, 0)
            if n >= per_entry:
                continue
            counts[entry_id] = n + 1
            found.append({
                "entry_id": entry_id,
                "surface": text[start:end],
                "segment_id": seg["id"],
                "revision_id": revision_id,
                "start": start,
                "end": end,
                "ordinal": n,
            })
    return found


def terms_prompt(cands: Sequence[Mapping[str, Any]], info: Mapping[str, Mapping[str, Any]]) -> str:
    """Candidate list for the model: ``gls_x 推理: [sns_a] inference / [sns_b] reasoning``."""
    lines: list[str] = []
    for entry_id in dict.fromkeys(c["entry_id"] for c in cands):
        e = info.get(entry_id) or {}
        senses = " / ".join(f"[{s['id']}] {s['english']}" for s in e.get("senses", []))
        lines.append(f"{entry_id} {e.get('simplified', '')}: {senses}".rstrip())
    return "\n".join(lines)


def density_cap(text_chars: int, *, base: int = DEFAULT_MAX_NORMAL, step: int = DENSITY_STEP_CHARS,
                cap: int = MAX_NORMAL_CAP) -> int:
    """ANN-08: normal-mode density, scaled for length, with a generous ceiling."""
    if step <= 0:
        return max(0, min(cap, int(base)))
    extra = max(0, int(text_chars)) // step
    return max(0, min(cap, int(base) + extra))


# --------------------------------------------------------------------------- occurrence rows


def occurrence(*, revision_id: str, artifact_type: str, artifact_id: str, segment_id: str, text: str,
               start: int, end: int, surface: str, kind: str, glossary_entry_id: str | None = None,
               sense_id: str | None = None, entity_id: str | None = None,
               contextual_note: str | None = None, uncertain: bool = False,
               learning_only: bool = False) -> dict[str, Any] | None:
    """Build one validated ``annotation_occurrences`` payload; None when the anchor is not exact.

    ``text[start:end] == surface`` is checked on Python ``str`` (code points, §6); an anchor that
    does not slice exactly is dropped rather than clipped (ANN-02).
    """
    if not surface or text is None:
        return None
    if not (0 <= start < end <= len(text)):
        return None
    if text[start:end] != surface:
        return None
    return {
        "revision_id": revision_id,
        "artifact_type": artifact_type,
        "artifact_id": artifact_id,
        "segment_id": segment_id,
        "start_cp": int(start),
        "end_cp": int(end),
        "surface": surface,
        "surface_hash": hashlib.sha256(surface.encode("utf-8")).hexdigest(),
        "kind": kind,
        "glossary_entry_id": glossary_entry_id,
        "sense_id": sense_id,
        "entity_id": entity_id,
        "contextual_note": contextual_note,
        "uncertain": bool(uncertain),
        "learning_only": bool(learning_only),
    }


def _pick_get(pick: Any, key: str) -> Any:
    if isinstance(pick, Mapping):
        return pick.get(key)
    return getattr(pick, key, None)


def _first_sense(info: Mapping[str, Any]) -> str | None:
    senses = info.get("senses") or []
    return senses[0]["id"] if senses else None


def _valid_sense(sense_id: Any, info: Mapping[str, Any]) -> str | None:
    """The chosen sense when it really belongs to this entry, else the entry's first sense (AC-16)."""
    known = {s["id"] for s in (info.get("senses") or [])}
    if isinstance(sense_id, str) and sense_id in known:
        return sense_id
    return _first_sense(info)


def _term_kind(pick_kind: Any, info: Mapping[str, Any]) -> str:
    if isinstance(pick_kind, str) and pick_kind in TERM_KINDS:
        return pick_kind
    return KIND_BY_CATEGORY.get(str(info.get("category") or ""), "term")


def deconflict(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Drop overlapping spans in the same artifact/segment: longest wins, earliest on ties (ANN-08)."""
    ranked = sorted(
        rows,
        key=lambda r: (
            str(r.get("artifact_type", "")),
            str(r.get("segment_id", "")),
            -(int(r["end_cp"]) - int(r["start_cp"])),  # longest meaningful expression first
            int(r["start_cp"]),  # earliest on a tie
            bool(r.get("learning_only")),  # a context card beats a highlight
        ),
    )
    taken: dict[tuple[str, str], list[tuple[int, int]]] = {}
    out: list[dict[str, Any]] = []
    for row in ranked:
        key = (str(row.get("artifact_type", "")), str(row.get("segment_id", "")))
        start, end = int(row["start_cp"]), int(row["end_cp"])
        if any(start < e and s < end for s, e in taken.get(key, [])):
            continue
        taken.setdefault(key, []).append((start, end))
        out.append(dict(row))
    out.sort(key=lambda r: (str(r.get("artifact_type", "")), str(r.get("segment_id", "")),
                            int(r["start_cp"]), int(r["end_cp"])))
    return out


# --------------------------------------------------------------------------- selection


def select(cands: Sequence[Mapping[str, Any]], picks: Sequence[Any], max_normal: int | None = None, *,
           conn: Any = None, info: Mapping[str, Mapping[str, Any]] | None = None,
           texts: Mapping[str, str] | None = None, learning_ids: Iterable[str] = (),
           max_learning: int = DEFAULT_MAX_LEARNING) -> list[dict[str, Any]]:
    """Turn candidates + model picks into validated ``source_segment`` occurrence rows.

    Normal mode: picks that reference a candidate entry, first occurrence only, capped at
    ``max_normal`` (ANN-01/08). Learning mode: every remaining candidate occurrence (including the
    reader's ``learning_term_ids``), capped at ``max_learning``, flagged ``learning_only``
    (VOC-05/06). Anything the model invented — unknown entry, surface absent from the text — is
    dropped (ANN-07).
    """
    if not cands:
        return []
    revision_id = str(cands[0].get("revision_id") or "")
    if texts is None or info is None:
        with _read(conn) as c:
            texts = segment_texts(revision_id, conn=c) if texts is None else texts
            info = entry_info([x["entry_id"] for x in cands], conn=c) if info is None else info
    info = info or {}
    texts = texts or {}

    by_entry: dict[str, list[Mapping[str, Any]]] = {}
    for cand in cands:
        by_entry.setdefault(str(cand["entry_id"]), []).append(cand)

    limit = DEFAULT_MAX_NORMAL if max_normal is None else int(max_normal)
    normal: list[dict[str, Any]] = []
    used: set[str] = set()
    for pick in picks or []:
        entry_id = _pick_get(pick, "glossary_entry_id")
        entry_id = str(entry_id) if entry_id else None
        if not entry_id or entry_id not in by_entry:
            continue  # ANN-07: a term the text never contained
        if entry_id in used:
            continue  # ANN-01: one card per term
        matches = by_entry[entry_id]
        surfaces = {str(m["surface"]) for m in matches}
        einfo = info.get(entry_id) or {}
        # The model may echo the headword instead of the exact form in the text (simplified vs
        # traditional); either way we annotate the surface that is really there.
        forms = surfaces | {str(einfo.get("simplified") or ""), str(einfo.get("traditional") or "")}
        surface = _pick_get(pick, "surface")
        if isinstance(surface, str) and surface.strip() and surface.strip() not in forms:
            continue  # ANN-07: the model's surface is not what appears in the text
        cand = matches[0]  # first meaningful occurrence (ANN-01)
        note = _pick_get(pick, "contextual_note")
        row = occurrence(
            revision_id=revision_id, artifact_type="source_segment", artifact_id=revision_id,
            segment_id=str(cand["segment_id"]), text=texts.get(str(cand["segment_id"]), ""),
            start=int(cand["start"]), end=int(cand["end"]), surface=str(cand["surface"]),
            kind=_term_kind(_pick_get(pick, "kind"), einfo),
            glossary_entry_id=entry_id, sense_id=_valid_sense(_pick_get(pick, "sense_id"), einfo),
            contextual_note=(note or "").strip() or None,
            uncertain=bool(_pick_get(pick, "uncertain")), learning_only=False,
        )
        if row is None:
            continue
        normal.append(row)
        used.add(entry_id)
        if len(normal) >= limit:
            break

    learning: list[dict[str, Any]] = []
    normal_spans = {(r["segment_id"], r["start_cp"], r["end_cp"]) for r in normal}
    order = list(dict.fromkeys([str(x["entry_id"]) for x in cands] + [str(i) for i in learning_ids if i]))
    for entry_id in order:
        for cand in by_entry.get(entry_id, []):
            if (str(cand["segment_id"]), int(cand["start"]), int(cand["end"])) in normal_spans:
                continue  # already a context card
            if not str(cand["surface"]):
                continue
            einfo = info.get(entry_id) or {}
            row = occurrence(
                revision_id=revision_id, artifact_type="source_segment", artifact_id=revision_id,
                segment_id=str(cand["segment_id"]), text=texts.get(str(cand["segment_id"]), ""),
                start=int(cand["start"]), end=int(cand["end"]), surface=str(cand["surface"]),
                kind=KIND_BY_CATEGORY.get(str(einfo.get("category") or ""), "term"),
                glossary_entry_id=entry_id, sense_id=_first_sense(einfo), learning_only=True,
            )
            if row is not None:
                learning.append(row)
            if len(learning) >= max_learning:
                break
        if len(learning) >= max_learning:
            break

    return deconflict([*normal, *learning])


# --------------------------------------------------------------------------- translation layer


def _source_index(translation: Mapping[str, Any]) -> dict[str, tuple[str, str]]:
    """short source-segment id → (segment id as stored in the translation, english text).

    Mirrors :func:`cain.publish.projection._translation_map`: a translated segment that covers
    several source segments is displayed on the **first** one, so that is the id we anchor to.
    """
    out: dict[str, tuple[str, str]] = {}
    for seg in translation.get("segments") or []:
        if not isinstance(seg, Mapping):
            continue
        ids = [i for i in (seg.get("source_segment_ids") or []) if isinstance(i, str)]
        if not ids and isinstance(seg.get("id"), str):
            ids = [seg["id"]]
        text = seg.get("text") if isinstance(seg.get("text"), str) else ""
        for pos, raw in enumerate(ids):
            short = raw.rsplit(":", 1)[-1]
            if short and short not in out:
                # the translated text is displayed on the first source segment it covers
                out[short] = (raw, text if pos == 0 else "")
    return out


def _gloss_phrases(english: str) -> list[str]:
    """Dictionary glosses worth searching for, longest-first, from a sense's English field.

    Parentheses, semicolons and commas split a dictionary line into usable glosses; bare acronyms
    (``LLM``, ``AI``) are skipped, because underlining them is exactly what ANN-01 forbids.
    """
    cleaned = _HEADWORD_EXTRAS.sub(" ", english or "")
    phrases: list[str] = []
    for part in _GLOSS_SPLIT.split(cleaned):
        p = part.strip(" .:：;,").strip()
        if len(p) < 3 or len(p.split()) > 6 or _ACRONYM_RE.fullmatch(p):
            continue
        phrases.append(p)
    phrases.sort(key=len, reverse=True)
    return list(dict.fromkeys(phrases))


def translation_layer(normals: Sequence[Mapping[str, Any]], translation: Mapping[str, Any] | None,
                      info: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Anchor normal-mode Chinese terms in the aligned English text, gloss by gloss (ANN-02).

    A row is created only when a sense's English gloss literally appears in that translated segment
    (word-bounded, case-insensitive). No hit → no row: we never assert where the translator put a
    word we cannot find.
    """
    if not translation or not normals:
        return []
    trn_id = translation.get("id")
    if not trn_id:
        return []
    index = _source_index(translation)
    revision_id = str(normals[0].get("revision_id") or "")
    rows: list[dict[str, Any]] = []
    for row in normals:
        if row.get("learning_only") or row.get("artifact_type") != "source_segment":
            continue
        short = str(row.get("segment_id", "")).rsplit(":", 1)[-1]
        hit = index.get(short)
        if not hit:
            continue
        stored_id, text = hit
        if not text:
            continue
        einfo = (info or {}).get(str(row.get("glossary_entry_id") or "")) or {}
        chosen = row.get("sense_id")
        senses = list(einfo.get("senses") or [])
        senses.sort(key=lambda s: 0 if s.get("id") == chosen else 1)
        phrases: list[str] = []
        for sense in senses:
            phrases.extend(_gloss_phrases(str(sense.get("english") or "")))
        match: re.Match[str] | None = None
        for phrase in phrases:
            try:
                pattern = re.compile(rf"(?<!\w){re.escape(phrase)}(?!\w)", re.IGNORECASE | re.UNICODE)
            except re.error:  # pragma: no cover - escaped literal cannot fail, keep the guard honest
                continue
            match = pattern.search(text)
            if match:
                break
        if match is None:
            continue  # no guessing (ANN-02/TRN-02)
        surface = text[match.start():match.end()]
        out = occurrence(
            revision_id=revision_id, artifact_type="translation", artifact_id=str(trn_id),
            segment_id=stored_id, text=text, start=match.start(), end=match.end(), surface=surface,
            kind=str(row.get("kind") or "term"),
            glossary_entry_id=row.get("glossary_entry_id"), sense_id=row.get("sense_id"),
            contextual_note=row.get("contextual_note"), uncertain=bool(row.get("uncertain")),
            learning_only=False,
        )
        if out is not None:
            rows.append(out)
    return deconflict(rows)


# --------------------------------------------------------------------------- summary layer


def summary_layer(summary_id: str, claims: Sequence[Mapping[str, Any]],
                  targets: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Person/organization mentions inside the English TL;DR claims (ENT-03/ANN-02, data level).

    ``targets`` rows are ``{surfaces:[…], kind, entity_id, contextual_note, uncertain}``. Only exact
    substring matches count; one annotation per claim per target, keyed ``segment_id='c{index}'``
    the way the public document addresses claims (ARCHITECTURE §8).
    """
    if not summary_id or not claims:
        return []
    rows: list[dict[str, Any]] = []
    for target in targets or []:
        surfaces = [s for s in (target.get("surfaces") or []) if isinstance(s, str) and s.strip()]
        surfaces.sort(key=len, reverse=True)
        for index, claim in enumerate(claims):
            text = claim.get("text") if isinstance(claim, Mapping) else None
            if not isinstance(text, str) or not text:
                continue
            for surface in surfaces:
                pos = text.find(surface)
                if pos < 0:
                    continue
                out = occurrence(
                    revision_id=str(target.get("revision_id") or ""), artifact_type="summary",
                    artifact_id=str(summary_id), segment_id=f"c{index}", text=text, start=pos,
                    end=pos + len(surface), surface=surface,
                    kind=str(target.get("kind") or "person"), entity_id=target.get("entity_id"),
                    contextual_note=target.get("contextual_note"),
                    uncertain=bool(target.get("uncertain")), learning_only=False,
                )
                if out is not None:
                    rows.append(out)
                break  # one anchor per claim per name, longest spelling first
    return deconflict(rows)
