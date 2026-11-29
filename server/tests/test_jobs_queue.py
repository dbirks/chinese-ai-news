"""Job queue tests (ARCHITECTURE §4). All DB-backed via clean_db; no network."""
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from cain import db
from cain.jobs import queue


def _row(job_id):
    with db.conn() as c:
        return c.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()


def _make_due(job_id):
    with db.conn() as c:
        c.execute("UPDATE jobs SET run_after = now() - interval '1 hour' WHERE id = %s", (job_id,))


def _running_count(resource=None):
    with db.conn() as c:
        if resource is None:
            return c.execute("SELECT count(*) AS n FROM jobs WHERE state='running'").fetchone()["n"]
        return c.execute("SELECT count(*) AS n FROM jobs WHERE state='running' AND resource=%s",
                         (resource,)).fetchone()["n"]


def test_enqueue_returns_id_and_is_idempotent(clean_db):
    jid = queue.enqueue("poll_source", {"source_id": "s1"}, key="poll_source:s1::h1")
    assert isinstance(jid, int)
    assert queue.enqueue("poll_source", {"source_id": "s1"}, key="poll_source:s1::h1") is None
    with db.conn() as c:
        n = c.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"]
    assert n == 1
    row = _row(jid)
    assert row["state"] == "queued" and row["payload"] == {"source_id": "s1"}
    assert row["priority"] == 50 and row["max_attempts"] == 5 and row["attempts"] == 0


def test_claim_respects_priority_and_run_after(clean_db):
    low = queue.enqueue("k", {"n": "low"}, key="p-low", priority=10)
    high = queue.enqueue("k", {"n": "high"}, key="p-high", priority=90)
    job = queue.claim("w1")
    assert job.id == high and job.payload == {"n": "high"}
    assert job.lease_owner == "w1" and job.attempts == 1
    assert _row(high)["state"] == "running"
    assert queue.complete(job.id, "w1") is True

    future = queue.enqueue("k", {"n": "future"}, key="p-future", priority=99,
                           run_after=datetime.now(UTC) + timedelta(hours=1))
    job = queue.claim("w1")
    assert job.id == low  # the future job is not due yet
    assert future is not None


def test_claim_kinds_filter(clean_db):
    a = queue.enqueue("kind_a", {}, key="ka")
    b = queue.enqueue("kind_b", {}, key="kb")
    job = queue.claim("w1", kinds=["kind_b"])
    assert job.id == b
    assert queue.claim("w2", kinds=["kind_b"]) is None  # only one kind_b job exists
    assert queue.claim("w2", kinds=None).id == a  # kinds=None claims anything
    assert a is not None


def test_claim_blocks_on_unsucceeded_dependency(clean_db):
    a = queue.enqueue("dep_a", {}, key="d-a")
    b = queue.enqueue("dep_b", {}, key="d-b", depends_on=[a])
    assert queue.claim("w1", kinds=["dep_b"]) is None  # blocked by dependency
    got = queue.claim("w1")  # unblocked overall → picks the dependency itself
    assert got.id == a
    queue.complete(a, "w1")
    got = queue.claim("w1")
    assert got.id == b


def test_resource_limit_serializes_one_slot(clean_db):
    limits = {"model:inkling": 1}
    j1 = queue.enqueue("stage", {}, key="rl-1", resource="model:inkling")
    j2 = queue.enqueue("stage", {}, key="rl-2", resource="model:inkling")
    a = queue.claim("w1", limits=limits)
    assert a.id == j1
    assert queue.claim("w2", limits=limits) is None  # bucket full
    assert queue.complete(j1, "w1") is True
    b = queue.claim("w2", limits=limits)
    assert b.id == j2
    assert queue.claim("w3", limits=limits) is None  # both jobs accounted for


