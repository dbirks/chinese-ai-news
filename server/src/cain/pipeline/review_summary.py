"""``review_summary``: independent fidelity review of a TL;DR (SUM-03/05, VER, AC-08/10).

A second model role (ideally a different model) re-reads the original segments against the
candidate summary and returns ReviewOutput. We store a ``review_versions`` row recording:

* **independent** — false when the review ran on the same model that produced the summary
  (PROV-01 honesty: an echo is not an independent check; the gate discloses it, §7).
* **scope** — ``full`` only when every segment that went into the summary was covered by the
  reviewer; otherwise ``partial`` (AC-08: a subset check is never an automatic full pass).
* result + findings, exactly as reviewed.

Then the summary's status is gated: any critical/major finding, an issues/failed verdict, or an
``unsupported`` bullet → ``issues``; partial coverage → ``issues`` unless every bullet's evidence
was covered (then at best ``passed_minor``); minor-only → ``passed_minor`` when
``[review].allow_minor`` else ``issues``. On ``issues`` a bounded revision loop re-enqueues
``summarize`` with the findings as feedback until ``[review].max_revision_attempts`` versions
exist (AC-10), after which the item proceeds with the failing status visible to the gate.

An invalid review payload is transient for the queue (retried) and stores **nothing** — a pass is
never recorded for output we could not validate (AC-08).

Routing after the review follows ADR 0005: with ``[publication].require_full_translation`` the item
goes ``translate → review_translation → annotate → publish``, and an item whose rights sit below
``full`` (which can therefore never publish) is not sent for annotation at all — it only reaches the
publisher when a live snapshot has to be withdrawn. An item longer than ``[publication].max_chars``
is marked ``skipped``/``too_long`` instead of being translated.
"""
from __future__ import annotations

import json
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, ids, log
from cain.config import pipeline_config
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline import article_text, state
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import ReviewOutput
from cain.pipeline.screen import offer_publish_or_withdraw, over_length_guard, text_chars
from cain.prompts import load, render
from cain.providers.router import config_hash, resource_for
from cain.publish import gate

logger = log.get("pipeline.review_summary")

__all__ = ["handle"]

DEFAULT_MODEL_INPUT_CHARS = 24000
SEVERE = ("critical", "major")


def _load(summary_id: str) -> dict[str, Any]:
    with db.conn() as c:
        summary = c.execute("SELECT * FROM summary_versions WHERE id = %s", (summary_id,)).fetchone()
    if summary is None:
        raise PermanentError(f"unknown summary {summary_id}")
    ctx = article_text.load_revision(summary["revision_id"])
    return {"summary": dict(summary), **ctx}


def _run_model_row(run_id: str) -> dict[str, Any] | None:
    with db.conn() as c:
        row = c.execute(
            "SELECT requested_model, resolved_model FROM processing_runs WHERE id = %s", (run_id,)
        ).fetchone()
    return dict(row) if row else None


def _map_covered(covered: list[str], revision_id: str, segment_ids: set[str]) -> list[str]:
    out: list[str] = []
    for sid in covered or []:
        full = article_text.full_id(sid, revision_id) or sid
        if full in segment_ids and full not in out:
            out.append(full)
    return out


def _gate(out: ReviewOutput, data: dict[str, Any], *, full_scope: bool, evidence_covered: bool,
          allow_minor: bool) -> str:
    severities = {f.severity for f in out.findings}
    unsupported = any(claim.get("unsupported") for claim in (data.get("tldr") or []))
    if out.result in ("issues", "failed") or (severities & set(SEVERE)) or unsupported:
        return "issues"
    if not full_scope:  # AC-08: partial checking never yields a clean pass
        return "passed_minor" if evidence_covered else "issues"
    if out.result == "passed_minor" or "minor" in severities:
        return "passed_minor" if allow_minor else "issues"
    return "passed"


def _lowest_mode(*modes: str | None) -> str:
    """Most restrictive rights mode of several (the same ceiling arithmetic the gate applies)."""
    ranked = [m if m in gate.MODE_ORDER else gate.LINK_ONLY for m in modes if m is not None]
    return min(ranked, key=gate.MODE_ORDER.index) if ranked else gate.LINK_ONLY


