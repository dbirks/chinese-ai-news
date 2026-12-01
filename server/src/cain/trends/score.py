"""Explainable trend scoring (TREND-05, spec §6.4).

Five bounded components, each 0..1, combined with the configurable weights in
``config/pipeline.toml`` ``[trends].weights`` (default 0.30 I + 0.25 B + 0.20 M + 0.15 F + 0.10 E):

``I`` independent evidence: ``log1p(groups) / log1p(10)``, capped at 1
``B`` breadth across independent source groups: ``groups / 5``, capped at 1
``M`` momentum against baseline: recent half-window vs previous half-window with +1 smoothing,
    mapped through ``min(1, log2(ratio + 1) / 3)`` so a 7× jump saturates but nothing overshoots
``F`` freshness: recency of the newest member, 1 at 0 h → 0 at the window end
``E`` evidence quality: share of members that report from their own institutional position,
    original reporting or firsthand attendance (0 for rumour-only clusters)

Scores use the *source publication/event time*, never pipeline processing time (§6.4 step 4).
Every input and the resulting breakdown is returned so the API and the admin views can answer
"why did this trend, and why at this rank".
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

from cain.config import pipeline_config

__all__ = [
    "DEFAULT_WEIGHTS",
    "MIN_ARTICLES_DEFAULT",
    "MIN_INDEPENDENT_DEFAULT",
    "labels",
    "min_articles",
    "min_independent_sources",
    "qualifies",
    "score_cluster",
    "weights",
]

DEFAULT_WEIGHTS: dict[str, float] = {"I": 0.30, "B": 0.25, "M": 0.20, "F": 0.15, "E": 0.10}
INDEPENDENT_CAP = 10  # I saturates here
BREADTH_CAP = 5  # B saturates here
MOMENTUM_SATURATION = 3.0  # log2(ratio+1) reaching 3 → M = 1
EMERGING_MAX_AGE = timedelta(hours=24)
MIN_INDEPENDENT_DEFAULT = 2
MIN_ARTICLES_DEFAULT = 3

_HOURS = 3600.0


def weights() -> dict[str, float]:
    """Component weights from ``[trends].weights``; a missing/garbage table falls back to §6.4."""
    table = (pipeline_config().get("trends") or {}).get("weights") or {}
    out = dict(DEFAULT_WEIGHTS)
    for key, default in DEFAULT_WEIGHTS.items():
        try:
            out[key] = float(table.get(key, default))
        except (TypeError, ValueError):
            out[key] = default
    total = sum(out.values())
    if total <= 0:
        return dict(DEFAULT_WEIGHTS)
    return {k: v / total for k, v in out.items()}


def min_independent_sources() -> int:
    try:
        return int((pipeline_config().get("trends") or {}).get("min_independent_sources",
                                                              MIN_INDEPENDENT_DEFAULT))
    except (TypeError, ValueError):
        return MIN_INDEPENDENT_DEFAULT


def min_articles() -> int:
    """``[trends].min_articles`` (D-034): how many window articles a theme needs."""
    try:
        return max(1, int((pipeline_config().get("trends") or {}).get("min_articles",
                                                                     MIN_ARTICLES_DEFAULT)))
    except (TypeError, ValueError):
        return MIN_ARTICLES_DEFAULT


def _hours_ago(moment: datetime, now: datetime) -> float:
    return max(0.0, (now - moment).total_seconds() / _HOURS)


def _independent(groups: int) -> float:
    return min(1.0, math.log1p(groups) / math.log1p(INDEPENDENT_CAP))


def _breadth(groups: int) -> float:
    return min(1.0, groups / BREADTH_CAP)


def _momentum(recent: int, previous: int) -> float:
    ratio = (recent + 1) / (previous + 1)
    return min(1.0, math.log2(ratio + 1.0) / MOMENTUM_SATURATION)


def _freshness(newest: datetime | None, now: datetime, window_hours: int) -> float:
    if newest is None:  # no stated publication date: we cannot claim it is fresh
        return 0.0
    age = _hours_ago(newest, now)
    if window_hours <= 0:
        return 1.0
    return max(0.0, min(1.0, 1.0 - age / window_hours))


def _quality(rows: list[dict[str, Any]], rumor_only: bool) -> float:
    if not rows or rumor_only:
        return 0.0
    strong = sum(1 for r in rows if r.get("strong_evidence"))
    return strong / len(rows)


def qualifies(
    independent: int,
    articles: int | None = None,
    *,
    minimum: int | None = None,
    articles_minimum: int | None = None,
) -> bool:
    """Minimum evidence threshold (§6.4 step 3, D-034).

    A trend is a theme developing across the sources, so it needs ``min_independent_sources``
    distinct independent groups **and** ``min_articles`` articles in the window (syndicated copies
    count as articles; they never count as a group). Since D-034 there is **no** single-source
    exception any more — a lone lab announcement, however primary, is one source talking and is
    published in its section column instead of the trending rail; the rail never shows a trend with
    fewer than two sources. ``articles`` may be None (callers that only ask about groups), in which
    case the article floor is not evaluated.
    """
    floor = min_independent_sources() if minimum is None else minimum
    if independent < floor:
        return False
    if articles is None:
        return True
    floor_articles = min_articles() if articles_minimum is None else articles_minimum
    return articles >= floor_articles


def labels(
    *,
    has_primary: bool,
    independent: int,
    renewed_discussion: bool,
    first_seen: datetime | None,
    now: datetime,
) -> str:
    """Item label: single_source | renewed_discussion | emerging | established (TREND-05/07)."""
    if has_primary and independent == 1:
        return "single_source"
    if renewed_discussion:
        return "renewed_discussion"
    if first_seen is not None and (now - first_seen) <= EMERGING_MAX_AGE:
        return "emerging"
    return "established"


def score_cluster(
    *,
    members: list[dict[str, Any]],
    window_hours: int,
    now: datetime,
    has_primary: bool = False,
    renewed_discussion: bool = False,
    rumor_only: bool = False,
    independent_groups: set[str] | None = None,
    total_mentions: int | None = None,
) -> dict[str, Any]:
    """Score one cluster from its independent member rows (each needs ``effective_at``).

    ``members`` are the *independent* evidence rows (syndicated copies and editor-excluded items
    must already be filtered out); ``total_mentions`` counts every public mention including copies.
    Returns ``{score, components, independent_sources, total_mentions, label, qualifies,
    first_seen_at, last_seen_at}``.
    """
    groups = independent_groups or {m.get("independent_group") or m["article_id"] for m in members}
    independent = len(groups)
    total = len(members) if total_mentions is None else int(total_mentions)

    # §6.4 step 4: score on publication/event time. Members with no stated date fell back to
    # discovery time and therefore contribute no freshness of their own (TREND-02).
    dated = [m["effective_at"] for m in members if m.get("effective_at") is not None and m.get("has_date", True)]
    all_times = [m["effective_at"] for m in members if m.get("effective_at") is not None]
    undated = [m for m in members if not m.get("has_date", True)]
    first_seen = min(all_times) if all_times else None
    last_seen = max(dated) if dated else None

    half = window_hours / 2.0
    recent = sum(1 for t in dated if _hours_ago(t, now) <= half)
    previous = sum(1 for t in dated if half < _hours_ago(t, now) <= window_hours)

    components = {
        "I": round(_independent(independent), 4),
        "B": round(_breadth(independent), 4),
        "M": round(_momentum(recent, previous), 4),
        "F": round(_freshness(last_seen, now, window_hours), 4),
        "E": round(_quality(members, rumor_only), 4),
    }
    w = weights()
    score = round(sum(components[key] * w[key] for key in components), 4)

    return {
        "score": score,
        "components": components,
        "independent_sources": independent,
        "total_mentions": total,
        "first_seen_at": first_seen,
        "last_seen_at": last_seen,
        "label": labels(
            has_primary=has_primary, independent=independent,
            renewed_discussion=renewed_discussion, first_seen=first_seen, now=now,
        ),
        "qualifies": qualifies(independent, total),
        "recent_count": recent,
        "previous_count": previous,
        "undated_members": len(undated),
        "weights": w,
    }
