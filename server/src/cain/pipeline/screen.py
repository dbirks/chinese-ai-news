"""``screen``: cheap classify + editorial score before any expensive enrichment (CLS-01, RNK-01/02).

One call on the *classify* role's model covers forms/section/topics/relevance/spam and the five
subjective rubric dimensions; freshness is computed locally (``cain.pipeline.ranking``). The
outcome is persisted twice — a ``classifications`` row (with rationale + config as evidence, so a
classifier version is always recoverable, CLS-01) and an ``article_scores`` row (dimensions,
policy version, computed score, RNK-01). Then the funnel decision (PIPE-04):

* spam / irrelevant → ``skipped`` (never published, never ranked, RNK-02).
* published more than ``[stages].enrich_max_age_days`` ago (``too_old``), score below
  ``[stages].enrich_min_screen``, the source's daily enrichment cap reached, or more
  than ``[publication].max_chars`` of text → ``skipped`` too. Historically such an item was still
  handed to ``publish`` (a link-only card was policy-allowed); under ADR 0005 it is not, because the
  site lists complete articles only — it reaches the gate solely to take down a live snapshot.
* otherwise → ``screened`` → ``enriching`` and a ``summarize`` job keyed on the summarize config,
  so a prompt/model bump re-runs and an unchanged input never does (PIPE-02).

Title-only revisions (link-only sources) never reach a model: the source's ``section_hint``
becomes a default classification. Under the completeness policy (ADR 0005) a skipped or
title-only item is **not** offered for publication at all — link-only cards are no longer a
publication mode — so it is only handed to ``publish`` when it still has a live snapshot, which the
publisher then withdraws quietly.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, ids, log
from cain.config import pipeline_config
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline import article_text, ranking, state
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import ScreenOutput
from cain.prompts import load, render
from cain.providers.router import config_hash, resource_for
from cain.publish import gate

logger = log.get("pipeline.screen")

__all__ = ["handle", "offer_publish_or_withdraw", "over_length_guard", "text_chars"]

SECTIONS = ("models_research", "voices", "open_source", "industry_society")
DEFAULT_MODEL_INPUT_CHARS = 24000
DIMENSIONS = ("depth", "originality", "relevance", "cross_cultural", "evidence")


def _budget() -> dict[str, Any]:
    return pipeline_config().get("budget") or {}


def _stage_cfg() -> dict[str, Any]:
    return pipeline_config().get("stages") or {}


def _already_screened(revision_id: str, chash: str) -> dict[str, Any] | None:
    """Guard for direct/re-entrant runs: a classification for this revision + config exists."""
    with db.conn() as c:
        row = c.execute(
            "SELECT id FROM classifications WHERE revision_id = %s AND evidence->>'config_hash' = %s "
            "ORDER BY created_at DESC LIMIT 1",
            (revision_id, chash),
        ).fetchone()
    return dict(row) if row else None


def _insert_results(
    revision_id: str, run_id: str | None, *, forms: list[str], source_relationship: str,
    topics: list[str], section: str | None, has_stance: bool | None, relevant: bool, spam: bool,
    evidence: dict[str, Any], dimensions: dict[str, Any] | None = None,
    policy_version: str | None = None, rationale: str | None = None, score: float | None = None,
) -> None:
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO classifications (id, revision_id, run_id, forms, source_relationship, topics,
                                         section, has_stance, relevant, spam, evidence)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (ids.new_id("cls"), revision_id, run_id, forms, source_relationship, topics,
             section, has_stance, relevant, spam, Jsonb(evidence)),
        )
        if dimensions is not None:
            c.execute(
                """
                INSERT INTO article_scores (id, revision_id, run_id, policy_version, dimensions,
                                            rationale, score)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (ids.new_id("scr"), revision_id, run_id, policy_version, Jsonb(dimensions),
                 rationale, score),
            )


def _published_iso(value: Any) -> str:
    return value.isoformat() if value is not None else "unknown"


def _skip(c, article_id: str, reason: str) -> None:
    state.transition(c, article_id, "skipped", reason)


def _daily_cap_reached(source_id: str, cap: int) -> bool:
    with db.conn() as c:
        row = c.execute(
            """
            SELECT count(*) AS n
            FROM summary_versions sv
            JOIN article_revisions r ON r.id = sv.revision_id
            JOIN articles a ON a.id = r.article_id
            WHERE a.source_id = %s
              AND sv.created_at >= (now() AT TIME ZONE 'utc')::date
              AND sv.status <> 'superseded'
            """,
            (source_id,),
        ).fetchone()
    return int(row["n"]) >= cap