def _mark_too_long(article_id: str, chars: int) -> bool:
    """Mark an over-long item ``skipped`` when the status machine allows it (throughput guard)."""
    with db.conn() as c:
        row = c.execute("SELECT status FROM articles WHERE id = %s", (article_id,)).fetchone()
        if row is None or "skipped" not in state.ALLOWED.get(row["status"], set()):
            logger.info("length guard noted, status unchanged", extra={
                "article_id": article_id, "status": row and row["status"], "chars": chars})
            return False
        state.transition(c, article_id, "skipped", "too_long")
    logger.info("translation skipped: over [publication].max_chars", extra={
        "article_id": article_id, "chars": chars, "max_chars": gate.max_publication_chars()})
    return True


def _enqueue_next_stage(article_id: str, revision_id: str, rights_mode: str,
                        segments: list[dict[str, Any]] | None = None,
                        source_rights_mode: str | None = None,
                        summary_id: str | None = None) -> str:
    """Route the article after the summary review.

    ADR 0005: the normal route is ``translate → review_translation → annotate → publish``. Two
    branches are dropped because they would spend model time on a story the gate cannot publish: an
    item longer than ``[publication].max_chars`` (marked ``skipped``/``too_long``), and an item whose
    effective rights are below ``full`` — it is not annotated either, since there will be no
    reader-facing text of ours. Such an item only reaches the publisher when a live snapshot has to
    come down.
    """
    cfg = pipeline_config()
    translate_on = bool((cfg.get("stages") or {}).get("translate", True))
    if segments is not None and over_length_guard(segments):
        _mark_too_long(article_id, text_chars(segments))
        return "skipped:too_long"
    effective = _lowest_mode(rights_mode, source_rights_mode)
    if gate.requires_full_translation() and effective != gate.FULL:
        return "publish" if offer_publish_or_withdraw(article_id, f"rights:{effective}") else "held"
    if rights_mode in ("excerpt", "full") and translate_on:
        prompt = load("translate")
        key = f"translate:{article_id}:{revision_id}:{config_hash('translate', prompt.id)}"
        if queue.enqueue("translate", {"article_id": article_id, "revision_id": revision_id},
                         key=key, resource=resource_for("translate"), priority=50) is None:
            return _republish_if_done(article_id, key, summary_id) or "translate"
        return "translate"
    prompt = load("annotate")
    key = f"annotate:{article_id}:{revision_id}:{config_hash('annotate', prompt.id)}"
    if queue.enqueue("annotate", {"article_id": article_id, "revision_id": revision_id},
                     key=key, resource=resource_for("annotate"), priority=50) is None:
        return _republish_if_done(article_id, key, summary_id) or "annotate"
    return "annotate"


def _republish_if_done(article_id: str, stage_key: str, summary_id: str | None) -> str | None:
    """A re-summary of a revision whose later stages already ran (D-036).

    The translate/annotate key is per revision, so a second summary for the same revision finds the
    job already there and the enqueue is a no-op; nothing downstream would ever pick up the new
    summary and the live snapshot would keep the old headline. When that earlier job has finished,
    ask the publisher directly, keyed on this summary. While it is still queued or running, its own
    path ends in a publish that will already see the newest approved summary.
    """
    if not summary_id:
        return None
    with db.conn() as c:
        row = c.execute("SELECT state FROM jobs WHERE idempotency_key = %s", (stage_key,)).fetchone()
    if row is None or row["state"] != "succeeded":
        return None
    queue.enqueue("publish", {"article_id": article_id},
                  key=f"publish:{article_id}:after-summary:{summary_id}", priority=60)
    return "publish"