def test_resource_limit_never_exceeded_under_contention(clean_db):
    n_jobs, limit, n_workers = 20, 2, 8
    for i in range(n_jobs):
        assert queue.enqueue("burst", {"i": i}, key=f"burst:{i}", resource="model:inkling") is not None
    limits = {"model:inkling": limit}

    stop = threading.Event()
    peak = {"n": 0}

    def poller():
        while not stop.is_set():
            peak["n"] = max(peak["n"], _running_count("model:inkling"))
            time.sleep(0.005)

    def succeeded_count():
        with db.conn() as c:
            return c.execute("SELECT count(*) AS n FROM jobs WHERE state='succeeded'").fetchone()["n"]

    def worker(name):
        while not stop.is_set():
            job = queue.claim(name, kinds=["burst"], limits=limits, lease_s=120)
            if job is None:
                if succeeded_count() == n_jobs:
                    return
                time.sleep(0.02)
                continue
            time.sleep(0.05)  # hold the slot briefly
            assert queue.complete(job.id, name) is True

    threads = [threading.Thread(target=worker, args=(f"cw{i}",)) for i in range(n_workers)]
    poll = threading.Thread(target=poller)
    poll.start()
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=40)
    stop.set()
    poll.join(timeout=5)
    assert not any(t.is_alive() for t in threads), "workers wedged"
    assert succeeded_count() == n_jobs
    assert 1 <= peak["n"] <= limit, f"peak concurrent running was {peak['n']}"
    # every job ran exactly once: one attempt row each, all succeeded
    with db.conn() as c:
        rows = c.execute(
            "SELECT a.outcome, count(*) AS n FROM job_attempts a GROUP BY a.outcome").fetchall()
    assert rows == [{"outcome": "succeeded", "n": n_jobs}]


def test_transient_requeues_with_backoff_then_dies(clean_db):
    jid = queue.enqueue("flaky", {}, key="tr-1", max_attempts=2)
    job = queue.claim("w1", limits={})
    assert job.attempts == 1
    assert queue.fail(jid, "w1", "boom", "transient") is True
    row = _row(jid)
    assert row["state"] == "queued" and row["attempts"] == 1
    assert row["run_after"] > datetime.now(UTC)  # backed off
    assert row["last_error"] == "boom" and row["error_class"] == "transient"
    assert row["lease_owner"] is None

    _make_due(jid)
    queue.claim("w1")  # attempts -> 2
    assert queue.fail(jid, "w1", "boom again", "transient") is True
    assert _row(jid)["state"] == "dead"


def test_permanent_and_rights_kill_immediately(clean_db):
    jid = queue.enqueue("bad", {}, key="pm-1")
    queue.claim("w1")
    queue.fail(jid, "w1", "not json", "permanent")
    assert _row(jid)["state"] == "dead"
    jid = queue.enqueue("bad2", {}, key="pm-2", max_attempts=9)
    queue.claim("w1")
    queue.fail(jid, "w1", "no rights", "rights")
    row = _row(jid)
    assert row["state"] == "dead" and row["error_class"] == "rights"
    with db.conn() as c:
        att = c.execute("SELECT outcome, error FROM job_attempts WHERE job_id=%s", (jid,)).fetchone()
    assert att["outcome"] == "failed" and att["error"] == "no rights"


def test_budget_pause_does_not_consume_attempt(clean_db):
    jid = queue.enqueue("rich", {}, key="bg-1")
    queue.claim("w1")
    queue.fail(jid, "w1", "budget exhausted", "budget")
    row = _row(jid)
    assert row["state"] == "queued" and row["attempts"] == 0
    mins = (row["run_after"] - datetime.now(UTC)).total_seconds() / 60
    assert 14 <= mins <= 16


def test_fail_ignores_stale_worker(clean_db):
    jid = queue.enqueue("x", {}, key="fi-1")
    queue.claim("w1")
    assert queue.fail(jid, "w2", "hijack", "permanent") is False
    assert _row(jid)["state"] == "running"


def test_heartbeat_extends_lease(clean_db):
    jid = queue.enqueue("slow", {}, key="hb-1")
    queue.claim("w1", limits={}, lease_s=2)
    assert queue.heartbeat(jid, "w1", 300) is True
    assert queue.heartbeat(jid, "thief", 300) is False
    exp = _row(jid)["lease_expires_at"]
    assert exp > datetime.now(UTC) + timedelta(seconds=250)