def _enqueue_publish(article_id: str) -> None:
    queue.enqueue("publish", {"article_id": article_id}, key=f"publish:{article_id}", priority=60)


def _publish_cards_allowed() -> bool:
    """Legacy behaviour (publish a card with whatever the item has) when completeness is not required."""
    return not (gate.requires_summary() or gate.requires_full_translation())


def text_chars(segments: list[dict[str, Any]]) -> int:
    """Characters of stored segment text — the unit ``[publication].max_chars`` is written in."""
    return sum(len(str(seg.get("text") or "")) for seg in segments)


def over_length_guard(segments: list[dict[str, Any]]) -> bool:
    """Throughput guard (ADR 0005): an over-long post must not eat the translation queue."""
    limit = gate.max_publication_chars()
    return bool(limit) and text_chars(segments) > limit


def offer_publish_or_withdraw(article_id: str, reason: str) -> bool:
    """Route a not-enriched item to the publisher only when publication still means something.

    Returns whether a publish job was enqueued. With the completeness policy on, an item that was
    never published simply stops here; one that is still on the site goes through the gate so the
    live snapshot is withdrawn quietly rather than left stranded.
    """
    if _publish_cards_allowed():
        _enqueue_publish(article_id)
        return True
    with db.conn() as c:
        live = c.execute("SELECT 1 FROM articles WHERE id = %s AND current_snapshot_id IS NOT NULL",
                         (article_id,)).fetchone()
    if live is not None:
        _enqueue_publish(article_id)
        return True
    logger.info("publication not offered", extra={"article_id": article_id, "reason": reason})
    return False


def _advance_to_enriching(article_id: str) -> None:
    with db.conn() as c:
        row = c.execute("SELECT status FROM articles WHERE id = %s", (article_id,)).fetchone()
        if row is None:
            raise PermanentError(f"article {article_id} vanished")
        if row["status"] == "extracted":
            state.transition(c, article_id, "screened")
        if row["status"] in ("extracted", "screened", "skipped"):
            # 'skipped' → 'enriching' covers an operator reprocess of a previously skipped item.
            state.transition(c, article_id, "enriching", "screen passed threshold")


