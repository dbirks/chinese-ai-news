"""Hourly trend snapshots: cluster → score → synthesise → publish (§6.4 step 5, AC-11/12).

Clustering is committed first (it is durable evidence, never a public artefact), then the
snapshot row and its items are written together in one transaction, so readers never see half a
trending block. A synthesis failure is contained to the one item — it keeps a deterministic
heading built from the cluster label and no synthesis text (TREND-06), because inventing analysis
is worse than showing a bare source list. A *token budget* pause is not contained: it is systemic,
so it is re-raised, the run is recorded as a ``failed`` snapshot with that diagnostic, and the
queue parks the job until the budget window rolls over. If the job dies for any other reason the
same failed snapshot is recorded while the public API keeps serving the last published one
(TREND-07); nothing here pretends success.

There is no caching of synthesis across snapshots: each window is its own calculation and the
model call is recorded in ``processing_runs`` with its input hash, so re-running the same window
twice writes two runs and two equivalent snapshots (no duplicate work is claimed as a cache hit).

D-034 added two honest gates in front of the rail: clusters that are one product launch repeated by
several sources are dropped before synthesis (:func:`cain.trends.cluster.single_release_only`), and a
cluster the model answers ``is_trend: false`` to is dropped after it — ranks are numbered over what
is left, and when nothing is left the snapshot is ``empty``, so the API serves an empty list rather
than a padded rail.

D-034 also added the **theme pass** (:mod:`cain.trends.themes`): clustering can only group articles
that share one event or entity, which in production left ~190 single-article clusters and an empty
rail. The theme pass asks the model, once per snapshot, for themes developing across *different*
stories in a week of published articles. Rail order is themes first (in the model's own order), then
the qualifying event clusters, skipping a cluster whose articles are all already shown under the
themes (it is the same story told twice), capped at ``[trends].max_items``. A theme item carries
``cluster_id`` NULL and kind ``'topic'``; the snapshot is ``empty`` only when *both* passes came up
empty, and a theme-pass failure never fakes a theme — the cluster path still runs on its own.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from cain import db, ids, log
from cain.config import pipeline_config
from cain.db import Jsonb
from cain.jobs.runner import BudgetPaused
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import TrendSynthesisOutput
from cain.prompts import load as load_prompt
from cain.prompts import render, wrap_untrusted
from cain.trends import cluster as clustering
from cain.trends import score as scoring
from cain.trends import themes

logger = log.get("trends.snapshot")

__all__ = ["compute", "window_hours_default"]

MAX_SYNTHESIS_MEMBERS = 12
DIAGNOSTIC_LIMIT = 2000
DEFAULT_WINDOW_HOURS = 72


def _cfg() -> dict[str, Any]:
    return pipeline_config().get("trends") or {}


def window_hours_default() -> int:
    window = _cfg().get("default_window_hours", DEFAULT_WINDOW_HOURS)
    try:
        return int(window)
    except (TypeError, ValueError):
        return DEFAULT_WINDOW_HOURS


def algorithm_version() -> str:
    return str(_cfg().get("algorithm_version") or "trend-1")


def max_items() -> int:
    try:
        return max(1, int(_cfg().get("max_items", 8)))
    except (TypeError, ValueError):
        return 8


def set_state(key: str, value: dict[str, Any]) -> None:
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO kv_state (key, value, updated_at) VALUES (%s, %s, now())
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
            """,
            (key, Jsonb(value)),
        )


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z") if moment else None


def _synthesis_input(state: dict[str, Any]) -> str:
    """The summaries the synthesis may be grounded in (untrusted, delimited — SEC-01)."""
    members = sorted(
        state["mentions"], key=lambda r: r["effective_at"] or datetime.min.replace(tzinfo=UTC), reverse=True
    )[:MAX_SYNTHESIS_MEMBERS]
    blocks: list[str] = []
    for row in members:
        claims = [
            f"- {claim.get('text')} [{claim.get('claim_type')}]"
            for claim in (row["data"].get("tldr") or [])
            if claim.get("text")
        ]
        date = _iso(row["effective_at"]) or "date unknown"
        body = "\n".join(claims) or f"- summary title: {row['title_en']}"
        text = f"Source: {row['source_name']} ({row['source_type']}); published: {date}\n{body}"
        blocks.append(wrap_untrusted(f"{row['article_id']}|{row['summary_id']}", text))
    return "\n\n".join(blocks)


def _heading(state: dict[str, Any]) -> str:
    """Deterministic heading for a cluster, never an invented one (TREND-06).

    Prefer the reviewed English headline of its most recent member article (readable, and already checked);
    fall back to the cluster label only when no member has one.
    """
    members = sorted(
        state.get("mentions") or [],
        key=lambda r: r.get("effective_at") or datetime.min.replace(tzinfo=UTC), reverse=True,
    )
    for row in members:
        title = (row.get("title_en") or "").strip()
        if title:
            return title[:120]
    return (state.get("label") or f"Cluster {state['id']}")[:120]


