"""Is the pipeline still publishing, and is work piling up behind it?

Stalled = the newest publication is older than ``[schedule] stall_alert_hours`` (default 4) while work has been
waiting in the queue for at least that long. Reported by ``/api/health`` and logged hourly by the trends job.

Backlogged = an *enrichment* job (summarize → review → translate → review → annotate → publish) has sat in
``queued`` for longer than ``[schedule].backlog_alert_hours`` (default 3). A slow trickle of publications never
trips ``publishing_stalled``, so this measures the wait itself (owner, 2026-12-01: ~150 screened stories waited a
full day behind a per-source cap and a single-slot reviewer and nobody noticed until Latest looked stale).
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from cain import db
from cain.config import pipeline_config

logger = logging.getLogger(__name__)

#: Job kinds whose queue time is a story waiting to be finished (discovery stages poll_source/extract/screen excluded).
ENRICHMENT_KINDS: tuple[str, ...] = (
    "summarize", "review_summary", "translate", "review_translation", "annotate", "publish",
)


def check(conn: Any | None = None) -> dict[str, Any]:
    sched = pipeline_config().get("schedule") or {}
    hours = float(sched.get("stall_alert_hours", 4))
    backlog_hours = float(sched.get("backlog_alert_hours", 3))

    def run(c: Any) -> dict[str, Any]:
        row = c.execute(
            "SELECT (SELECT max(published_at) FROM publication_snapshots) AS last_published_at, "
            "(SELECT extract(epoch FROM now() - min(created_at)) FROM jobs WHERE state = 'queued') AS oldest_queued_s"
        ).fetchone()
        last: datetime | None = row["last_published_at"]
        age_h = None
        if last is not None:
            age_h = float(c.execute("SELECT extract(epoch FROM now() - %s) / 3600.0 AS h", (last,)).fetchone()["h"])
        waiting = float(row["oldest_queued_s"] or 0) / 3600.0
        stalled = age_h is not None and age_h > hours and waiting > hours

        kinds = list(ENRICHMENT_KINDS)
        oldest = c.execute(
            "SELECT extract(epoch FROM now() - min(created_at)) / 3600.0 AS h FROM jobs "
            "WHERE state = 'queued' AND kind = ANY(%s)", (kinds,),
        ).fetchone()
        oldest_h = None if not oldest or oldest["h"] is None else round(float(oldest["h"]), 1)
        by_kind = {r["kind"]: int(r["n"]) for r in c.execute(
            "SELECT kind, count(*) AS n FROM jobs WHERE state = 'queued' AND kind = ANY(%s) GROUP BY kind",
            (kinds,),
        )}
        backlog_jobs = sum(by_kind.values())
        backlogged = oldest_h is not None and oldest_h > backlog_hours
        return {"last_published_at": last, "hours_since_publish": None if age_h is None else round(age_h, 1),
                "publishing_stalled": stalled, "stall_alert_hours": hours,
                "backlog_jobs": backlog_jobs, "backlog_oldest_h": oldest_h, "backlog_by_kind": by_kind,
                "backlogged": backlogged, "backlog_alert_hours": backlog_hours}

    if conn is not None:
        return run(conn)
    with db.conn() as c:
        return run(c)


def log_if_stalled() -> dict[str, Any]:
    state = check()
    if state["publishing_stalled"]:
        logger.warning("pipeline_stalled", extra={"hours_since_publish": state["hours_since_publish"],
                                                  "stall_alert_hours": state["stall_alert_hours"]})
    if state["backlogged"]:
        logger.warning("pipeline_backlogged", extra={"backlog_jobs": state["backlog_jobs"],
                                                     "backlog_oldest_h": state["backlog_oldest_h"],
                                                     "backlog_by_kind": state["backlog_by_kind"],
                                                     "backlog_alert_hours": state["backlog_alert_hours"]})
    return state
