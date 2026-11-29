"""`reconcile` job handler (PIPE-08, ARCHITECTURE §4): the daily consistency sweep.

Four things the rest of the pipeline can assume are *not* automatically true:

1. **Stalled leases** — a worker that died mid-job must not hold a job forever
   (:func:`cain.jobs.queue.reap_expired`).
2. **Source health** (SRC-02) — a source whose last successful poll is older than three poll
   intervals is broken or ignored, and operators need one place to see that
   (``kv_state['source_health']``).
3. **Published artefacts that no longer deserve to be public** — an article withdrawn behind our
   back, or a source whose rights basis was downgraded to ``link_only`` while its snapshot still
   carries a summary/excerpt, must be re-run through the publication gate. The gate, not this
   sweep, decides the resulting mode; we only trigger a republish.
4. **Retention windows (RIGHTS-04)** — stored page text the source never allowed us to republish,
   and raw diagnostics from old run failures, are pruned by :mod:`cain.admin.retention`. The sweep
   is the scheduled half of that workflow; ``cain retention prune`` is the manual one.

The publish stage is imported lazily: it is owned by another worker, and when it is not present
yet the sweep counts the affected snapshots as ``revalidate.pending`` and says so honestly in
``kv_state['reconcile']`` instead of pretending it fixed them.
"""
from __future__ import annotations

import importlib
from datetime import UTC, datetime
from typing import Any

from cain import db, log
from cain.db import Jsonb
from cain.jobs import queue
from cain.jobs.queue import Job
from cain.jobs.runner import register

logger = log.get("pipeline.reconcile")

__all__ = ["handle", "retention_summary", "snapshots_to_revalidate", "stale_sources"]

#: how much older than its own interval a source may go without success before it is 'stale'
STALE_FACTOR = 3
DEAD_JOB_WINDOW_HOURS = 24
DIAGNOSTIC_LIMIT = 400  # kept out of the kv row so the sweep stays inspectable, not huge

_STALE_SOURCES_SQL = """
    SELECT id, name, poll_interval_s, last_success_at, created_at,
           EXTRACT(EPOCH FROM (now() - coalesce(last_success_at, created_at)))::bigint AS age_s,
           coalesce(last_success_at, created_at) AS measured_from
    FROM sources
    WHERE enabled
      AND now() - coalesce(last_success_at, created_at)
          > make_interval(secs => GREATEST(poll_interval_s, 1) * %s)
    ORDER BY id
"""

_REVALIDATE_SQL = """
    SELECT ps.id AS snapshot_id, ps.article_id, ps.mode AS snapshot_mode, s.rights_mode
    FROM publication_snapshots ps
    JOIN articles a ON a.id = ps.article_id
    JOIN sources s ON s.id = a.source_id
    WHERE ps.withdrawn_at IS NULL
      AND a.current_snapshot_id = ps.id
      AND (a.status IN ('withdrawn', 'blocked')
           OR (s.rights_mode = 'link_only' AND ps.mode <> 'link_only'))
    ORDER BY ps.id
"""