def _synthesize(state: dict[str, Any], prompt: Any) -> tuple[str | None, dict[str, Any]]:
    """Returns (run_id, {title_en, title_zh, synthesis, is_trend}); synthesis None on *any* failure.

    The fallback title is the deterministic cluster label, so a dead model still yields an
    explainable heading plus its source list rather than invented analysis (TREND-06). A failure is
    never read as "no theme": ``is_trend`` defaults to True in the fallback, because the honest
    statement about a cluster the model could not judge is the one the deterministic path writes.
    """
    try:
        user = render(prompt, kind=state["kind"], summaries=_synthesis_input(state))
        run_id, data, _result = run_model(
            stage="trend_synthesis",
            role="trend_synthesis",
            schema=TrendSynthesisOutput,
            prompt=prompt,
            user=user,
            input_artifact_ids=[row["summary_id"] for row in state["mentions"] if row["summary_id"]],
        )
        return run_id, {
            "title_en": data.title_en,
            "title_zh": data.title_zh,
            "synthesis": data.synthesis,
            "is_trend": data.is_trend,
        }
    except BudgetPaused:
        raise  # a paused budget affects every item; retry the whole window later (PIPE-07)
    except Exception as exc:  # noqa: BLE001 - TREND-06: fall back, never fail the block
        logger.warning(
            "trend_synthesis_failed",
            extra={"cluster_id": state["id"], "error": type(exc).__name__, "detail": str(exc)[:300]},
        )
        return None, {"title_en": _heading(state), "title_zh": None, "synthesis": None, "is_trend": True}


def _publishable_ids(state: dict[str, Any]) -> list[str]:
    rows = sorted(state["mentions"], key=lambda r: r["effective_at"] or datetime.min.replace(tzinfo=UTC),
                  reverse=True)
    return [row["article_id"] for row in rows]


def _strong(row: dict[str, Any]) -> bool:
    return (
        row["relationship"] in clustering.PRIMARY_RELATIONSHIPS
        and not row["is_rumor"]
    )


