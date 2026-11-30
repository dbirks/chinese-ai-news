"""Publishing-stall alarm (owner, 2026-11-30): /api/health says when nothing has been published for hours."""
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
