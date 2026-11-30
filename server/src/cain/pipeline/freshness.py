"""Is the pipeline still publishing? (owner, 2026-11-30: an inkling outage stalled the front page for ~10 h unnoticed.)

Stalled = the newest publication is older than ``[schedule] stall_alert_hours`` (default 4) while work has been
waiting in the queue for at least that long. Reported by ``/api/health`` and logged hourly by the trends job.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from cain import db
from cain.config import pipeline_config

logger = logging.getLogger(__name__)


def check(conn: Any | None = None) -> dict[str, Any]:
    hours = float((pipeline_config().get("schedule") or {}).get("stall_alert_hours", 4))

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
        return {"last_published_at": last, "hours_since_publish": None if age_h is None else round(age_h, 1),
                "publishing_stalled": stalled, "stall_alert_hours": hours}

    if conn is not None:
        return run(conn)
    with db.conn() as c:
        return run(c)


def log_if_stalled() -> dict[str, Any]:
    state = check()
    if state["publishing_stalled"]:
        logger.warning("pipeline_stalled", extra={"hours_since_publish": state["hours_since_publish"],
                                                  "stall_alert_hours": state["stall_alert_hours"]})
    return state
