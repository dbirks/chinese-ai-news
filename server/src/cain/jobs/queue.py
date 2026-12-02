"""Durable Postgres job queue (ARCHITECTURE §4).

All state lives in the ``jobs`` / ``job_attempts`` tables; workers claim with FOR UPDATE SKIP
LOCKED, hold a lease, and report complete/fail. Resource buckets (``model:inkling``,
``host:<h>``, ``fetch``…) are enforced at claim time: the running count for a bucket is taken
under a transaction-scoped advisory lock so concurrent claimers can never exceed the limit.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, log

logger = log.get("jobs.queue")

__all__ = [
    "Job",
    "backoff",
    "cancel",
    "claim",
    "complete",
    "enqueue",
    "fail",
    "heartbeat",
    "reap_expired",
    "retry",
    "stats",
]

BACKOFF_BASE_S = 30
BACKOFF_CAP_S = 3600
MAX_CANDIDATES = 50  # how many queued candidates one claim examines before giving up
BUDGET_PAUSE = timedelta(minutes=15)
OUTAGE_PAUSE = timedelta(minutes=5)  # cluster DNS down: wait it out without using attempts
ERROR_TRUNCATE = 2000
ERROR_CLASSES = frozenset({"transient", "permanent", "budget", "rights", "throttled", "outage"})


@dataclass
class Job:
    id: int
    kind: str
    payload: dict
    resource: str | None
    priority: int
    attempts: int
    max_attempts: int
    idempotency_key: str
    lease_owner: str | None


def _now() -> datetime:
    return datetime.now(UTC)


def _job_from_row(row: dict) -> Job:
    return Job(
        id=row["id"],
        kind=row["kind"],
        payload=row["payload"] or {},
        resource=row["resource"],
        priority=row["priority"],
        attempts=row["attempts"],
        max_attempts=row["max_attempts"],
        idempotency_key=row["idempotency_key"],
        lease_owner=row["lease_owner"],
    )


def enqueue(
    kind: str,
    payload: dict,
    *,
    key: str,
    resource: str | None = None,
    priority: int = 50,
    run_after: datetime | None = None,
    max_attempts: int = 5,
    depends_on: list[int] | None = None,
) -> int | None:
    """Insert a queued job; returns its id, or None when ``key`` already exists (PIPE-02).

    The stored priority is ``priority`` plus the stage boost from ``[stage_priority]`` in
    pipeline.toml, so later pipeline stages drain before new items start (finish articles first).
    """
    priority = priority + _stage_boost(kind)
    with db.conn() as c:
        row = c.execute(
            """
            INSERT INTO jobs (kind, idempotency_key, payload, resource, priority, run_after,
                              max_attempts, depends_on)
            VALUES (%s, %s, %s, %s, %s, COALESCE(%s, now()), %s, %s::bigint[])
            ON CONFLICT (idempotency_key) DO NOTHING
            RETURNING id
            """,
            (
                kind,
                key,
                Jsonb(payload or {}),
                resource,
                priority,
                run_after,
                max_attempts,
                list(depends_on or []),
            ),
        ).fetchone()
    return int(row["id"]) if row else None


def _stage_boost(kind: str) -> int:
    try:
        from cain.config import pipeline_config

        return int(pipeline_config().get("stage_priority", {}).get(kind, 0))
    except Exception:  # noqa: BLE001 — missing/invalid config must never block enqueueing
        return 0


# Ready = queued, due, right kind, and every dependency already succeeded (missing dep id → blocked).
_READY_SQL = """
    j.state = 'queued'
    AND j.run_after <= now()
    AND (%(kinds)s::text[] IS NULL OR j.kind = ANY(%(kinds)s::text[]))
    AND NOT EXISTS (
        SELECT 1
        FROM unnest(j.depends_on) AS d(jid)
        LEFT JOIN jobs dep ON dep.id = d.jid
        WHERE dep.id IS NULL OR dep.state <> 'succeeded'
    )