@register("screen")
def handle(job: queue.Job) -> dict:
    article_id = job.payload.get("article_id")
    revision_id = job.payload.get("revision_id")
    if not article_id or not revision_id:
        raise PermanentError("screen payload needs article_id and revision_id")
    ctx = article_text.load_revision(revision_id)
    article, source, revision = ctx["article"], ctx["source"], ctx["revision"]
    if article["id"] != article_id:
        raise PermanentError(f"screen payload article {article_id} != revision owner {article['id']}")
    if article["status"] in {"withdrawn", "blocked", "superseded"}:
        return {"skipped": article["status"]}

    prompt = load("screen")
    chash = config_hash("classify", prompt.id)

    # Syndicated/near-duplicate copies stay linkable through article_relations but are never
    # enriched a second time (RNK-02: misleading duplicates excluded from ranking).
    if article.get("duplicate_of"):
        with db.conn() as c:
            _skip(c, article_id, f"duplicate_of:{article['duplicate_of']}")
        return {"skipped": "duplicate", "duplicate_of": article["duplicate_of"]}

    if prior := _already_screened(revision_id, chash):
        return {"already_screened": prior["id"]}

    # D-036: under the full-translation policy an excerpt can never be published (a teaser feed whose
    # page we cannot read); stop before spending a model call on it.
    if gate.requires_full_translation() and revision["extraction_scope"] == "feed_excerpt":
        with db.conn() as c:
            _skip(c, article_id, gate.EXCERPT_ONLY)
        offered = offer_publish_or_withdraw(article_id, gate.EXCERPT_ONLY)
        return {"skipped": gate.EXCERPT_ONLY, "publish_enqueued": offered}

    # Link-only / title-only: no model call; the source hint is the classification (SUM-02).
    if revision["extraction_scope"] == "title_only":
        hint = source.get("section_hint")
        _insert_results(
            revision_id, None,
            forms=["other"], source_relationship="unknown", topics=[],
            section=hint if hint in SECTIONS else None, has_stance=None, relevant=True, spam=False,
            evidence={"basis": "source_default", "config_hash": chash, "prompt_id": prompt.id},
        )
        offered = offer_publish_or_withdraw(article_id, "title_only")
        return {"skipped_model": "title_only", "section": hint if hint in SECTIONS else None,
                "publish_enqueued": offered}

    max_chars = int(_budget().get("stage_max_input_chars", DEFAULT_MODEL_INPUT_CHARS)) // 4
    block = article_text.segments_block(ctx["segments"], max_chars, article_id=article_id)
    user = render(
        prompt,
        source_name=source["name"],
        source_type=source["source_type"],
        published=_published_iso(article["published_at"]),
        title=revision["title"],
        article=block.text,
    )
    run_id, out, _result = run_model(
        stage="screen", role="classify", schema=ScreenOutput, prompt=prompt, user=user,
        article_id=article_id, revision_id=revision_id, input_artifact_ids=block.included_ids,
    )

    published = article["published_at"]
    is_archival = bool(article.get("is_archival")) or (
        published is not None
        and (datetime.now(UTC) - published).days > ranking.ARCHIVAL_AFTER_DAYS
    )
    dimensions: dict[str, Any] = {
        "depth": out.depth, "originality": out.originality, "relevance": out.relevance,
        "cross_cultural": out.cross_cultural, "evidence": out.evidence,
        "freshness": ranking.freshness_dimension(published, is_archival=is_archival),
        # D-036: only the front-page lead reads this; the weights below never include it
        "lead_appeal": out.lead_appeal,
    }
    rank_cfg = pipeline_config().get("ranking") or {}
    weights = {k: rank_cfg[k] for k in (*DIMENSIONS, "freshness") if k in rank_cfg}
    policy_version = str(rank_cfg.get("policy_version") or "rank-1")
    score = ranking.compute_score(dimensions, weights)

    _insert_results(
        revision_id, run_id,
        forms=out.forms, source_relationship=out.source_relationship, topics=out.topics,
        section=out.section, has_stance=out.has_stance, relevant=out.relevant, spam=out.spam,
        evidence={"rationale": out.rationale, "title_en": out.title_en, "config_hash": chash,
                  "prompt_id": prompt.id, "included_segments": len(block.included_ids),
                  "truncated": block.truncated},
        dimensions=dimensions, policy_version=policy_version, rationale=out.rationale, score=score,
    )

    if out.spam or not out.relevant:
        with db.conn() as c:
            _skip(c, article_id, "spam" if out.spam else "irrelevant")
        return {"skipped": "spam" if out.spam else "irrelevant", "score": score, "publish_enqueued": False}

    # Throughput guard before any expensive stage: a post longer than [publication].max_chars would
    # need dozens of translation chunks and hold a model slot the whole time (ADR 0005).
    if over_length_guard(ctx["segments"]):
        chars = text_chars(ctx["segments"])
        with db.conn() as c:
            _skip(c, article_id, "too_long")
        logger.info("screen skipped: over the length guard", extra={
            "article_id": article_id, "chars": chars, "max_chars": gate.max_publication_chars()})
        return {"skipped": "too_long", "chars": chars, "publish_enqueued": False}

    screen_score = score if score is not None else 0.0
    min_screen = float(_stage_cfg().get("enrich_min_screen", 0.35))
    cap = int(_stage_cfg().get("enrich_per_source_daily", 8))
    max_age_days = int(_stage_cfg().get("enrich_max_age_days", 0) or 0)
    reason: str | None = None
    if (max_age_days and article["published_at"] is not None
            and (datetime.now(UTC) - article["published_at"]).days > max_age_days):
        # A new source's first poll hands over its whole feed (one blog: 184 posts back to 2023); old
        # posts would spend the source's daily slots and land in the feeds with stale dates.
        reason = "too_old"
    elif screen_score < min_screen:
        reason = "below_threshold"
    elif _daily_cap_reached(article["source_id"], cap):
        reason = "daily_cap"
    if reason:
        with db.conn() as c:
            _skip(c, article_id, reason)
        # Under ADR 0005 a skipped item is simply not published (no link card); it only reaches the
        # gate when a live snapshot has to come down.
        offered = offer_publish_or_withdraw(article_id, reason)
        logger.info("screen skipped", extra={"article_id": article_id, "reason": reason})
        return {"skipped": reason, "score": screen_score, "publish_enqueued": offered}

    _advance_to_enriching(article_id)
    summarize_prompt = load("summarize")
    queue.enqueue(
        "summarize", {"article_id": article_id, "revision_id": revision_id},
        key=f"summarize:{article_id}:{revision_id}:{config_hash('summarize', summarize_prompt.id)}",
        resource=resource_for("summarize"), priority=50,
    )
    return {"screened": True, "score": score, "section": out.section, "forms": out.forms}
