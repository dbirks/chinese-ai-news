"""Screening score computation (RNK-01/RNK-02, ARCHITECTURE §4 [ranking]).

The cheap model supplies the subjective dimensions (depth, originality, relevance,
cross_cultural, evidence); **freshness is computed here, not by the model** — a model cannot
know when "now" is, and an unknown publication date stays unknown (ING-05) rather than becoming
an arbitrary zero. Missing dimensions are dropped and the remaining weights renormalized, so a
partially-answered rubric still ranks reproducibly; below three known dimensions the score is
None (insufficient data), never a fabricated number (RNK-01).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

__all__ = ["ARCHIVAL_AFTER_DAYS", "FRESHNESS_FLOOR", "compute_score", "freshness_dimension"]

FRESHNESS_FLOOR = 0.2  # value at 14 days and after (a floor, not a cliff: old ≠ worthless)
FRESHNESS_DECAY_DAYS = 14
ARCHIVAL_AFTER_DAYS = 90
MIN_KNOWN_DIMENSIONS = 3


def freshness_dimension(
    published_at: datetime | None,
    *,
    is_archival: bool = False,
    now: datetime | None = None,
) -> float | None:
    """1.0 within 24h, linear decay to 0.2 at 14 days, 0.2 after.

    None (unknown, excluded from the score) when the publication date is unknown or the piece is
    archival (published more than 90 days ago) — an old essay gets *no* freshness signal, not a
    penalty (AC-05).
    """
    if published_at is None:
        return None
    if is_archival:
        return None
    moment = now or datetime.now(UTC)
    if published_at.tzinfo is None:  # defensive: DB rows are timestamptz/UTC already
        published_at = published_at.replace(tzinfo=UTC)
    age = moment - published_at
    if age <= timedelta(hours=24):
        return 1.0
    days = age.total_seconds() / 86400.0
    if days >= FRESHNESS_DECAY_DAYS:
        return FRESHNESS_FLOOR
    value = 1.0 - (1.0 - FRESHNESS_FLOOR) * (days - 1.0) / (FRESHNESS_DECAY_DAYS - 1.0)
    return max(FRESHNESS_FLOOR, min(1.0, value))


def compute_score(dimensions: dict[str, Any], weights: dict[str, Any]) -> float | None:
    """Weighted mean over the NON-null dimensions, weights renormalized (RNK-01).

    Returns None when fewer than three dimensions are known or none carries weight — the caller
    stores the row with ``score = NULL`` and treats the item as unranked.
    """
    known = {
        k: float(v)
        for k, v in dimensions.items()
        if v is not None and k in weights and _num(weights[k]) > 0
    }
    if len(known) < MIN_KNOWN_DIMENSIONS:
        return None
    total_w = sum(_num(weights[k]) for k in known)
    if total_w <= 0:
        return None
    score = sum(known[k] * _num(weights[k]) for k in known) / total_w
    return max(0.0, min(1.0, score))


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