"""

_COLS = ("j.id, j.kind, j.payload, j.resource, j.priority, j.run_after, j.attempts, "
         "j.max_attempts, j.idempotency_key, j.lease_owner")


def claim(worker: str, kinds: list[str] | None = None, limits: dict[str, int] | None = None,
          lease_s: int = 600) -> Job | None:
    """One transaction: take the highest-priority ready job whose resource bucket has capacity.

    Candidates are examined one at a time (FOR UPDATE SKIP LOCKED + keyset pagination over the
    priority/run_after/id order), up to MAX_CANDIDATES. A bucket count is taken under
    ``pg_try_advisory_xact_lock(hashtext(resource))`` held until commit; if the lock is busy or
    the bucket is full the candidate is skipped for this claim.
    """
    limits = limits or {}
    kinds_list = list(kinds) if kinds is not None else None
    with db.conn() as c:
        last: tuple[int, datetime, int] | None = None  # (priority, run_after, id) of last examined
        for _ in range(MAX_CANDIDATES):
            sql = f"SELECT {_COLS} FROM jobs j WHERE {_READY_SQL}"
            params: dict[str, Any] = {"kinds": kinds_list}
            if last is not None:
                # Order is priority DESC, run_after ASC, id ASC → strict "next row" comparison.
                sql += (" AND (j.priority < %(lp)s OR (j.priority = %(lp)s"
                        " AND (j.run_after, j.id) < (%(lr)s, %(li)s)))")
                params |= {"lp": last[0], "lr": last[1], "li": last[2]}
            sql += " ORDER BY j.priority DESC, j.run_after ASC, j.id ASC LIMIT 1 FOR UPDATE OF j SKIP LOCKED"
            row = c.execute(sql, params).fetchone()
            if row is None:
                return None
            last = (row["priority"], row["run_after"], row["id"])
            resource = row["resource"]
            if resource is not None and resource in limits:
                locked = c.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS ok", (resource,)
                ).fetchone()["ok"]
                if not locked:
                    continue  # another claimer is counting this bucket right now; try the next
                running = c.execute(
                    "SELECT count(*) AS n FROM jobs WHERE state = 'running' AND resource = %s",
                    (resource,),
                ).fetchone()["n"]
                if running >= limits[resource]:
                    continue
            c.execute(
                """
                UPDATE jobs
                SET state = 'running', lease_owner = %s,
                    lease_expires_at = now() + make_interval(secs => %s),
                    attempts = attempts + 1, updated_at = now()
                WHERE id = %s
                """,
                (worker, lease_s, row["id"]),
            )
            c.execute(
                "INSERT INTO job_attempts (job_id, attempt, worker) VALUES (%s, %s, %s)",
                (row["id"], row["attempts"] + 1, worker),
            )
            row["attempts"] = row["attempts"] + 1
            row["lease_owner"] = worker
            job = _job_from_row(row)
            logger.info("job claimed", extra={"job_id": job.id, "kind": job.kind, "worker": worker})
            return job
    return None


def complete(job_id: int, worker: str, result: dict | None = None) -> bool:
    """Mark succeeded and close the attempt row. False if this worker no longer holds the lease."""
    with db.conn() as c:
        row = c.execute(
            """
            UPDATE jobs
            SET state = 'succeeded', finished_at = now(), result = %s,
                lease_owner = NULL, lease_expires_at = NULL, updated_at = now()
            WHERE id = %s AND lease_owner = %s AND state = 'running'
            RETURNING id
            """,
            (Jsonb(result) if result is not None else None, job_id, worker),
        ).fetchone()
        if row is None:
            logger.warning("complete ignored (lease lost?)",
                           extra={"job_id": job_id, "worker": worker})
            return False
        c.execute(
            """
            UPDATE job_attempts SET finished_at = now(), outcome = 'succeeded'
            WHERE job_id = %s AND worker = %s AND finished_at IS NULL
            """,
            (job_id, worker),
        )
    return True


def fail(job_id: int, worker: str, error: str, error_class: str, *, retry_after_s: int | None = None) -> bool:
    """Record a failure and apply the retry policy for its error class (ARCHITECTURE §2/§4).

    transient → re-queue with exponential backoff, dead after max_attempts;
    permanent/rights → dead immediately;
    budget → re-queue in 15 minutes without consuming an attempt;
    throttled (HTTP 429 from the model server) → re-queue after ``retry_after_s`` (default 120 s) without
    consuming an attempt;
    outage (our own DNS resolver is down, e.g. a CoreDNS restart) → re-queue in 5 minutes without consuming an
    attempt, so a cluster blip never kills work.
    """
    if error_class not in ERROR_CLASSES:
        raise ValueError(f"unknown error_class {error_class!r}")
    err = (error or "")[:ERROR_TRUNCATE]
    with db.conn() as c:
        row = c.execute(
            """
            SELECT attempts, max_attempts FROM jobs
            WHERE id = %s AND lease_owner = %s AND state = 'running'
            FOR UPDATE
            """,
            (job_id, worker),
        ).fetchone()
        if row is None:
            logger.warning("fail ignored (lease lost?)", extra={"job_id": job_id, "worker": worker})
            return False
        attempts, max_attempts = row["attempts"], row["max_attempts"]
        run_after: datetime | None = None
        new_attempts = attempts
        if error_class == "budget":
            state, run_after, new_attempts = "queued", _now() + BUDGET_PAUSE, attempts - 1
        elif error_class == "throttled":
            wait = timedelta(seconds=max(1, int(retry_after_s or 120)))
            state, run_after, new_attempts = "queued", _now() + wait, attempts - 1
        elif error_class == "outage":
            state, run_after, new_attempts = "queued", _now() + OUTAGE_PAUSE, attempts - 1
        elif error_class == "transient" and attempts < max_attempts:
            state, run_after = "queued", _now() + backoff(attempts)
        else:  # permanent, rights, or transient with attempts exhausted
            state = "dead"
        c.execute(
            """
            UPDATE jobs
            SET state = %s, attempts = %s, run_after = COALESCE(%s, run_after),
                last_error = %s, error_class = %s,
                lease_owner = NULL, lease_expires_at = NULL, updated_at = now()
            WHERE id = %s
            """,
            (state, new_attempts, run_after, err, error_class, job_id),
        )
        c.execute(
            """
            UPDATE job_attempts SET finished_at = now(), outcome = 'failed', error = %s
            WHERE job_id = %s AND worker = %s AND finished_at IS NULL
            """,
            (err, job_id, worker),
        )
    logger.warning("job failed",
                   extra={"job_id": job_id, "worker": worker, "error_class": error_class,
                          "state": state, "attempts": new_attempts})
    return True


def backoff(attempts: int) -> timedelta:
    """30s * 2**(attempts-1), capped at 1h, with ±20% jitter."""
    base = min(BACKOFF_BASE_S * (2 ** max(0, attempts - 1)), BACKOFF_CAP_S)
    return timedelta(seconds=base * random.uniform(0.8, 1.2))


def heartbeat(job_id: int, worker: str, lease_s: int) -> bool:
    """Extend the lease. False when the lease is gone (reaped or stolen)."""
    with db.conn() as c:
        row = c.execute(
            """
            UPDATE jobs SET lease_expires_at = now() + make_interval(secs => %s), updated_at = now()
            WHERE id = %s AND lease_owner = %s AND state = 'running'
            RETURNING id
            """,
            (lease_s, job_id, worker),
        ).fetchone()
    return row is not None


def reap_expired() -> int:
    """Return stalled running jobs to the queue (attempt outcome 'lease_expired'). AC-23."""
    with db.conn() as c:
        rows = c.execute(
            """
            UPDATE jobs
            SET state = 'queued', lease_owner = NULL, lease_expires_at = NULL,
                run_after = now(), updated_at = now()
            WHERE state = 'running' AND lease_expires_at < now()
            RETURNING id
            """,
        ).fetchall()
        ids = [int(r["id"]) for r in rows]
        if ids:
            c.execute(
                "UPDATE job_attempts SET finished_at = now(), outcome = 'lease_expired' "
                "WHERE job_id = ANY(%s) AND finished_at IS NULL",
                (ids,),
            )
    if ids:
        logger.info("reaped expired leases", extra={"count": len(ids), "job_ids": ids})
    return len(ids)


def stats() -> dict:
    """Queue counters for /api/health and the admin jobs view."""
    with db.conn() as c:
        by_state = {r["state"]: int(r["n"]) for r in c.execute(
            "SELECT state, count(*) AS n FROM jobs GROUP BY state")}
        by_kind: dict[str, dict[str, int]] = {}
        for r in c.execute("SELECT kind, state, count(*) AS n FROM jobs GROUP BY kind, state"):
            by_kind.setdefault(r["kind"], {})[r["state"]] = int(r["n"])
        row = c.execute(
            "SELECT EXTRACT(EPOCH FROM (now() - min(created_at)))::float8 AS age "
            "FROM jobs WHERE state = 'queued'"
        ).fetchone()
        oldest_queued_s = float(row["age"]) if row and row["age"] is not None else None
        running_by_resource = {r["resource"]: int(r["n"]) for r in c.execute(
            "SELECT resource, count(*) AS n FROM jobs "
            "WHERE state = 'running' AND resource IS NOT NULL GROUP BY resource")}
    return {
        "by_state": by_state,
        "by_kind": by_kind,
        "oldest_queued_s": oldest_queued_s,
        "running_by_resource": running_by_resource,
    }


def retry(job_id: int) -> bool:
    """Admin: put a dead/failed job back at the front (attempts reset)."""
    with db.conn() as c:
        row = c.execute(
            """
            UPDATE jobs
            SET state = 'queued', attempts = 0, run_after = now(),
                lease_owner = NULL, lease_expires_at = NULL,
                last_error = NULL, error_class = NULL, finished_at = NULL, updated_at = now()
            WHERE id = %s AND state IN ('dead', 'failed')
            RETURNING id
            """,
            (job_id,),
        ).fetchone()
    return row is not None


def cancel(job_id: int) -> bool:
    """Admin: cancel a still-queued job."""
    with db.conn() as c:
        row = c.execute(
            """
            UPDATE jobs SET state = 'cancelled', updated_at = now()
            WHERE id = %s AND state = 'queued'
            RETURNING id
            """,
            (job_id,),
        ).fetchone()
    return row is not None
