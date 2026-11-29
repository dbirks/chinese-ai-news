"""``review_translation``: independent fidelity review of one translation version (VER-01..06, AC-06/07/08).

The reviewer is a *different configured role* reading the exact source revision against the exact
translation version, in the same bounded 3500-char budget the translator used (VER-01): each request
carries the Chinese source segments and the English segments that claim them — translated pieces are
never split away from their own source, and verbatim code segments are reviewed too, because
"was the code preserved?" is a fidelity question. Coverage is therefore recorded per chunk at segment
level and no chunk is checked without its original.

Aggregation is deliberately conservative — a review is only as good as its weakest chunk:

* **covered** = union of every chunk's ``covered_segment_ids``, credited only for segments that
  chunk was actually shown (unknown or out-of-chunk ids earn nothing); ``scope`` is ``full`` only
  when that union covers *every* source id the translation claims, otherwise ``partial`` — a subset
  check is never a clean pass, and a hallucinated id cannot manufacture one (VER-01/AC-08).
* **findings** = all chunks' findings, with source ids restored to full ids and the translation
  segment ids they name (VER-02).
* any chunk whose output cannot be validated raises ``TransientError`` before anything is written: a
  failed, invalid or timed-out review stores **nothing** (AC-08) and the queue retries it.

The row we write is a ``review_versions`` row tied to *this* translation id (``target_type =
'translation'``, ``target_id = <translation_versions.id>``) plus ``independent`` — false when the
review ran on the same model that translated (VER-03: an echo is not a cross-model check; the gate
discloses it) — and the translation's status follows VER-04: critical/major findings, an
issues/failed verdict or partial coverage → ``issues``; minor-only → ``passed_minor`` when
``[review].allow_minor`` else ``issues``; otherwise ``passed``. A new version never inherits an old
review (AC-07/VER-06): versions are append-only and this stage only ever touches the one it reviewed.

On ``issues`` a bounded revision loop re-enqueues ``translate`` with the findings (and their
suggestions) as feedback until ``[review].max_revision_attempts`` versions exist (VER-04). When the
loop is exhausted the failing status stays visible to the gate, ``annotate`` continues the pipeline,
and the article is escalated to ``review_required`` **only** when its summary cannot carry the item
either — a permitted, verified summary may still publish on its own (VER-05).
"""
from __future__ import annotations

import json
import re
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, ids, log
from cain.config import pipeline_config
from cain.jobs import queue
from cain.jobs.runner import PermanentError, TransientError, register
from cain.pipeline import article_text, state
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import Finding, ReviewOutput
from cain.pipeline.translate import seg_line
from cain.prompts import load, render
from cain.providers.router import config_hash, resource_for

logger = log.get("pipeline.review_translation")

__all__ = ["handle"]

DEFAULT_CHUNK_CHARS = 3500
DEFAULT_MODEL_INPUT_CHARS = 24000
SEVERE = ("critical", "major")
PASS_STATUSES = ("passed", "passed_minor")
MAX_FEEDBACK = 5

_ANGLE_RUN = re.compile(r"<{2,}")


# --------------------------------------------------------------------------- loading


def _load(translation_id: str) -> dict[str, Any]:
    with db.conn() as c:
        translation = c.execute("SELECT * FROM translation_versions WHERE id = %s",
                                (translation_id,)).fetchone()
    if translation is None:
        raise PermanentError(f"unknown translation {translation_id}")
    ctx = article_text.load_revision(translation["revision_id"])
    return {"translation": dict(translation), **ctx}


def _run_model_row(run_id: str | None) -> dict[str, Any] | None:
    if not run_id:
        return None
    with db.conn() as c:
        row = c.execute("SELECT requested_model, resolved_model FROM processing_runs WHERE id = %s",
                        (run_id,)).fetchone()
    return dict(row) if row else None


def _pieces(translation: dict[str, Any]) -> list[dict[str, Any]]:
    """Stored translation segments as ``{id, short_ids, text}`` (defensive: the artifact is jsonb)."""
    pieces: list[dict[str, Any]] = []
    for seg in translation.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        raw_ids = [i for i in (seg.get("source_segment_ids") or []) if isinstance(i, str)]
        short_ids = [article_text.short_id(i) for i in raw_ids] or [article_text.short_id(str(seg.get("id") or ""))]
        pieces.append({"id": str(seg.get("id") or f"t{len(pieces) + 1}"),
                       "short_ids": [s for s in short_ids if s],
                       "text": seg.get("text") if isinstance(seg.get("text"), str) else ""})
    return pieces


