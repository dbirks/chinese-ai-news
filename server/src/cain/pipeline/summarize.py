"""``summarize``: English TL;DR with segment evidence (SUM-01/02/04, AC-04/09).

The model sees the revision's segments as numbered ``[sN]`` lines (bounded by the input budget)
and returns a StructuredSummary citing those short ids. Before storage we *validate the evidence*
(SUM-02): short ids become full ``<revision>:sN`` ids, ids outside the included set are dropped
and recorded in ``data['_validation']``, and a bullet left without any valid citation is flagged
``"unsupported": true`` — the reviewer and the publish gate treat that as a finding, never as a
supported claim. The stored ``input_scope`` is what we actually had (``partial_text`` when the
budget truncated the segments), not whatever the model echoed.

``title_only`` input never produces a substantive TL;DR (SUM-02): no model call, nothing stored,
the item goes to the publish queue as link-only.

A ``feedback`` payload (from a failed review, AC-10) is appended to the user message as an
explicit "Reviewer feedback to address:" block so the retry cannot ignore it.
"""
from __future__ import annotations

import re
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, ids, log
from cain.config import pipeline_config
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline import article_text
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import StructuredSummary
from cain.prompts import load, render
from cain.providers.router import config_hash, resource_for

logger = log.get("pipeline.summarize")

__all__ = ["handle"]

DEFAULT_MODEL_INPUT_CHARS = 24000
_SHORT_ID = re.compile(r"^s\d+$")


def _forms_for(c, revision_id: str) -> str:
    row = c.execute(
        "SELECT forms FROM classifications WHERE revision_id = %s ORDER BY created_at DESC LIMIT 1",
        (revision_id,),
    ).fetchone()
    return ", ".join(row["forms"]) if row and row["forms"] else "unknown"


def _validate_evidence(data: dict[str, Any], *, revision_id: str, included_ids: list[str],
                       truncated: bool, scope: str) -> dict[str, Any]:
    """Map short ids → full ids, drop unknowns, flag evidence-less bullets (SUM-02/AC-10 input)."""
    valid = set(included_ids)
    warnings: list[str] = []

    def map_ids(ids_in: list[str], label: str) -> list[str]:
        out: list[str] = []
        for sid in ids_in or []:
            full = f"{revision_id}:{sid}" if _SHORT_ID.match(sid or "") else sid
            if full in valid:
                if full not in out:
                    out.append(full)
            else:
                warnings.append(f"dropped unknown evidence id {sid!r} from {label}")
        return out

    for i, claim in enumerate(data.get("tldr") or []):
        claim["segment_ids"] = map_ids(claim.get("segment_ids") or [], f"tldr[{i}]")
        if not claim["segment_ids"]:
            claim["unsupported"] = True
            warnings.append(f"tldr[{i}] has no valid segment evidence; flagged unsupported")
    for i, ev in enumerate(data.get("event_candidates") or []):
        ev["segment_ids"] = map_ids(ev.get("segment_ids") or [], f"event_candidates[{i}]")

    effective_scope = "partial_text" if truncated else scope
    data["input_scope"] = effective_scope
    data["_validation"] = {
        "warnings": warnings,
        "truncated": truncated,
        "requested_scope": scope,
        "effective_scope": effective_scope,
        "included_segments": len(included_ids),
    }
    return data


def _enqueue_publish(article_id: str) -> None:
    queue.enqueue("publish", {"article_id": article_id}, key=f"publish:{article_id}", priority=60)


@register("summarize")
def handle(job: queue.Job) -> dict:
    revision_id = job.payload.get("revision_id")
    if not revision_id:
        raise PermanentError("summarize payload needs revision_id")
    ctx = article_text.load_revision(revision_id)
    article, source, revision = ctx["article"], ctx["source"], ctx["revision"]
    article_id = article["id"]
    scope = revision["extraction_scope"]

    if scope == "title_only":  # SUM-02: never a substantive TL;DR for title-only input
        _enqueue_publish(article_id)
        return {"skipped_model": "title_only", "publish_enqueued": True}

    feedback = [str(f) for f in (job.payload.get("feedback") or [])][:5]
    prompt = load("summarize")
    max_chars = int((pipeline_config().get("budget") or {}).get(
        "stage_max_input_chars", DEFAULT_MODEL_INPUT_CHARS))
    block = article_text.segments_block(ctx["segments"], max_chars, article_id=article_id)
    with db.conn() as c:
        forms = _forms_for(c, revision_id)
    user = render(
        prompt,
        source_name=source["name"],
        source_type=source["source_type"],
        forms=forms,
        input_scope=scope,
        title=revision["title"],
        article=block.text,
    )
    if feedback:
        user += "\n\nReviewer feedback to address:\n" + "\n".join(f"- {f}" for f in feedback)

    run_id, out, _result = run_model(
        stage="summarize", role="summarize", schema=StructuredSummary, prompt=prompt, user=user,
        article_id=article_id, revision_id=revision_id, input_artifact_ids=block.included_ids,
    )
    data = out.model_dump(mode="json")
    data = _validate_evidence(data, revision_id=revision_id, included_ids=block.included_ids,
                              truncated=block.truncated, scope=scope)

    summary_id = ids.new_id("sum")
    with db.conn() as c:
        prev = c.execute(
            "SELECT id, version FROM summary_versions WHERE revision_id = %s "
            "ORDER BY version DESC LIMIT 1",
            (revision_id,),
        ).fetchone()
        version = (prev["version"] + 1) if prev else 1
        c.execute(
            """
            INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en,
                                          data, status, supersedes)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending_review', %s)
            """,
            (summary_id, revision_id, run_id, version, data["input_scope"], data["title_en"],
             Jsonb(data), prev["id"] if prev else None),
        )

    review_prompt = load("review_summary")
    queue.enqueue(
        "review_summary", {"summary_id": summary_id},
        key=f"review_summary:{summary_id}:{config_hash('review_summary', review_prompt.id)}",
        resource=resource_for("review_summary"), priority=50,
    )
    logger.info("summary stored", extra={
        "article_id": article_id, "summary_id": summary_id, "version": version,
        "input_scope": data["input_scope"],
        "warnings": len(data["_validation"]["warnings"]),
    })
    return {"summary_id": summary_id, "version": version, "input_scope": data["input_scope"],
            "validation_warnings": data["_validation"]["warnings"]}