def set_state(key: str, value: dict[str, Any]) -> None:
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO kv_state (key, value, updated_at) VALUES (%s, %s, now())
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
            """,
            (key, Jsonb(value)),
        )


def stale_sources() -> list[dict[str, Any]]:
    """Enabled sources with a known last success that is older than 3× their poll interval."""
    with db.conn() as c:
        rows = c.execute(_STALE_SOURCES_SQL, (STALE_FACTOR,)).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        interval = max(int(row["poll_interval_s"] or 0), 1)
        age = int(row["age_s"] or 0)
        out.append(
            {
                "source_id": row["id"],
                "name": row["name"],
                "poll_interval_s": interval,
                "last_success_at": row["last_success_at"].astimezone(UTC).isoformat()
                if row["last_success_at"] else None,
                "measured_from": row["measured_from"].astimezone(UTC).isoformat(),
                "age_s": age,
                "ratio": round(age / interval, 2),
                "never_succeeded": row["last_success_at"] is None,
            }
        )
    return out


def _reason(row: dict[str, Any]) -> str:
    return "rights_downgraded" if row["rights_mode"] == "link_only" else "article_withdrawn"


def snapshots_to_revalidate() -> list[dict[str, Any]]:
    """Current, non-withdrawn snapshots whose article was withdrawn or whose rights shrank."""
    with db.conn() as c:
        rows = c.execute(_REVALIDATE_SQL).fetchall()
    return [
        {
            "snapshot_id": r["snapshot_id"],
            "article_id": r["article_id"],
            "snapshot_mode": r["snapshot_mode"],
            "rights_mode": r["rights_mode"],
            "reason": _reason(r),
        }
        for r in rows
    ]


def _revalidate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Re-run publication for affected articles through whatever publish stage exists."""
    result = {"attempts": 0, "published": 0, "errors": [], "module_available": True}
    if not rows:
        return result
    try:
        module = importlib.import_module("cain.publish.snapshot")
    except ImportError:
        module = None
    publish = getattr(module, "publish", None) if module is not None else None
    if publish is None:
        result["module_available"] = False
        logger.warning("publish stage not importable; revalidation left pending",
                       extra={"pending": len(rows)})
        return result
    for row in rows:
        result["attempts"] += 1
        try:
            publish(row["article_id"])
            result["published"] += 1
        except Exception as exc:  # noqa: BLE001 - one bad article must not stop the sweep
            message = f"{row['article_id']}: {type(exc).__name__}: {exc}"[:DIAGNOSTIC_LIMIT]
            result["errors"].append(message)
            logger.error("revalidate publish failed", extra={"article_id": row["article_id"],
                                                            "error": message})
    return result


def _dead_jobs() -> int:
    with db.conn() as c:
        row = c.execute(
            """
            SELECT count(*) AS n FROM jobs
            WHERE state = 'dead' AND coalesce(finished_at, updated_at) >= now() - make_interval(hours => %s)
            """,
            (DEAD_JOB_WINDOW_HOURS,),
        ).fetchone()
    return int(row["n"])


def retention_summary() -> dict[str, Any]:
    """Apply the retention windows; a failure here must not abort the rest of the sweep."""
    from cain.admin import retention  # deferred: the sweep is a job, the admin layer owns retention

    try:
        return retention.prune()
    except Exception as exc:  # noqa: BLE001 - reported honestly instead of silently skipped
        logger.error("retention prune failed", extra={"error": f"{type(exc).__name__}: {exc}"})
        return {"error": f"{type(exc).__name__}: {exc}", "revisions_cleared": 0,
                "segments_cleared": 0, "diagnostics_cleared": 0}


@register("reconcile")
def handle(job: Job) -> dict[str, Any]:
    reaped = queue.reap_expired()
    stale = stale_sources()
    rows = snapshots_to_revalidate()
    revalidation = _revalidate(rows)
    retention = retention_summary()
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO kv_state (key, value, updated_at) VALUES ('source_health', %s, now())
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
            """,
            (Jsonb({"checked_at": datetime.now(UTC).isoformat(), "stale": stale,
                    "stale_count": len(stale)}),),
        )
    dead_jobs = _dead_jobs()
    summary = {
        "checked_at": datetime.now(UTC).isoformat(),
        "reaped": reaped,
        "stale_sources": stale,
        "revalidate": {
            "affected": len(rows),
            "reasons": [row["reason"] for row in rows],
            **revalidation,
            "pending": 0 if revalidation["module_available"] else len(rows),
        },
        "dead_jobs_24h": dead_jobs,
        "retention": retention,
    }
    set_state("reconcile", summary)
    logger.info("reconcile", extra={k: v for k, v in summary.items() if k != "revalidate"})
    return summary
