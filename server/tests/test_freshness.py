"""Publishing-stall and backlog alarms (owner, 2026-11-30 / 2026-12-01) for /api/health."""
from __future__ import annotations

from fastapi.testclient import TestClient

from cain import db
from cain.api.app import create_app
from cain.pipeline import freshness


def _seed(hours_ago: float, queued_hours_ago: float | None) -> None:
    with db.conn() as c:
        c.execute("INSERT INTO sources (id, name, homepage, source_type, adapter) "
                  "VALUES ('fx', 'Example', 'https://example.test', 'lab', 'rss')")
        c.execute("INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title) "
                  "VALUES ('art_f', 'fx', 'https://example.test/a', 'fpf', '示例')")
        c.execute("INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, extraction_scope, "
                  "parser_version, rights_mode) VALUES ('rev_f', 'art_f', 1, 'h', '示例', 'full_text', 'v1', 'full')")
        c.execute("INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason, public_doc, "
                  "published_at) VALUES ('pub_f', 'art_f', 'rev_f', 'full', 'test', '{}'::jsonb, now() - %s * interval '1 hour')", (hours_ago,))
        if queued_hours_ago is not None:
            c.execute("INSERT INTO jobs (kind, payload, idempotency_key, created_at) "
                      "VALUES ('screen', '{}'::jsonb, 'k1', now() - %s * interval '1 hour')", (queued_hours_ago,))


def _job(kind: str, hours_ago: float, key: str, state: str = "queued") -> None:
    with db.conn() as c:
        c.execute("INSERT INTO jobs (kind, payload, idempotency_key, state, created_at) "
                  "VALUES (%s, '{}'::jsonb, %s, %s, now() - %s * interval '1 hour')",
                  (kind, key, state, hours_ago))


def test_stalled_when_old_publication_and_old_queue(clean_db):
    _seed(hours_ago=10, queued_hours_ago=8)
    state = freshness.check()
    assert state["publishing_stalled"] and state["hours_since_publish"] >= 9.9


def test_quiet_but_not_stalled_when_nothing_is_waiting(clean_db):
    _seed(hours_ago=10, queued_hours_ago=None)
    assert not freshness.check()["publishing_stalled"]


def test_fresh_publication_is_not_stalled(clean_db):
    _seed(hours_ago=1, queued_hours_ago=8)
    assert not freshness.check()["publishing_stalled"]


def test_health_reports_it(clean_db):
    client = TestClient(create_app())
    _seed(hours_ago=10, queued_hours_ago=8)
    body = client.get("/api/health").json()
    assert body["publishing_stalled"] is True and body["last_published_at"]


# ── backlog alarm (owner, 2026-12-01: ~150 screened stories waited a day unnoticed) ──


def test_backlogged_when_enrichment_job_waits_too_long(clean_db):
    limit = freshness.check()["backlog_alert_hours"]
    _job("summarize", limit + 5, "b1")
    _job("review_summary", limit + 5, "b2")
    _job("annotate", 0.2, "b3")
    state = freshness.check()
    assert state["backlogged"] is True
    assert state["backlog_jobs"] == 3
    assert state["backlog_by_kind"] == {"summarize": 1, "review_summary": 1, "annotate": 1}
    assert state["backlog_oldest_h"] >= limit + 4


def test_not_backlogged_while_inside_the_alert_window(clean_db):
    limit = freshness.check()["backlog_alert_hours"]
    _job("translate", limit - 1, "b4")
    state = freshness.check()
    assert state["backlogged"] is False and state["backlog_jobs"] == 1


def test_discovery_jobs_alone_are_not_a_backlog(clean_db):
    # A slow poll/extract/screen queue is normal throughput, not stories stuck before publication.
    for i, kind in enumerate(("poll_source", "extract", "screen")):
        _job(kind, 20, f"disc{i}")
    state = freshness.check()
    assert state["backlogged"] is False
    assert state["backlog_jobs"] == 0 and state["backlog_oldest_h"] is None
    assert state["backlog_by_kind"] == {}


def test_empty_queue_is_not_backlogged(clean_db):
    state = freshness.check()
    assert state["backlogged"] is False and state["backlog_jobs"] == 0
    assert state["backlog_oldest_h"] is None


def test_running_or_done_jobs_are_not_counted(clean_db):
    _job("publish", 20, "b5", state="running")
    _job("summarize", 20, "b6", state="succeeded")
    state = freshness.check()
    assert state["backlogged"] is False and state["backlog_jobs"] == 0


def test_health_reports_the_backlog(clean_db):
    client = TestClient(create_app())
    body = client.get("/api/health").json()
    assert body["backlogged"] is False and body["backlog_jobs"] == 0
    _job("review_translation", freshness.check()["backlog_alert_hours"] + 2, "b7")
    body = client.get("/api/health").json()
    assert body["backlogged"] is True and body["backlog_jobs"] == 1
    # No other backlog detail is public.
    assert "backlog_oldest_h" not in body and "backlog_by_kind" not in body


def test_log_if_stalled_warns_about_the_backlog(clean_db, caplog):
    _job("summarize", freshness.check()["backlog_alert_hours"] + 2, "b8")
    with caplog.at_level("WARNING"):
        state = freshness.log_if_stalled()
    assert state["backlogged"] is True
    messages = [r.getMessage() for r in caplog.records]
    assert "pipeline_backlogged" in messages
