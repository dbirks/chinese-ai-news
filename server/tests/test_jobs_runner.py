"""Runner tests: handler registry, error mapping, run_one/run_forever."""
import json
import threading
import time
from datetime import UTC, datetime

import pytest

from cain import db
from cain.jobs import queue, runner


@pytest.fixture(autouse=True)
def _fresh_registry():
    runner.HANDLERS.clear()
    yield
    runner.HANDLERS.clear()


def _row(job_id):
    with db.conn() as c:
        return c.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()


def _wait_for(job_id, state, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _row(job_id)["state"] == state:
            return True
        time.sleep(0.05)
    return False


def test_run_one_returns_false_when_queue_empty(clean_db):
    @runner.register("nothing_here")
    def _h(job):
        return None

    assert runner.run_one("w1", {}, 60) is False


def test_run_one_success_stores_result(clean_db):
    @runner.register("ok_stage")
    def _h(job):
        return {"x": job.payload["n"] + 1}

    jid = queue.enqueue("ok_stage", {"n": 41}, key="r-ok")
    assert runner.run_one("w1", {}, 60) is True
    row = _row(jid)
    assert row["state"] == "succeeded" and row["result"] == {"x": 42}
    with db.conn() as c:
        att = c.execute("SELECT outcome FROM job_attempts WHERE job_id=%s", (jid,)).fetchone()
    assert att["outcome"] == "succeeded"


def test_run_one_maps_job_errors_to_error_class(clean_db):
    @runner.register("perm")
    def _p(job):
        raise runner.PermanentError("bad payload")

    @runner.register("budget")
    def _b(job):
        raise runner.BudgetPaused("over daily cap")

    jid = queue.enqueue("perm", {}, key="r-perm")
    runner.run_one("w1", {}, 60)
    row = _row(jid)
    assert row["state"] == "dead" and row["error_class"] == "permanent"
    assert "bad payload" in row["last_error"]

    jid = queue.enqueue("budget", {}, key="r-budget")
    runner.run_one("w1", {}, 60)
    row = _row(jid)
    assert row["state"] == "queued" and row["attempts"] == 0 and row["error_class"] == "budget"

    jid = queue.enqueue("rights", {}, key="r-rights")  # no handler → kind never claimed
    assert runner.run_one("w1", {}, 60) is False and _row(jid)["state"] == "queued"


def test_run_one_unknown_exception_is_transient(clean_db):
    @runner.register("crash")
    def _h(job):
        raise ValueError("bug!")

    jid = queue.enqueue("crash", {}, key="r-crash")
    assert runner.run_one("w1", {}, 60) is True
    row = _row(jid)
    assert row["state"] == "queued" and row["error_class"] == "transient" and row["attempts"] == 1
    assert row["run_after"] > datetime.now(UTC)
    assert "ValueError" in row["last_error"]


def test_run_one_only_claims_registered_kinds(clean_db):
    @runner.register("mine")
    def _h(job):
        return None

    other = queue.enqueue("not_mine", {}, key="r-other")
    assert runner.run_one("w1", {}, 60) is False
    assert _row(other)["state"] == "queued"


def test_run_one_logs_json_lines(clean_db, capsys):
    @runner.register("logged")
    def _h(job):
        return {"ok": True}

    jid = queue.enqueue("logged", {}, key="r-log")
    runner.run_one("w1", {}, 60)
    events = []
    for line in capsys.readouterr().err.splitlines():
        if line.startswith("{"):
            rec = json.loads(line)
            if rec["logger"].startswith("cain.jobs"):
                events.append(rec)
    msgs = [e["msg"] for e in events]
    assert "job start" in msgs and "job finish" in msgs
    finish = next(e for e in events if e["msg"] == "job finish")
    assert finish["job_id"] == jid and finish["kind"] == "logged"
    assert finish["outcome"] == "succeeded" and finish["duration_ms"] >= 0


def test_run_forever_processes_then_stops(clean_db):
    done = queue.enqueue("forever_ok", {}, key="f-ok")
    dead = queue.enqueue("forever_dead", {}, key="f-dead")

    @runner.register("forever_ok")
    def _ok(job):
        return {"v": 1}

    @runner.register("forever_dead")
    def _bad(job):
        raise runner.RightsDenied("no redistribution")

    stop = threading.Event()
    t = threading.Thread(target=runner.run_forever, args=("fw", 2, dict, stop))
    t.start()
    try:
        assert _wait_for(done, "succeeded"), "ok job never processed"
        assert _wait_for(dead, "dead"), "permanent job never died"
    finally:
        stop.set()
        t.join(timeout=10)
    assert not t.is_alive()
    assert _row(done)["result"] == {"v": 1}
    assert _row(dead)["error_class"] == "rights"