# --------------------------------------------------------------------------- chunking


def _review_chunks(pieces: list[dict[str, Any]], sources: dict[str, dict[str, Any]],
                   *, chunk_chars: int) -> list[list[dict[str, Any]]]:
    """Group translated pieces so each piece stays with its own source segments (VER-01)."""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    used = 0
    for piece in pieces:
        cost = sum(len(seg_line(sources[s])) + 1 for s in piece["short_ids"] if s in sources)
        if current and used + cost > chunk_chars:
            chunks.append(current)
            current, used = [], 0
        current.append(piece)
        used += cost
    if current:
        chunks.append(current)
    return chunks


# --------------------------------------------------------------------------- validation


def _map_covered(covered: list[str], sources: dict[str, dict[str, Any]],
                 shown: set[str]) -> tuple[list[str], int]:
    """Reviewer ids → full source ids, credited **only** for segments this chunk actually showed.

    Anything else (a segment of another chunk, an id that does not exist) is dropped: coverage is
    only claimed where the reviewer really had the text (VER-01), so a hallucinated id can never
    turn a partial check into a full pass.
    """
    out: list[str] = []
    dropped = 0
    for sid in covered or []:
        short = article_text.short_id(sid)
        full = sources[short]["id"] if short in sources else None
        if full is None or full not in shown or full in out:
            dropped += 1
            continue
        out.append(full)
    return out, dropped


