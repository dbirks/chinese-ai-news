"""The dispatcher tick (ARCHITECTURE §4): turn wall-clock due-ness into queue rows.

``tick`` is safe to call from any process at any frequency — everything it writes is either an
idempotency-keyed enqueue or a due-slot stamp — so two dispatchers cannot double-poll a source.
Only *this* tick's enqueue actually advances ``next_due_at``; if the key already existed the slot
is left alone, so the cadence cannot silently skip an interval while a job is still queued.

Periodic kinds (`trends`, `featured_word`, `reconcile`) are enqueued only; their handlers live in
later stages and the runner never claims an unregistered kind, so an early enqueue is harmless.
"""
from __future__ import annotations

import hashlib
import threading
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from cain import db, log
from cain.config import pipeline_config
from cain.jobs import queue

logger = log.get("jobs.scheduler")

__all__ = ["run_dispatcher", "tick"]

DEFAULT_INTERVAL_S = 30.0
DEFAULT_RATE_LIMIT_BACKOFF_S = 900  # 429 without Retry-After: 15 min
MAX_STAGGER_S = 60
BACKOFF_CAP_S = 24 * 3600
ERROR_BACKOFF_AFTER = 5  # consecutive errors before the source-level exponential backoff starts


def _now() -> datetime:
    return datetime.now(UTC)


def _stagger(source_id: str) -> int:
    """Deterministic 0..59s offset so a fleet of sources does not poll at the same instant."""
    return int(hashlib.sha256(source_id.encode()).digest()[:4].hex(), 16) % MAX_STAGGER_S


def _error_backoff_s(consecutive_errors: int) -> int:
    """min(2^(n-5) hours, 24h) — only meaningful once ERROR_BACKOFF_AFTER is reached."""
    if consecutive_errors < ERROR_BACKOFF_AFTER:
        return 0
    return min(2 ** (consecutive_errors - ERROR_BACKOFF_AFTER) * 3600, BACKOFF_CAP_S)


def schedule_rate_limited(source_id: str, retry_after_s: int | None,
                          consecutive_errors: int, now: datetime | None = None) -> datetime:
    """When a rate-limited source may be polled again.

    A server-supplied Retry-After is honoured exactly (ING-02); only when it is absent do we
    fall back to the 15-minute default. The exponential error backoff can extend, never shorten.
    """
    moment = now or _now()
    seconds = retry_after_s if retry_after_s is not None else DEFAULT_RATE_LIMIT_BACKOFF_S
    return moment + timedelta(seconds=max(seconds, _error_backoff_s(consecutive_errors)))


def schedule_after_errors(consecutive_errors: int, now: datetime | None = None) -> datetime | None:
    """Backoff for repeated non-rate-limit failures; None while the source is still 'new'."""
    extra = _error_backoff_s(consecutive_errors)
    if not extra:
        return None
    return (now or _now()) + timedelta(seconds=extra)


def tick(now: datetime | None = None) -> dict:
    """One dispatcher pass: reap leases, enqueue due source polls and cadence jobs."""
    moment = now or _now()
    counts = {"reaped": 0, "polls_enqueued": 0, "polls_skipped": 0, "cadence_enqueued": 0}
    counts["reaped"] = queue.reap_expired()

    with db.conn() as c:
        rows = c.execute(
            """
            SELECT id, poll_interval_s, priority FROM sources
            WHERE enabled AND next_due_at <= %(now)s
              AND (backoff_until IS NULL OR backoff_until <= %(now)s)
            ORDER BY priority DESC, next_due_at
            """,
            {"now": moment},
        ).fetchall()

    for row in rows:
        source_id = row["id"]
        interval_s = int(row["poll_interval_s"] or 3600)
        slot = int(moment.timestamp() // interval_s)
        job_id = queue.enqueue(
            "poll_source", {"source_id": source_id},
            key=f"poll_source:{source_id}:{slot}",
            resource="fetch", priority=int(row["priority"] or 50),
        )
        if job_id is None:
            counts["polls_skipped"] += 1  # this slot's job already exists
            continue
        with db.conn() as c:
            c.execute(
                "UPDATE sources SET next_due_at = %s, updated_at = now() WHERE id = %s",
                (moment + timedelta(seconds=interval_s + _stagger(source_id)), source_id),
            )
        counts["polls_enqueued"] += 1

    cfg = pipeline_config().get("schedule") or {}
    cadence: list[tuple[str, str, dict, datetime | None]] = []
    cadence.append(("trends", f"trends:{moment.strftime('%Y%m%d%H')}", {}, None))
    tz_name = str(cfg.get("featured_word_tz") or "Asia/Shanghai")
    try:
        local_day = moment.astimezone(ZoneInfo(tz_name)).date()
    except (KeyError, ValueError):
        local_day = moment.date()
    cadence.append(("featured_word", f"featured_word:{local_day.isoformat()}",
                    {"day": local_day.isoformat()}, None))
    cadence.append(("reconcile", f"reconcile:{local_day.isoformat()}", {}, None))
    for kind, key, payload, run_after in cadence:
        if queue.enqueue(kind, payload, key=key, run_after=run_after) is not None:
            counts["cadence_enqueued"] += 1

    logger.info("dispatcher tick", extra={k: v for k, v in counts.items()})
    return counts


def run_dispatcher(stop_event: threading.Event | None = None,
                   interval_s: float | None = None) -> None:
    """Loop tick() every [schedule].dispatch_interval_s until stopped (runs inside the worker)."""
    stop = stop_event if stop_event is not None else threading.Event()
    while not stop.is_set():
        configured = interval_s
        if configured is None:
            try:
                configured = float((pipeline_config().get("schedule") or {})
                                   .get("dispatch_interval_s", DEFAULT_INTERVAL_S))
            except Exception as exc:  # noqa: BLE001 - a broken config file must not stop polling
                logger.warning("bad [schedule] config; using the default interval",
                               extra={"error": str(exc)[:200]})
                configured = DEFAULT_INTERVAL_S
        try:
            tick()
        except Exception:
            logger.exception("dispatcher tick failed")
        stop.wait(max(1.0, configured))