@register("review_summary")
def handle(job: queue.Job) -> dict:
    summary_id = job.payload.get("summary_id")
    if not summary_id:
        raise PermanentError("review_summary payload needs summary_id")
    bundle = _load(summary_id)
    summary, article = bundle["summary"], bundle["article"]
    revision = bundle["revision"]
    article_id, revision_id = article["id"], revision["id"]
    if summary["status"] == "superseded":
        return {"skipped": "superseded"}

    prompt = load("review_summary")
    with db.conn() as c:
        done = c.execute(
            "SELECT id FROM review_versions WHERE target_type = 'summary' AND target_id = %s "
            "ORDER BY created_at DESC LIMIT 1",
            (summary_id,),
        ).fetchone()
    if done:
        return {"already_reviewed": done["id"]}

    max_chars = int((pipeline_config().get("budget") or {}).get(
        "stage_max_input_chars", DEFAULT_MODEL_INPUT_CHARS))
    block = article_text.segments_block(bundle["segments"], max_chars, article_id=article_id)
    data = dict(summary["data"] or {})
    summary_json = json.dumps(
        {k: v for k, v in data.items() if not k.startswith("_")}, ensure_ascii=False
    )
    # The reviewer works on the same short ids the prompt shows; strip the revision prefix.
    summary_json = summary_json.replace(f'"{revision_id}:', '"')
    user = render(prompt, article=block.text, summary=summary_json)
    run_id, out, result = run_model(
        stage="review_summary", role="review_summary", schema=ReviewOutput, prompt=prompt, user=user,
        article_id=article_id, revision_id=revision_id, input_artifact_ids=[summary_id],
    )

    segment_ids = {s["id"] for s in bundle["segments"]}
    covered = _map_covered(out.covered_segment_ids, revision_id, segment_ids)
    included = set(block.included_ids)
    full_scope = bool(included) and included.issubset(set(covered))
    evidence_covered = all(
        set(claim.get("segment_ids") or []).issubset(set(covered))
        for claim in (data.get("tldr") or [])
    )

    author_run = _run_model_row(summary["run_id"])
    author_model = (author_run or {}).get("resolved_model") or (author_run or {}).get("requested_model")
    reviewer_model = result.resolved_model or result.requested_model
    independent = reviewer_model is not None and author_model is not None and reviewer_model != author_model

    findings = [f.model_dump(mode="json") for f in out.findings]
    review_id = ids.new_id("rvw")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO review_versions (id, target_type, target_id, run_id, reviewer_kind, reviewer,
                                         independent, scope, covered_segment_ids, result, findings)
            VALUES (%s, 'summary', %s, %s, 'model', %s, %s, %s, %s, %s, %s)
            """,
            (review_id, summary_id, run_id, reviewer_model, independent,
             "full" if full_scope else "partial", covered, out.result, Jsonb(findings)),
        )

    allow_minor = bool((pipeline_config().get("review") or {}).get("allow_minor", True))
    status = _gate(out, data, full_scope=full_scope, evidence_covered=evidence_covered,
                   allow_minor=allow_minor)
    with db.conn() as c:
        c.execute("UPDATE summary_versions SET status = %s WHERE id = %s", (status, summary_id))

    if status == "issues":
        with db.conn() as c:
            n_versions = c.execute(
                "SELECT count(*) AS n FROM summary_versions WHERE revision_id = %s "
                "AND status <> 'superseded'",
                (revision_id,),
            ).fetchone()["n"]
        max_attempts = int((pipeline_config().get("review") or {}).get("max_revision_attempts", 2))
        if n_versions < max_attempts:
            base = load("summarize")
            feedback = [
                f"{f['severity']}/{f['category']}: {f['explanation']}" for f in findings[:5]
            ] or [f"review verdict: {out.result}"]
            key = (f"summarize:{article_id}:{revision_id}:"
                   f"{config_hash('summarize', base.id)}:retry{n_versions}")
            queue.enqueue("summarize",
                          {"article_id": article_id, "revision_id": revision_id,
                           "feedback": feedback},
                          key=key, resource=resource_for("summarize"), priority=50)
            logger.info("summary review failed; retry enqueued", extra={
                "article_id": article_id, "summary_id": summary_id, "attempt": n_versions + 1})
            return {"status": status, "retry_enqueued": True, "review_id": review_id,
                    "independent": independent}

    next_stage = _enqueue_next_stage(article_id, revision_id, revision["rights_mode"],
                                      segments=bundle["segments"],
                                      source_rights_mode=bundle["source"].get("rights_mode"),
                                      summary_id=summary_id)
    logger.info("summary reviewed", extra={
        "article_id": article_id, "summary_id": summary_id, "status": status,
        "independent": independent, "next": next_stage})
    return {"status": status, "review_id": review_id, "independent": independent,
            "scope": "full" if full_scope else "partial", "next_stage": next_stage}