def _map_findings(findings: list[Finding], sources: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Restore full source ids in findings; ids we cannot resolve are kept as written.

    Silently deleting a reviewer's id would hide a hallucination from the editor (VER-02), so an
    unresolvable id survives verbatim while known ones become real ``<revision>:sN`` ids.
    Translation segment ids are always kept exactly as the reviewer addressed them.
    """
    mapped: list[dict[str, Any]] = []
    for finding in findings:
        data = finding.model_dump(mode="json")
        resolved: list[str] = []
        for given in data["segment_ids"]:
            short = article_text.short_id(given)
            resolved.append(sources[short]["id"] if short in sources else given)
        data["segment_ids"] = resolved
        mapped.append(data)
    return mapped


def _escape_delimiters(text: str) -> str:
    """Neutralise prompt delimiters inside model-produced text (SEC-01 defence in depth)."""
    return _ANGLE_RUN.sub("<", text)


def _aggregate(outs: list[ReviewOutput]) -> tuple[str, set[str]]:
    """Weakest-chunk verdict across chunks: failed > issues > passed_minor > passed (VER-02)."""
    results = {out.result for out in outs}
    severities = {f.severity for out in outs for f in out.findings}
    if "failed" in results:
        verdict = "failed"
    elif "issues" in results or (severities & set(SEVERE)):
        verdict = "issues"
    elif "passed_minor" in results or "minor" in severities:
        verdict = "passed_minor"
    else:
        verdict = "passed"
    return verdict, severities


def _gate(verdict: str, severities: set[str], *, full_scope: bool, allow_minor: bool) -> str:
    """VER-04 default gate for a translation version (partial coverage is never a clean pass)."""
    if verdict in ("issues", "failed") or (severities & set(SEVERE)) or not full_scope:
        return "issues"
    if verdict == "passed_minor" or "minor" in severities:
        return "passed_minor" if allow_minor else "issues"
    return "passed"


# --------------------------------------------------------------------------- next stage / escalation


def _enqueue_annotate(article_id: str, revision_id: str) -> None:
    prompt = load("annotate")
    # The key carries the newest translation version: a re-translation must re-annotate and republish.
    with db.conn() as c:
        row = c.execute("SELECT id FROM translation_versions WHERE revision_id = %s ORDER BY version DESC LIMIT 1",
                        (revision_id,)).fetchone()
    trn = row["id"] if row else ""
    job_id = queue.enqueue("annotate", {"article_id": article_id, "revision_id": revision_id},
                           key=f"annotate:{article_id}:{revision_id}:{config_hash('annotate', prompt.id)}:{trn}",
                           resource=resource_for("annotate"), priority=50)
    if job_id is None:
        # Annotation for this exact translation already ran (e.g. via a dead-job hook before this review finally
        # passed), so it won't trigger a publish again: ask the gate directly. Keyed per review state change.
        with db.conn() as c:
            rv = c.execute("SELECT id FROM review_versions WHERE target_id = %s ORDER BY created_at DESC LIMIT 1",
                           (trn,)).fetchone()
        queue.enqueue("publish", {"article_id": article_id},
                      key=f"publish:{article_id}:after-review:{rv['id'] if rv else trn}")


def _summary_status(revision_id: str) -> str | None:
    with db.conn() as c:
        row = c.execute("SELECT status FROM summary_versions WHERE revision_id = %s "
                        "ORDER BY version DESC LIMIT 1", (revision_id,)).fetchone()
    return row["status"] if row else None


def _escalate(article_id: str, revision_id: str, status: str) -> bool:
    """Editorial marker: only when the translation is unusable *and* no summary can carry the item."""
    if status in PASS_STATUSES:
        return False
    if (_summary_status(revision_id) or "missing") in PASS_STATUSES:
        return False  # VER-05: a permitted, verified summary may publish alone
    with db.conn() as c:
        current = c.execute("SELECT status FROM articles WHERE id = %s", (article_id,)).fetchone()
    if current is None or "review_required" not in state.ALLOWED.get(current["status"], set()):
        logger.info("escalation skipped", extra={"article_id": article_id, "status": current and current["status"]})
        return False
    with db.conn() as c:
        state.transition(c, article_id, "review_required", "translation review failed and summary not passed")
    return True


# --------------------------------------------------------------------------- handler


@register("review_translation")
def handle(job: queue.Job) -> dict:
    translation_id = job.payload.get("translation_id")
    if not translation_id:
        raise PermanentError("review_translation payload needs translation_id")
    bundle = _load(translation_id)
    translation, article = bundle["translation"], bundle["article"]
    revision = bundle["revision"]
    article_id, revision_id = article["id"], revision["id"]
    if translation["status"] == "superseded":
        return {"skipped": "superseded"}

    with db.conn() as c:
        done = c.execute(
            "SELECT id FROM review_versions WHERE target_type = 'translation' AND target_id = %s "
            "ORDER BY created_at DESC LIMIT 1",
            (translation_id,),
        ).fetchone()
    if done:
        return {"already_reviewed": done["id"]}

    pieces = _pieces(translation)
    sources = {article_text.short_id(seg["id"]): seg for seg in bundle["segments"]}
    claimed = {sid for piece in pieces for sid in piece["short_ids"] if sid in sources}
    if not claimed:
        raise TransientError(f"translation {translation_id} names no known source segment")

    prompt = load("review_translation")
    cfg = pipeline_config().get("translate") or {}
    # Reviews use smaller chunks than translation: a long chunk can make the reviewer spend its whole output
    # budget reasoning and return empty content.
    chunk_chars = int(cfg.get("review_chunk_chars", cfg.get("chunk_chars", DEFAULT_CHUNK_CHARS)))
    max_chars = int((pipeline_config().get("budget") or {}).get(
        "stage_max_input_chars", DEFAULT_MODEL_INPUT_CHARS))

    outs: list[ReviewOutput] = []
    covered: list[str] = []
    findings: list[dict[str, Any]] = []
    run_ids: list[str] = []
    for chunk in _review_chunks(pieces, sources, chunk_chars=chunk_chars):
        chunk_sources = [sources[s] for s in sorted(
            {s for piece in chunk for s in piece["short_ids"] if s in sources},
            key=lambda s: sources[s]["ordinal"],
        )]
        block = article_text.segments_block(chunk_sources, max_chars, article_id=article_id)
        payload = [{"id": piece["id"], "source_segment_ids": [s for s in piece["short_ids"] if s in sources],
                    "text": piece["text"]} for piece in chunk]
        user = render(prompt, article=block.text,
                      translation=_escape_delimiters(json.dumps(payload, ensure_ascii=False, indent=1)))
        input_ids = [translation_id, *block.included_ids] + ([run_ids[0]] if run_ids else [])
        try:
            run_id, out, _result = run_model(
                stage="review_translation", role="review_translation", schema=ReviewOutput, prompt=prompt,
                user=user, article_id=article_id, revision_id=revision_id, input_artifact_ids=input_ids,
            )
        except TransientError:
            # Some chunks make the reviewer return nothing every time. After the job has already retried, review
            # just that chunk with the configured fallback role; independence is then recomputed from every
            # chunk's actual model and disclosed (a same-model check is shown as "self-checked").
            fallback = (pipeline_config().get("roles") or {}).get("review_translation_fallback")
            after = int((pipeline_config().get("review") or {}).get("fallback_after_attempts", 2))
            if not fallback or job.attempts < after:
                raise
            run_id, out, _result = run_model(
                stage="review_translation", role="review_translation_fallback", schema=ReviewOutput,
                prompt=prompt, user=user, article_id=article_id, revision_id=revision_id,
                input_artifact_ids=input_ids,
            )
        run_ids.append(run_id)
        shown = set(block.included_ids)
        chunk_covered, dropped = _map_covered(out.covered_segment_ids, sources, shown)
        if dropped:
            logger.debug("coverage not credited", extra={
                "translation_id": translation_id, "dropped": dropped, "shown": len(shown)})
        covered.extend(sid for sid in chunk_covered if sid not in covered)
        findings.extend(_map_findings(out.findings, sources))
        outs.append(out)

    verdict, severities = _aggregate(outs)
    full_scope = {article_text.short_id(sid) for sid in covered} >= claimed
    allow_minor = bool((pipeline_config().get("review") or {}).get("allow_minor", True))
    status = _gate(verdict, severities, full_scope=full_scope, allow_minor=allow_minor)

    author_run = _run_model_row(translation["run_id"])
    author_model = (author_run or {}).get("resolved_model") or (author_run or {}).get("requested_model")
    reviewer_row = _run_model_row(run_ids[0])
    reviewer_model = reviewer_row and (reviewer_row.get("resolved_model") or reviewer_row.get("requested_model"))
    chunk_models = []
    for rid in run_ids:
        row = _run_model_row(rid) or {}
        chunk_models.append(row.get("resolved_model") or row.get("requested_model"))
    # Independent only if EVERY chunk was checked by a model other than the translator's.
    independent = bool(author_model) and all(m and m != author_model for m in chunk_models)

    review_id = ids.new_id("rvw")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO review_versions (id, target_type, target_id, run_id, reviewer_kind, reviewer,
                                        independent, scope, covered_segment_ids, result, findings)
            VALUES (%s, 'translation', %s, %s, 'model', %s, %s, %s, %s, %s, %s)
            """,
            (review_id, translation_id, run_ids[0], reviewer_model or "unknown", independent,
             "full" if full_scope else "partial", covered, verdict, Jsonb(findings)),
        )
        c.execute("UPDATE translation_versions SET status = %s WHERE id = %s", (status, translation_id))

    logger.info("translation reviewed", extra={
        "article_id": article_id, "translation_id": translation_id, "status": status,
        "verdict": verdict, "independent": independent, "scope": "full" if full_scope else "partial",
        "chunks": len(run_ids)})

    if status not in PASS_STATUSES:
        with db.conn() as c:
            n_versions = c.execute(
                "SELECT count(*) AS n FROM translation_versions WHERE revision_id = %s "
                "AND status <> 'superseded'",
                (revision_id,),
            ).fetchone()["n"]
        max_attempts = int((pipeline_config().get("review") or {}).get("max_revision_attempts", 2))
        if n_versions < max_attempts:
            base = load("translate")
            feedback = [
                f"{f['severity']}/{f['category']}: {f['explanation']}"
                + (f" Suggested: {f['suggestion']}" if f.get("suggestion") else "")
                + (f" [{', '.join(article_text.short_id(s) for s in f['segment_ids'])}]"
                   if f.get("segment_ids") else "")
                for f in findings[:MAX_FEEDBACK]
            ] or [f"review verdict: {verdict}", "coverage or fidelity could not be confirmed"]
            key = (f"translate:{article_id}:{revision_id}:"
                   f"{config_hash('translate', base.id)}:retry{n_versions}")
            queue.enqueue("translate",
                          {"article_id": article_id, "revision_id": revision_id, "feedback": feedback},
                          key=key, resource=resource_for("translate"), priority=50)
            logger.info("translation review failed; retry enqueued", extra={
                "article_id": article_id, "translation_id": translation_id, "attempt": n_versions + 1})
            return {"status": status, "review_id": review_id, "independent": independent,
                    "scope": "full" if full_scope else "partial", "retry_enqueued": True,
                    "verdict": verdict}

    _enqueue_annotate(article_id, revision_id)
    escalated = _escalate(article_id, revision_id, status)
    return {"status": status, "review_id": review_id, "independent": independent,
            "verdict": verdict, "scope": "full" if full_scope else "partial",
            "chunks": len(run_ids), "next_stage": "annotate", "escalated": escalated}
