"""``translate``: rights-gated, chunked, segment-aligned translation (TRN-01..07, AC-06/07).

Only content the source rights actually permit may be machine-translated, and that is enforced
*here*, server-side, before any model call: a ``summary_only``/``link_only`` revision or a source
with ``allow_model_processing = false`` raises :class:`~cain.jobs.runner.RightsDenied` (error class
``rights`` — the job dies, never retried) and stores nothing (RIGHTS-02, AC-20). With ``excerpt``
rights we translate exactly the segments the reading mode would display — the leading segments
whose combined Chinese length fits ``sources.max_excerpt_chars`` — and record ``scope = 'excerpt'``
so the gate can never mistake an excerpt for a full translation (VER-05).

Long articles are translated in bounded chunks of *consecutive* segments (TRN-07) that share
context: every chunk after the first sees the previous chunk's last translated segments under
"Context (already translated, do not repeat)". Never one unbounded request, and never a silent
drop — a segment that went in must come back exactly once.

Post-validation before storage:

* every in-scope, non-code segment id is claimed by exactly one translated segment (merges are
  allowed and recorded); invented or double-claimed ids mean the alignment is a guess →
  ``TransientError`` so the queue retries and nothing is stored;
* missing or empty coverage is not a crash and not a success: the version is stored
  ``complete = false`` with a warning naming the segment (TRN-01/TRN-07 — truncation is a failure
  state the publish gate can see);
* ``code`` segments never reach a model: they are copied verbatim as their own translated segment
  and re-checked byte-for-byte (TRN-03);
* every ASCII number sequence in a source segment must survive into its translation, otherwise a
  warning is attached (VER-01 numbers/units, independently backed up by the reviewer role);
* approved glossary entries found in the text become terminology hints in the system prompt
  (TRN-04), first sense per entry, capped.

The result is a new ``translation_versions`` row with ``version = max + 1`` — an existing version is
never updated (TRN-05) — ``supersedes`` pointing at the previous one, the exact ``run_id`` of the
first chunk (later chunk runs link back to it via ``processing_runs.input_artifact_ids``, PROV-01)
and status ``pending_review``. ``review_translation`` is then enqueued **for that id only**
(AC-07: a review belongs to one version).
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, ids, log
from cain.config import pipeline_config
from cain.glossary import lookup as glossary_lookup
from cain.jobs import queue
from cain.jobs.runner import PermanentError, RightsDenied, TransientError, register
from cain.pipeline import article_text
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import TranslatedSegment, TranslationOutput
from cain.prompts import load, render
from cain.providers.router import config_hash, resource_for

logger = log.get("pipeline.translate")

__all__ = ["DEFAULT_CHUNK_CHARS", "handle", "plan_chunks"]

DEFAULT_CHUNK_CHARS = 3500  # TRN-07: bounded chunks with shared context
CONTEXT_TAIL = 2  # previous chunk's last N translated segments shown as context
MAX_GLOSSARY_HINTS = 30  # TRN-04: per-article terminology hints, capped
DEFAULT_MODEL_INPUT_CHARS = 24000
MAX_STORED_WARNINGS = 60
MAX_FEEDBACK = 5

_EXCERPT_MODES = ("excerpt", "full")
_NUMBER_RE = re.compile(r"\d[\d.,%]*")


# --------------------------------------------------------------------------- planning


def _ordinal(seg: dict[str, Any]) -> int:
    """Segment ordinal as shown in the prompt (``source_segments.ordinal``, else the ``sN`` id suffix)."""
    ordinal = seg.get("ordinal")
    if ordinal is not None:
        return int(ordinal)
    match = re.search(r":?s(\d+)$", str(seg.get("id") or ""))
    return int(match.group(1)) if match else 1


def seg_line(seg: dict[str, Any]) -> str:
    """The prompt line for a segment — also the chunk-cost metric (same text segments_block renders)."""
    return f"[s{_ordinal(seg)}] ({seg.get('kind') or 'p'}) {seg.get('text') or ''}"


def is_code(seg: dict[str, Any]) -> bool:
    return (seg.get("kind") or "p") == "code"


def plan_chunks(segments: list[dict[str, Any]], *, chunk_chars: int = DEFAULT_CHUNK_CHARS) -> list[list[dict[str, Any]]]:
    """Group *consecutive* segments into chunks of at most ``chunk_chars`` rendered chars (TRN-07).

    Order is preserved and nothing is dropped: one oversized segment becomes a chunk of its own
    rather than being silently truncated away.
    """
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    used = 0
    for seg in segments:
        cost = len(seg_line(seg)) + 1
        if current and used + cost > chunk_chars:
            chunks.append(current)
            current, used = [], 0
        current.append(seg)
        used += cost
    if current:
        chunks.append(current)
    return chunks


def _rights_gate(source: dict[str, Any], revision: dict[str, Any]) -> str:
    """Rights are checked before a single token is spent; ``rights`` errors are never retried (§2, AC-20)."""
    mode = revision["rights_mode"]
    if mode not in _EXCERPT_MODES:
        raise RightsDenied(f"translate refused: rights_mode {mode!r} permits no translated text")
    if not source["allow_model_processing"]:
        raise RightsDenied("translate refused: source does not allow model processing")
    return "excerpt" if mode == "excerpt" else "full"


def _scope_segments(ctx: dict[str, Any], scope: str) -> list[dict[str, Any]]:
    """Segments the reading mode would display (mirrors publish.projection._reading_segments)."""
    segments = ctx["segments"]
    if scope != "excerpt":
        return list(segments)
    limit = int(ctx["source"].get("max_excerpt_chars") or 0)
    if limit <= 0:
        return []
    picked: list[dict[str, Any]] = []
    used = 0
    for seg in segments:
        text = seg.get("text") or ""
        if used + len(text) > limit:
            break
        used += len(text)
        picked.append(seg)
    return picked


def _glossary_hints(texts: list[str]) -> str:
    """'算力 = compute; 推理 = inference' for approved entries found in the text (TRN-04, first sense)."""
    blob = "\n".join(t for t in texts if t)
    if not blob:
        return ""
    order: list[tuple[str, str]] = []  # (surface as written in the article, entry id)
    seen: set[str] = set()
    try:
        hits = glossary_lookup.find_in_text(blob)
    except Exception:  # a glossary hiccup must not block an authorized translation
        logger.warning("glossary hint scan failed", exc_info=True)
        return ""
    for start, end, entry_id in hits:
        if not entry_id or entry_id in seen:
            continue
        seen.add(entry_id)
        order.append((blob[start:end], entry_id))
        if len(order) >= MAX_GLOSSARY_HINTS:
            break
    if not order:
        return ""
    with db.conn() as c:
        rows = c.execute(
            "SELECT DISTINCT ON (entry_id) entry_id, english FROM glossary_senses "
            "WHERE entry_id = ANY(%s) ORDER BY entry_id, ordinal ASC",
            ([entry_id for _, entry_id in order],),
        ).fetchall()
    first_sense = {row["entry_id"]: row["english"] for row in rows}
    hints = [f"{surface} = {first_sense[entry_id]}" for surface, entry_id in order
             if (first_sense.get(entry_id) or "").strip()]
    return "; ".join(hints)


def _context_block(tail: list[tuple[list[str], str]]) -> str:
    lines = [f"- [{', '.join(sids)}] {text}" for sids, text in tail if sids and text]
    if not lines:
        return ""
    return "\n\nContext (already translated, do not repeat):\n" + "\n".join(lines)


def _feedback_block(feedback: list[str]) -> str:
    if not feedback:
        return ""
    return "\n\nReviewer feedback to address:\n" + "\n".join(f"- {f}" for f in feedback)


# --------------------------------------------------------------------------- validation


def _align(raw: list[TranslatedSegment], translatable: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Bind model output back onto the in-scope source segments, in source order.

    Returns ``(pieces, warnings)`` where a piece is ``{id, source_segment_ids, text}`` (full source
    ids, so the artifact is self-describing — TRN-03). Invented or double-claimed ids raise
    ``TransientError``; missing/empty coverage only warns (the caller decides ``complete``).
    """
    by_short = {article_text.short_id(seg["id"]): seg for seg in translatable}
    order = [article_text.short_id(seg["id"]) for seg in translatable]

    claimed: dict[str, TranslatedSegment] = {}
    problems: list[str] = []
    for seg in raw:
        for sid in (article_text.short_id(s) for s in seg.source_segment_ids):
            if sid not in by_short:
                problems.append(f"unknown source segment id {sid!r}")
            elif sid in claimed:
                problems.append(f"source segment {sid} claimed twice")
            else:
                claimed[sid] = seg
    if problems:
        raise TransientError(f"translate output has unusable segment mapping: {problems[0]} (of {len(problems)})")

    pieces: list[dict[str, Any]] = []
    warnings: list[str] = []
    emitted: set[int] = set()
    for sid in order:
        seg = claimed.get(sid)
        if seg is None:
            warnings.append(f"{sid} missing from translation")
            continue
        if id(seg) in emitted:
            continue  # one merged piece is emitted at its first covered source segment
        emitted.add(id(seg))
        covered = [s for s in order if claimed.get(s) is seg]
        if not (seg.text or "").strip():
            warnings.append(f"{','.join(covered)} returned empty text")
            continue
        pieces.append({
            "id": "",  # assigned after code segments are interleaved
            "short_ids": covered,
            "source_segment_ids": [by_short[s]["id"] for s in covered],
            "text": seg.text,
        })
    return pieces, warnings