def test_reap_expired_returns_job_and_blocks_late_complete(clean_db):
    """AC-23: a stalled job is re-claimable and its old worker cannot complete it."""
    jid = queue.enqueue("stall", {}, key="rp-1")
    job = queue.claim("wA", limits={}, lease_s=1)
    assert job.id == jid
    time.sleep(1.3)
    assert queue.reap_expired() == 1
    row = _row(jid)
    assert row["state"] == "queued" and row["lease_owner"] is None
    with db.conn() as c:
        att = c.execute("SELECT outcome FROM job_attempts WHERE job_id=%s AND attempt=1", (jid,)).fetchone()
    assert att["outcome"] == "lease_expired"

    got = queue.claim("wB", limits={}, lease_s=60)
    assert got.id == jid and got.attempts == 2
    assert queue.complete(jid, "wA", {"late": True}) is False  # wA lost the lease
    assert _row(jid)["state"] == "running"
    assert queue.complete(jid, "wB", {"ok": 1}) is True
    assert queue.reap_expired() == 0


def test_stats(clean_db):
    x = queue.enqueue("x", {}, key="st-x")
    queue.enqueue("y", {}, key="st-y1", resource="fetch")
    queue.enqueue("y", {}, key="st-y2")
    job = queue.claim("w1", limits={})
    assert job.id == x
    queue.complete(x, "w1", {"done": True})
    queue.claim("w1", limits={})  # a 'y' job is now running on 'fetch'

    s = queue.stats()
    assert s["by_state"] == {"succeeded": 1, "running": 1, "queued": 1}
    assert s["by_kind"]["x"] == {"succeeded": 1}
    assert s["by_kind"]["y"] == {"running": 1, "queued": 1}
    assert s["oldest_queued_s"] is not None and s["oldest_queued_s"] >= 0
    assert s["running_by_resource"] == {"fetch": 1}

    with db.conn() as c:
        c.execute("UPDATE jobs SET state='succeeded' WHERE state='running'")
    assert queue.stats()["running_by_resource"] == {}


def test_retry_and_cancel(clean_db):
    jid = queue.enqueue("dead_one", {}, key="rc-1")
    queue.claim("w1")
    queue.fail(jid, "w1", "nope", "permanent")
    assert _row(jid)["attempts"] == 1
    assert queue.retry(jid) is True
    row = _row(jid)
    assert row["state"] == "queued" and row["attempts"] == 0 and row["last_error"] is None
    assert queue.retry(jid) is False  # not dead/failed anymore

    other = queue.enqueue("cancel_me", {}, key="rc-2")
    assert queue.cancel(other) is True
    assert _row(other)["state"] == "cancelled"
    assert queue.cancel(other) is False

    running = queue.enqueue("running_one", {}, key="rc-3", priority=90)
    got = queue.claim("w1")
    assert got.id == running
    assert queue.cancel(running) is False  # only queued jobs cancel


@pytest.mark.parametrize("attempts,want", [(1, 30), (2, 60), (3, 120), (20, 3600)])
def test_backoff_schedule(attempts, want):
    for _ in range(50):
        d = queue.backoff(attempts).total_seconds()
        assert want * 0.8 - 0.001 <= d <= want * 1.2 + 0.001


def test_throttled_waits_and_keeps_the_attempt(clean_db):
    """HTTP 429 from the model server: requeue after the wait, don't consume an attempt (owner rule: 2 minutes)."""
    from datetime import UTC, datetime, timedelta

    from cain import db
    from cain.jobs import queue

    jid = queue.enqueue("summarize", {}, key="thr:1")
    job = queue.claim("w", kinds=["summarize"])
    assert queue.fail(job.id, "w", "429", "throttled", retry_after_s=120)
    with db.conn() as c:
        row = c.execute("SELECT state, attempts, run_after FROM jobs WHERE id = %s", (jid,)).fetchone()
    assert row["state"] == "queued" and row["attempts"] == 0
    assert row["run_after"] > datetime.now(UTC) + timedelta(seconds=100)