def _compute(window_hours: int, now: datetime) -> dict[str, Any]:
    with db.conn() as c:
        detail = clustering.assign_detailed(c, window_hours, now=now)
    states = detail["clusters"]

    candidates: list[dict[str, Any]] = []
    for state in states:
        members = [dict(row, strong_evidence=_strong(row)) for row in state["members"]]
        result = scoring.score_cluster(
            members=members,
            window_hours=window_hours,
            now=now,
            has_primary=state["has_primary"],
            renewed_discussion=state["renewed_discussion"],
            rumor_only=state["rumor_only"],
            independent_groups=state["independent_groups"],
            total_mentions=state["total_mentions"],
        )
        result["cluster"] = state
        candidates.append(result)

    eligible = [
        item for item in candidates
        if item["qualifies"] and not item["cluster"]["stale_discovery"] and item["total_mentions"] > 0
        # D-034: one launch repeated by several sources is a story, not a theme (see the rule docstring).
        and not clustering.single_release_only(item["cluster"]["mentions"])
    ]
    eligible.sort(key=lambda item: (-item["score"], -item["total_mentions"], item["cluster"]["id"]))

    # D-034: the theme pass runs **once** per compute, across different stories rather than inside one
    # cluster. A model failure costs the rail its themes (logged), never a fabricated one; a token
    # budget pause is systemic and re-raised by themes.compute.
    theme_pass = themes.compute(now=now)
    theme_rows = themes.item_rows(theme_pass["themes"], theme_pass["run_id"], now)
    themed_ids = {article_id for row in theme_rows for article_id in row["article_ids"]}

    # Themes hold the rail first (model order); an event cluster whose articles are all already under a
    # theme (any of them — the reader has seen every one of them) tells the same story twice, so it is
    # skipped, and the whole rail stays under max_items.
    room = max(0, max_items() - len(theme_rows))
    chosen: list[dict[str, Any]] = []
    inside_theme: list[str] = []
    for item in eligible:
        members = set(_publishable_ids(item["cluster"]))
        if members and members <= themed_ids:
            inside_theme.append(item["cluster"]["id"])
            logger.info("trend_cluster_inside_theme", extra={"cluster_id": item["cluster"]["id"]})
            continue
        if len(chosen) < room:
            chosen.append(item)

    outputs: list[dict[str, Any]] = []
    rejected: list[str] = []
    prompt = load_prompt("trend_synthesis") if chosen else None
    for item in chosen:
        run_id, synthesis = _synthesize(item["cluster"], prompt)
        if not synthesis["is_trend"]:
            # The model judged the articles and found no theme connecting them: drop the cluster
            # rather than pad the rail (D-034) — the reader sees fewer, better trends or none.
            rejected.append(item["cluster"]["id"])
            logger.info("trend_cluster_rejected", extra={"cluster_id": item["cluster"]["id"],
                                                        "reason": "is_trend=false"})
            continue
        state, result = item["cluster"], item
        outputs.append({
            "item": item,
            "row": {
                "id": ids.new_id("tri"),
                "cluster_id": state["id"],
                "kind": state["kind"],
                "label": result["label"],
                "title_en": (synthesis["title_en"] or _heading(state))[:120],
                "title_zh": synthesis["title_zh"],
                "synthesis": synthesis["synthesis"],
                "synthesis_run_id": run_id,
                "score": result["score"],
                "components": result["components"],
                "independent_sources": result["independent_sources"],
                "total_mentions": result["total_mentions"],
                "first_seen_at": result["first_seen_at"],
                "last_seen_at": result["last_seen_at"],
                "article_ids": _publishable_ids(state),
            },
        })

    # themes first (model order), then the surviving event clusters (already score-ordered)
    rail: list[dict[str, Any]] = [
        {"row": row, "cluster": None} for row in theme_rows
    ] + [{"row": out["row"], "cluster": out["item"]["cluster"]} for out in outputs]

    status = "published" if rail else "empty"
    snapshot_id = ids.new_id("trs")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO trend_snapshots (id, calculated_at, window_hours, algorithm_version, status)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (snapshot_id, now, window_hours, algorithm_version(), status),
        )
        for rank, entry in enumerate(rail, start=1):
            row = entry["row"]
            c.execute(
                """
                INSERT INTO trend_items
                    (id, snapshot_id, cluster_id, rank, kind, label, title_en, title_zh, synthesis,
                     synthesis_run_id, score, components, independent_sources, total_mentions,
                     first_seen_at, last_seen_at, article_ids)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    row["id"], snapshot_id, row["cluster_id"], rank, row["kind"], row["label"],
                    row["title_en"], row["title_zh"], row["synthesis"], row["synthesis_run_id"],
                    row["score"], Jsonb(row["components"]), row["independent_sources"],
                    row["total_mentions"], row["first_seen_at"], row["last_seen_at"], row["article_ids"],
                ),
            )
    return {
        "snapshot_id": snapshot_id,
        "status": status,
        "window_hours": window_hours,
        "algorithm_version": algorithm_version(),
        "calculated_at": now,
        "clusters": len(states),
        "eligible": len(eligible),
        "rejected": len(rejected),
        "themes": len(theme_rows),
        "theme_articles": theme_pass["articles"],
        **({"theme_note": theme_pass["note"]} if theme_pass.get("note") else {}),
        "inside_theme": len(inside_theme),
        "items": _item_summary(rail),
        "evidence": len(detail["evidence"]),
    }


def _item_summary(rail: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rail as the job result and the admin views read it (themes first, then clusters)."""
    summary = []
    for rank, entry in enumerate(rail, start=1):
        row, cluster = entry["row"], entry["cluster"]
        summary.append({
            "rank": rank,
            "cluster_id": row["cluster_id"],
            "kind": row["kind"],
            "label": row["label"],
            "confirmation": cluster["confirmation"] if cluster else None,
            "title_en": row["title_en"],
            "synthesis": row["synthesis"],
            "score": row["score"],
            "components": row["components"],
            "independent_sources": row["independent_sources"],
            "total_mentions": row["total_mentions"],
            "article_ids": row["article_ids"],
        })
    return summary


def compute(window_hours: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    """One trend calculation → a published/empty snapshot; re-raises after recording a failure."""
    window = int(window_hours) if window_hours else window_hours_default()
    moment = now or datetime.now(UTC)
    try:
        result = _compute(window, moment)
    except Exception as exc:
        diagnostics = f"{type(exc).__name__}: {exc}"[:DIAGNOSTIC_LIMIT]
        failed_id = ids.new_id("trs")
        try:
            with db.conn() as c:
                c.execute(
                    """
                    INSERT INTO trend_snapshots (id, calculated_at, window_hours, algorithm_version,
                                                status, diagnostics)
                    VALUES (%s, %s, %s, %s, 'failed', %s)
                    """,
                    (failed_id, datetime.now(UTC), window, algorithm_version(), diagnostics),
                )
        except Exception:  # the failure record must not mask the original error
            logger.exception("could not record the failed trend snapshot")
        set_state("last_trend_run", {
            "status": "failed", "snapshot_id": failed_id, "window_hours": window,
            "calculated_at": _iso(datetime.now(UTC)), "diagnostics": diagnostics,
        })
        logger.error("trend computation failed", extra={"window_hours": window, "error": diagnostics})
        raise
    result["calculated_at"] = _iso(moment)
    set_state("last_trend_run", {
        "status": result["status"], "snapshot_id": result["snapshot_id"],
        "window_hours": window, "items": len(result["items"]),
        "calculated_at": result["calculated_at"],
    })
    logger.info(
        "trend snapshot",
        extra={"snapshot_id": result["snapshot_id"], "status": result["status"],
               "items": len(result["items"]), "window_hours": window},
    )
    return result