def _interleave_code(pieces: list[dict[str, Any]], in_scope: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Insert verbatim code segments in ordinal order and number every translation id t1..tn (TRN-03)."""
    piece_at = {sid: piece for piece in pieces for sid in piece["short_ids"]}
    final: list[dict[str, Any]] = []
    seen: set[int] = set()
    for seg in in_scope:
        sid = article_text.short_id(seg["id"])
        if is_code(seg):
            final.append({"id": "", "short_ids": [sid], "source_segment_ids": [seg["id"]],
                          "text": seg.get("text") or ""})
            continue
        piece = piece_at.get(sid)
        if piece is None or id(piece) in seen:
            continue
        seen.add(id(piece))
        final.append(piece)
    for index, piece in enumerate(final, start=1):
        piece["id"] = f"t{index}"
    return final


def _check_code_verbatim(final: list[dict[str, Any]], in_scope: list[dict[str, Any]]) -> None:
    """Code segments must be byte-identical in the artifact; an altered block is retried, never stored."""
    source_text = {article_text.short_id(seg["id"]): seg.get("text") or ""
                   for seg in in_scope if is_code(seg)}
    for piece in final:
        for sid in piece["short_ids"]:
            if sid in source_text and piece["text"] != source_text[sid]:
                raise TransientError(f"code segment {sid} was altered in translation")


def _number_warnings(pieces: list[dict[str, Any]], in_scope: list[dict[str, Any]]) -> list[str]:
    """Every ASCII number in a source segment must appear in its translation (VER-01)."""
    source_text = {article_text.short_id(seg["id"]): seg.get("text") or "" for seg in in_scope}
    warnings: list[str] = []
    for piece in pieces:
        for sid in piece["short_ids"]:
            for number in _NUMBER_RE.findall(source_text.get(sid, "")):
                if number not in (piece["text"] or ""):
                    warnings.append(f"{sid}: number {number} missing from translation")
    return warnings


# --------------------------------------------------------------------------- next stage


def _enqueue_review(translation_id: str) -> None:
    prompt = load("review_translation")
    queue.enqueue(
        "review_translation", {"translation_id": translation_id},
        key=f"review_translation:{translation_id}:{config_hash('review_translation', prompt.id)}",
        resource=resource_for("review_translation"), priority=50,
    )


def _enqueue_annotate(article_id: str, revision_id: str) -> None:
    prompt = load("annotate")
    # The key carries the newest translation version: a re-translation must re-annotate and republish.
    with db.conn() as c:
        row = c.execute("SELECT id FROM translation_versions WHERE revision_id = %s ORDER BY version DESC LIMIT 1",
                        (revision_id,)).fetchone()
    trn = row["id"] if row else ""
    queue.enqueue("annotate", {"article_id": article_id, "revision_id": revision_id},
                  key=f"annotate:{article_id}:{revision_id}:{config_hash('annotate', prompt.id)}:{trn}",
                  resource=resource_for("annotate"), priority=50)


# --------------------------------------------------------------------------- handler


@register("translate")
def handle(job: queue.Job) -> dict:
    revision_id = job.payload.get("revision_id")
    if not revision_id:
        raise PermanentError("translate payload needs revision_id")
    ctx = article_text.load_revision(revision_id)
    article, source, revision = ctx["article"], ctx["source"], ctx["revision"]
    article_id = article["id"]

    if not bool((pipeline_config().get("stages") or {}).get("translate", True)):
        _enqueue_annotate(article_id, revision_id)
        return {"skipped": "stage_disabled"}

    scope = _rights_gate(source, revision)
    in_scope = _scope_segments(ctx, scope)
    if not in_scope:
        raise RightsDenied(
            "translate refused: no segment fits the source excerpt budget "
            f"(max_excerpt_chars={source.get('max_excerpt_chars')})"
        )

    translatable = [seg for seg in in_scope if not is_code(seg)]
    if not translatable:
        # Nothing but code inside the rights budget: no model call, no invented provenance.
        _enqueue_annotate(article_id, revision_id)
        logger.info("translate skipped: no prose inside the rights scope",
                    extra={"article_id": article_id, "scope": scope})
        return {"skipped": "nothing_to_translate", "scope": scope}

    feedback = [str(f) for f in (job.payload.get("feedback") or [])][:MAX_FEEDBACK]

    base_prompt = load("translate")
    hints = _glossary_hints([seg["text"] or "" for seg in translatable])
    prompt = dataclasses.replace(
        base_prompt,
        system=base_prompt.system.replace("{glossary_hints}", hints or "(none for this article)"),
    )

    cfg = pipeline_config().get("translate") or {}
    chunk_chars = int(cfg.get("chunk_chars", DEFAULT_CHUNK_CHARS))
    max_chars = int((pipeline_config().get("budget") or {}).get(
        "stage_max_input_chars", DEFAULT_MODEL_INPUT_CHARS))

    raw: list[TranslatedSegment] = []
    model_warnings: list[str] = []
    run_ids: list[str] = []
    context_tail: list[tuple[list[str], str]] = []
    for chunk in plan_chunks(translatable, chunk_chars=chunk_chars):
        block = article_text.segments_block(chunk, max_chars, article_id=article_id)
        user = render(prompt, title=revision["title"], article=block.text)
        user += _context_block(context_tail) + _feedback_block(feedback)
        input_ids = list(block.included_ids) + ([run_ids[0]] if run_ids else [])
        run_id, out, _result = run_model(
            stage="translate", role="translate", schema=TranslationOutput, prompt=prompt, user=user,
            article_id=article_id, revision_id=revision_id, input_artifact_ids=input_ids,
        )
        run_ids.append(run_id)
        raw.extend(out.segments)
        model_warnings.extend(f"model: {w}" for w in out.warnings)
        context_tail = [([article_text.short_id(s) for s in seg.source_segment_ids], seg.text)
                        for seg in out.segments[-CONTEXT_TAIL:]]

    pieces, align_warnings = _align(raw, translatable)
    final = _interleave_code(pieces, in_scope)
    _check_code_verbatim(final, in_scope)

    covered = {sid for piece in final for sid in piece["short_ids"]}
    missing = [article_text.short_id(seg["id"]) for seg in in_scope
               if article_text.short_id(seg["id"]) not in covered]
    complete = not missing
    warnings = align_warnings + model_warnings + _number_warnings(final, in_scope)
    for sid in missing:
        if not any(w.startswith(f"{sid} ") for w in warnings):
            warnings.append(f"{sid} missing from translation")
    if missing:
        warnings.append(f"complete=false: {len(missing)} in-scope segment(s) untranslated")

    source_lang = article.get("language")
    if not source_lang:
        source_lang = "zh"
        warnings.append("article language unknown; source_lang recorded as 'zh'")

    segments_json = [{"id": piece["id"], "source_segment_ids": piece["source_segment_ids"],
                      "text": piece["text"]} for piece in final]
    translation_id = ids.new_id("trn")
    with db.conn() as c:
        prev = c.execute(
            "SELECT id, version FROM translation_versions WHERE revision_id = %s "
            "ORDER BY version DESC LIMIT 1",
            (revision_id,),
        ).fetchone()
        version = (prev["version"] + 1) if prev else 1
        c.execute(
            """
            INSERT INTO translation_versions (id, revision_id, run_id, version, scope, source_lang,
                                             target_lang, segments, complete, warnings, status, supersedes)
            VALUES (%s, %s, %s, %s, %s, %s, 'en', %s, %s, %s, 'pending_review', %s)
            """,
            (translation_id, revision_id, run_ids[0], version, scope, source_lang,
             Jsonb(segments_json), complete, Jsonb(warnings[:MAX_STORED_WARNINGS]),
             prev["id"] if prev else None),
        )

    _enqueue_review(translation_id)
    logger.info("translation stored", extra={
        "article_id": article_id, "translation_id": translation_id, "version": version,
        "scope": scope, "complete": complete, "chunks": len(run_ids), "warnings": len(warnings)})
    return {"translation_id": translation_id, "version": version, "scope": scope,
            "complete": complete, "chunks": len(run_ids), "run_ids": run_ids,
            "segments": len(segments_json), "warnings": warnings}
