"""Worker loop (ARCHITECTURE §4): claim jobs and run the registered stage handlers.

Handlers are ``def handle(job: queue.Job) -> dict | None`` registered with ``@register(kind)``.
Raising ``JobError`` subclasses maps to the queue's error classes; any other exception is
treated as transient so bugs retry with backoff instead of killing the job.
"""
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable

from cain import log
from cain.jobs import queue
from cain.jobs.queue import Job

logger = log.get("jobs.runner")

__all__ = [
    "HANDLERS",
    "BudgetPaused",
    "JobError",
    "PermanentError",
    "RightsDenied",
    "TransientError",
    "register",
    "run_forever",
    "run_one",
]

HANDLERS: dict[str, Callable[[Job], dict | None]] = {}


class JobError(Exception):
    """Base class; ``error_class`` decides the queue's retry policy (§2)."""

    error_class = "transient"


class TransientError(JobError):
    error_class = "transient"


class Throttled(JobError):
    """The model server said 429: wait (default 2 minutes, owner rule) and retry without using an attempt."""

    error_class = "throttled"

    def __init__(self, message: str, *, retry_after_s: int = 120) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class PermanentError(JobError):
    error_class = "permanent"


class BudgetPaused(JobError):
    error_class = "budget"


class RightsDenied(JobError):
    error_class = "rights"


def register(kind: str) -> Callable[[Callable[[Job], dict | None]], Callable[[Job], dict | None]]:
    """Decorator: bind a handler to a job kind (``cain/pipeline/registry.py`` uses this)."""

    def deco(fn: Callable[[Job], dict | None]) -> Callable[[Job], dict | None]:
        HANDLERS[kind] = fn
        return fn

    return deco


# Hooks run after a job is marked dead (retries exhausted or permanent error), so one failed stage never strands
# an article: e.g. a dead translation review still lets the reviewed summary be annotated and published.
ON_DEAD: dict[str, Callable[[Job], None]] = {}


def on_dead(kind: str) -> Callable:
    def deco(fn: Callable[[Job], None]) -> Callable[[Job], None]:
        ON_DEAD[kind] = fn
        return fn

    return deco


def _after_failure(job: Job) -> None:
    hook = ON_DEAD.get(job.kind)
    if hook is None:
        return
    from cain import db

    with db.conn() as c:
        row = c.execute("SELECT state FROM jobs WHERE id = %s", (job.id,)).fetchone()
    if row and row["state"] == "dead":
        try:
            hook(job)
        except Exception:
            logger.exception("on_dead hook failed", extra={"job_id": job.id, "kind": job.kind})


_RESOLVER_DOWN = "Temporary failure in name resolution"


def resolver_outage(exc: BaseException) -> bool:
    """True when the failure is our own DNS resolver being unreachable (EAI_AGAIN), not the remote site.

    "Name or service not known" (EAI_NONAME) means the domain itself is gone and stays an ordinary failure.
    """
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, socket.gaierror) and cur.errno == socket.EAI_AGAIN:
            return True
        if _RESOLVER_DOWN in str(cur):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _error_class(exc: BaseException, default: str) -> str:
    if default in ("transient", "throttled") and resolver_outage(exc):
        return "outage"
    return default


def run_one(worker: str, limits: dict[str, int] | None = None, lease_s: int = 600) -> bool:
    """Claim one registered-kind job and run its handler. False when nothing was claimable."""
    job = queue.claim(worker, kinds=list(HANDLERS), limits=limits, lease_s=lease_s)
    if job is None:
        return False
    handler = HANDLERS[job.kind]
    started = time.monotonic()
    logger.info("job start", extra={"job_id": job.id, "kind": job.kind, "worker": worker,
                                    "attempt": job.attempts})
    outcome = ""
    try:
        result = handler(job)
        queue.complete(job.id, worker, result)
        outcome = "succeeded"
    except JobError as exc:
        error_class = _error_class(exc, exc.error_class)
        queue.fail(job.id, worker, f"{type(exc).__name__}: {exc}", error_class,
                   retry_after_s=getattr(exc, "retry_after_s", None))
        outcome = f"failed:{error_class}"
        _after_failure(job)
    except Exception as exc:
        error_class = _error_class(exc, "transient")
        if error_class != "outage":
            logger.exception("job handler crashed", extra={"job_id": job.id, "kind": job.kind})
        queue.fail(job.id, worker, f"{type(exc).__name__}: {exc}", error_class)
        outcome = f"failed:{error_class}"
        _after_failure(job)
    duration_ms = round((time.monotonic() - started) * 1000, 1)
    logger.info("job finish", extra={"job_id": job.id, "kind": job.kind, "worker": worker,
                                     "outcome": outcome, "duration_ms": duration_ms})
    return True


def run_forever(worker_id: str, threads: int = 1,
                limits_fn: Callable[[], dict[str, int]] | None = None,
                stop_event: threading.Event | None = None,
                lease_s: int = 600, idle_s: float = 1.0) -> None:
    """N worker threads looping run_one; blocks until ``stop_event`` is set.

    ``limits_fn()`` is re-read every iteration so pipeline.toml concurrency changes apply
    without a restart. Handlers are expected to finish inside the lease (no background
    heartbeat).
    """
    stop = stop_event if stop_event is not None else threading.Event()

    def loop(idx: int) -> None:
        name = f"{worker_id}#{idx}"
        while not stop.is_set():
            try:
                limits = limits_fn() if limits_fn is not None else {}
                worked = run_one(name, limits, lease_s)
            except Exception:
                logger.exception("worker loop error")
                worked = False
            if not worked:
                stop.wait(idle_s)

    started: list[threading.Thread] = []
    for i in range(max(1, threads)):
        t = threading.Thread(target=loop, args=(i,), name=f"{worker_id}-{i}", daemon=True)
        t.start()
        started.append(t)
    logger.info("worker started", extra={"worker_id": worker_id, "threads": len(started)})
    while not stop.is_set():
        stop.wait(0.2)
    for t in started:
        t.join(timeout=30)
