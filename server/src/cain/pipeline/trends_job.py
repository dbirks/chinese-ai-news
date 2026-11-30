"""`trends` job handler (ARCHITECTURE §4): hourly explainable trend snapshots.

Payload ``{}`` uses ``[trends].default_window_hours``; ``{"window": 24}`` computes one of the
configured sliding windows. The handler returns the snapshot summary so the queue stores it in
``jobs.result`` for the admin jobs view. A failure is recorded as a failed snapshot by
:func:`cain.trends.snapshot.compute` and then re-raised, so the queue retries with backoff while
the public API keeps serving the last published block (TREND-07).
"""
from __future__ import annotations

from typing import Any

from cain.jobs.queue import Job
from cain.jobs.runner import register
from cain.trends import snapshot

__all__ = ["handle"]


@register("trends")
def handle(job: Job) -> dict[str, Any]:
    window = (job.payload or {}).get("window")
    from cain.pipeline import freshness

    freshness.log_if_stalled()  # hourly: say so in the logs when nothing has been published for hours
    return snapshot.compute(None if window is None else int(window))
