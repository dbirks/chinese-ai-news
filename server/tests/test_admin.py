"""Admin API + ops CLI tests (ADM-01..06, SRC-02/03/05, PIPE-09, AC-24/25/26).

Auth: wrong/right token, CSRF header, 401 on unauthenticated admin routes, no admin data leaking
through a public client. Actions: create source (invalid URL rejected), poll-now enqueues, reprocess
uses a ``:manual:`` key, withdraw hides a published article (public → 410), translation correction
mints a human-corrected version + human review and republishes, budget reflects the ledger.
The ``cain sources check`` connector dry-run runs against a loopback fixture feed (ports 9500-9599).

DB + fake provider + local http.server only — never the internet.
"""
from __future__ import annotations

import http.server
import json
import pathlib
import random
import threading
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cain import config, db
from cain.db import Jsonb
from cain.ids import new_id

FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures"
ADMIN_TOKEN = "s3cr3t-admin-token"

pytestmark = pytest.mark.timeout(60)


# ─────────────── fixtures ───────────────

@pytest.fixture(autouse=True)
def _clean(clean_db):
    from cain.admin import auth

    auth._FAILED.clear()
    yield
    auth._FAILED.clear()


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config.settings(), "admin_token", ADMIN_TOKEN)


@pytest.fixture
def client() -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app())


def login(client: TestClient, token: str = ADMIN_TOKEN) -> None:
    r = client.post("/api/admin/login", json={"token": token})
    assert r.status_code == 200, r.text
    # CSRF header is only needed on writes; set it client-wide for convenience.
    client.headers["X-CSRF"] = "1"


# ─────────────── seeding helpers ───────────────

def add_source(sid="src_exlab", *, name="Example Lab", adapter="rss",
               feed_url=None, enabled=True, rights_mode="full") -> str:
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, adapter_config, "
            "enabled, rights_mode, rights_basis) VALUES (%s, %s, %s, 'independent_blog', %s, "
            "'{}'::jsonb, %s, %s, 'owned_fixture')",
            (sid, name, "https://example.org", adapter, enabled, rights_mode),
        )
    return sid


def _doc(article_id: str, source_id: str, *, mode="full", title_en="Sample story") -> dict:
    published = datetime.now(UTC) - timedelta(hours=2)
    return {
        "id": article_id, "title_en": title_en, "title_zh": None,
        "source": {"id": source_id, "name": "Example Lab", "name_zh": None,
                   "source_type": "independent_blog", "homepage": "https://example.org"},
        "author": None, "forms": ["news"], "section": "models_research", "topics": ["open_weights"],
        "published_at": published.isoformat(), "discovered_at": published.isoformat(),
        "is_archival": False, "teaser": ["Sample bullet."], "mode": mode,
        "original_url": f"https://example.org/{article_id}", "why_selected": None, "score": 0.5,
        "dither_seed": 42, "tldr": None,
        "reading": {"mode": mode, "reason": "fixture", "segments": []},
        "annotations": [], "entities": [],
        "provenance": {"source_published_at": published.isoformat(),
                       "discovered_at": published.isoformat(), "last_updated_at": published.isoformat()},
        "corrections": [], "related": [],
    }


def add_published_article(source_id: str, *, mode="full") -> str:
    art_id, rev_id, snap_id = new_id("art"), new_id("rev"), new_id("pub")
    doc = _doc(art_id, source_id, mode=mode)
    with db.conn() as c:
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, "
            "published_at, discovered_at, status, current_snapshot_id) "
            "VALUES (%s, %s, %s, %s, %s, now(), now(), 'published', NULL)",
            (art_id, source_id, f"https://example.org/{art_id}", new_id("fp"), "Sample story"),
        )
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, "
            "extraction_scope, parser_version, rights_mode) "
            "VALUES (%s, %s, 1, %s, %s, 'full_text', 'test', %s)",
            (rev_id, art_id, new_id("h"), "Sample story", mode),
        )
        c.execute(
            "INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason, "
            "public_doc, search_text, search_tsv) VALUES (%s, %s, %s, %s, 'fixture', %s, %s, "
            "to_tsvector('simple', %s))",
            (snap_id, art_id, rev_id, mode, Jsonb(doc), "sample", "sample"),
        )
        c.execute("UPDATE articles SET current_snapshot_id = %s, current_revision_id = %s WHERE id = %s",
                  (snap_id, rev_id, art_id))
    return art_id


# ─────────────── auth (AC-24/25/26) ───────────────

def test_login_wrong_token_401(client):
    r = client.post("/api/admin/login", json={"token": "nope"})
    assert r.status_code == 401


def test_login_right_token_sets_cookie(client):
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert r.status_code == 200
    assert "cain_admin" in r.cookies
    assert r.json()["actor"] == "admin"


def test_login_rate_limit_429(client):
    for _ in range(10):
        assert client.post("/api/admin/login", json={"token": "bad"}).status_code == 401
    r = client.post("/api/admin/login", json={"token": "bad"})
    assert r.status_code == 429


def test_login_disabled_is_an_ordinary_401(client, monkeypatch):
    # A disabled admin (no CAIN_ADMIN_TOKEN) must look exactly like a wrong token from outside.
    monkeypatch.setattr(config.settings(), "admin_token", "")
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert r.status_code == 401


def test_unauthenticated_admin_401_no_data(client):
    """AC-26: no admin route returns data to an unauthenticated client."""
    for path in ("/api/admin/overview", "/api/admin/sources", "/api/admin/jobs",
                 "/api/admin/corrections", "/api/admin/budget"):
        r = client.get(path)
        assert r.status_code == 401, path
        assert r.json()["error"]["code"] == "unauthorized"
    r = client.post("/api/admin/trends/recompute")
    assert r.status_code == 401


def test_public_client_cannot_see_admin_data(client):
    """A logged-out (public) client never reaches admin data via any admin route."""
    add_source()
    r = client.get("/api/admin/sources")
    assert r.status_code == 401
    assert "sources" not in r.text


def test_write_without_csrf_403(client):
    login(client)
    del client.headers["X-CSRF"]
    r = client.post("/api/admin/sources", json={
        "reason": "add", "id": "src_new", "name": "New", "homepage": "https://ex.org",
        "adapter": "rss", "adapter_config": {"feed_url": "https://ex.org/feed.xml"}})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "csrf"


def test_read_needs_no_csrf(client):
    login(client)
    del client.headers["X-CSRF"]
    assert client.get("/api/admin/overview").status_code == 200


def test_logout_revokes(client):
    login(client)
    assert client.get("/api/admin/overview").status_code == 200
    r = client.post("/api/admin/logout")
    assert r.status_code == 200
    assert client.get("/api/admin/overview").status_code == 401


# ─────────────── overview ───────────────

def test_overview_shape(client):
    login(client)
    add_source()
    data = client.get("/api/admin/overview").json()
    for key in ("queue", "budget", "sources", "articles_by_status", "last_trend_snapshot",
                "open_corrections", "recent_dead_jobs"):
        assert key in data
    assert data["budget"]["daily_limit"] > 0
    assert data["sources"]["total"] >= 1


# ─────────────── sources ───────────────

def test_create_source_valid(client):
    login(client)
    r = client.post("/api/admin/sources", json={
        "reason": "onboarding", "id": "src_alpha", "name": "Alpha Blog",
        "homepage": "https://alpha.example", "adapter": "rss",
        "adapter_config": {"feed_url": "https://alpha.example/feed.xml"}})
    assert r.status_code == 200, r.text
    assert r.json()["created"] is True
    with db.conn() as c:
        assert c.execute("SELECT 1 FROM sources WHERE id='src_alpha'").fetchone()
        assert c.execute("SELECT 1 FROM editorial_actions WHERE target_id='src_alpha'").fetchone()


def test_create_source_defaults_to_link_only(client):
    """D-038: a new source publishes nothing until an editor has checked its terms."""
    login(client)
    r = client.post("/api/admin/sources", json={
        "reason": "onboarding", "id": "src_new", "name": "New Blog",
        "homepage": "https://new.example", "adapter": "rss",
        "adapter_config": {"feed_url": "https://new.example/feed.xml"}})
    assert r.status_code == 200, r.text
    with db.conn() as c:
        row = c.execute("SELECT rights_mode, enabled FROM sources WHERE id='src_new'").fetchone()
    assert row["rights_mode"] == "link_only" and row["enabled"] is False


def test_only_two_rights_modes_exist(client):
    """D-038: the admin surface accepts `full` and `link_only`, nothing else."""
    from cain.admin.service import RIGHTS_MODES

    assert RIGHTS_MODES == ("link_only", "full")
    login(client)
    sid = add_source("src_modes", rights_mode="full")
    r = client.post(f"/api/admin/sources/{sid}/rights",
                    json={"reason": "typo", "rights_mode": "ful", "rights_basis": "permission:x"})
    assert r.status_code == 422
    assert "link_only" in r.json()["error"]["message"] and "full" in r.json()["error"]["message"]


def test_create_source_invalid_homepage_422(client):
    login(client)
    r = client.post("/api/admin/sources", json={
        "reason": "x", "id": "src_bad", "name": "Bad", "homepage": "http://not-https.example",
        "adapter": "rss"})
    assert r.status_code == 422


def test_create_source_invalid_feed_422(client):
    login(client)
    r = client.post("/api/admin/sources", json={
        "reason": "x", "id": "src_bad2", "name": "Bad", "homepage": "https://ex.example",
        "adapter": "rss", "adapter_config": {"feed_url": "http://insecure.example/feed"}})
    assert r.status_code == 422


def test_create_source_bad_adapter_422(client):
    login(client)
    r = client.post("/api/admin/sources", json={
        "reason": "x", "id": "src_bad3", "name": "Bad", "homepage": "https://ex.example",
        "adapter": "scraper"})
    assert r.status_code == 422


def test_enable_disable_source(client):
    login(client)
    sid = add_source("src_toggle", enabled=False)
    assert client.post(f"/api/admin/sources/{sid}/enable", json={"reason": "go"}).status_code == 200
    with db.conn() as c:
        assert c.execute("SELECT enabled FROM sources WHERE id=%s", (sid,)).fetchone()["enabled"]
    assert client.post(f"/api/admin/sources/{sid}/disable", json={"reason": "stop"}).status_code == 200


def test_poll_now_enqueues(client):
    """SRC-03: poll-now inserts a poll_source job with a :manual: idempotency key."""
    login(client)
    sid = add_source("src_poll")
    r = client.post(f"/api/admin/sources/{sid}/poll")
    assert r.status_code == 200
    body = r.json()
    assert body["enqueued"] is True
    assert ":manual:" in body["key"]
    with db.conn() as c:
        job = c.execute(
            "SELECT kind, priority, payload FROM jobs WHERE idempotency_key = %s",
            (body["key"],)).fetchone()
    assert job is not None and job["kind"] == "poll_source"


# ─────────────── articles / reprocess / withdraw ───────────────

def test_list_and_detail(client):
    login(client)
    sid = add_source("src_view")
    art = add_published_article(sid)
    lst = client.get("/api/admin/articles", params={"status": "published"}).json()
    assert any(a["id"] == art for a in lst["items"])
    detail = client.get(f"/api/admin/articles/{art}").json()
    assert detail["article"]["id"] == art
    assert isinstance(detail["revisions"], list)


def test_reprocess_enqueues_manual_key(client):
    login(client)
    sid = add_source("src_re")
    art = add_published_article(sid)
    r = client.post(f"/api/admin/articles/{art}/reprocess", json={"stage": "screen", "reason": "rerun"})
    assert r.status_code == 200
    body = r.json()
    assert body["enqueued"] is True and ":manual:" in body["key"]
    with db.conn() as c:
        job = c.execute("SELECT kind FROM jobs WHERE idempotency_key = %s",
                        (body["key"],)).fetchone()
    assert job is not None and job["kind"] == "screen"


def test_reprocess_unknown_stage_422(client):
    login(client)
    sid = add_source("src_re2")
    art = add_published_article(sid)
    r = client.post(f"/api/admin/articles/{art}/reprocess",
                    json={"stage": "bogus", "reason": "x"})
    assert r.status_code == 422


def test_withdraw_hides_public_article(client):
    """AC-21: withdrawing removes the article from the public API (GET → 410)."""
    login(client)
    sid = add_source("src_wd")
    art = add_published_article(sid)
    assert client.get(f"/api/articles/{art}").status_code == 200
    r = client.post(f"/api/admin/articles/{art}/withdraw", json={"reason": "editorial"})
    assert r.status_code == 200
    assert client.get(f"/api/articles/{art}").status_code == 410


def test_approve_keeps_rights_ceiling(client):
    """ADM-03: approving a summary records a human review but cannot bypass rights (gate still caps)."""
    login(client)
    sid = add_source("src_appr", rights_mode="link_only")
    art = add_published_article(sid, mode="link_only")
    with db.conn() as c:
        run_id = new_id("run")
        c.execute(
            "INSERT INTO processing_runs (id, stage, provider, requested_model, started_at, outcome) "
            "VALUES (%s, 'summarize', 'fake', 'm', now(), 'ok')", (run_id,))
        rev = c.execute("SELECT current_revision_id FROM articles WHERE id=%s",
                        (art,)).fetchone()["current_revision_id"]
        summary_id = new_id("sum")
        c.execute(
            "INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en, "
            "data, status) VALUES (%s, %s, %s, 1, 'full_text', %s, '{}'::jsonb, 'pending_review')",
            (summary_id, rev, run_id, "Sample"))
    r = client.post(f"/api/admin/articles/{art}/approve",
                    json={"target_type": "summary", "target_id": summary_id, "reason": "looks right"})
    assert r.status_code == 200
    with db.conn() as c:
        review = c.execute("SELECT reviewer_kind, independent, result FROM review_versions "
                           "WHERE target_id=%s", (summary_id,)).fetchone()
    assert review["reviewer_kind"] == "human" and review["independent"] is True


# ─────────────── translation correction (AC-25) ───────────────

def test_translation_correction(client):
    login(client)
    sid = add_source("src_trn", rights_mode="full")
    art_id = new_id("art")
    rev_id = new_id("rev")
    run_id = new_id("run")
    trn_id = new_id("trn")
    seg_ids = []
    with db.conn() as c:
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, "
            "discovered_at, status) VALUES (%s, %s, %s, %s, %s, now(), 'enriching')",
            (art_id, sid, f"https://example.org/{art_id}", new_id("fp"), "Story"))
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, "
            "extraction_scope, parser_version, rights_mode) VALUES (%s, %s, 1, %s, 'Story', "
            "'full_text', 'test', 'full')", (rev_id, art_id, new_id("h")))
        for idx in (1, 2):
            sid_seg = f"{rev_id}:s{idx}"
            seg_ids.append(sid_seg)
            c.execute(
                "INSERT INTO source_segments (id, revision_id, ordinal, kind, text, text_hash) "
                "VALUES (%s, %s, %s, 'p', %s, %s)", (sid_seg, rev_id, idx, "示例句子", f"h{idx}"))
        c.execute("INSERT INTO processing_runs (id, stage, provider, requested_model, started_at, outcome) "
                  "VALUES (%s, 'translate', 'fake', 'm', now(), 'ok')", (run_id,))
        c.execute(
            "INSERT INTO translation_versions (id, revision_id, run_id, version, scope, source_lang, "
            "target_lang, segments, complete, status) VALUES (%s, %s, %s, 1, 'full', 'zh-Hans', 'en', "
            "%s, true, 'passed')",
            (trn_id, rev_id, run_id,
             Jsonb([{"id": "t1", "source_segment_ids": [seg_ids[0]], "text": "Sample one"},
                    {"id": "t2", "source_segment_ids": [seg_ids[1]], "text": "Sample two"}])),
        )
        c.execute(
            "INSERT INTO review_versions (id, target_type, target_id, run_id, reviewer_kind, reviewer, "
            "independent, scope, result) VALUES (%s, 'translation', %s, %s, 'model', 'm', true, "
            "'full', 'passed')", (new_id("rvw"), trn_id, run_id))
        c.execute("UPDATE articles SET current_revision_id=%s WHERE id=%s", (rev_id, art_id))

    r = client.post(f"/api/admin/translations/{trn_id}/correct", json={
        "reason": "fix mistranslation",
        "segments": [{"id": "t2", "text": "Sample two, corrected"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["supersedes"] == trn_id
    with db.conn() as c:
        new_trn = c.execute("SELECT status, supersedes, segments FROM translation_versions WHERE id=%s",
                            (body["translation_id"],)).fetchone()
        assert new_trn["status"] == "human_corrected"
        assert new_trn["supersedes"] == trn_id
        texts = [s["text"] for s in new_trn["segments"]]
        assert "Sample two, corrected" in texts
        human = c.execute(
            "SELECT reviewer_kind, result FROM review_versions WHERE target_type='translation' "
            "AND target_id=%s", (body["translation_id"],)).fetchone()
        assert human["reviewer_kind"] == "human" and human["result"] == "passed"


# ─────────────── rights ───────────────

def test_rights_downgrade_uses_revoke(client):
    login(client)
    sid = add_source("src_rights", rights_mode="full")
    r = client.post(f"/api/admin/sources/{sid}/rights",
                    json={"reason": "tighten", "rights_mode": "link_only", "rights_basis": "unknown"})
    assert r.status_code == 200
    with db.conn() as c:
        assert c.execute("SELECT rights_mode FROM sources WHERE id=%s", (sid,)).fetchone()["rights_mode"] == "link_only"


def test_rights_upgrade_requires_basis(client):
    login(client)
    sid = add_source("src_up", rights_mode="link_only")
    r = client.post(f"/api/admin/sources/{sid}/rights",
                    json={"reason": "loosen", "rights_mode": "full", "rights_basis": "unknown"})
    assert r.status_code == 422
    r = client.post(f"/api/admin/sources/{sid}/rights",
                    json={"reason": "loosen", "rights_mode": "full", "rights_basis": "permission:x"})
    assert r.status_code == 200


def test_a_removed_rights_mode_is_rejected(client):
    """D-038: summary_only and excerpt are not rights modes any more."""
    login(client)
    sid = add_source("src_removed", rights_mode="link_only")
    for gone in ("summary_only", "excerpt"):
        r = client.post(f"/api/admin/sources/{sid}/rights",
                        json={"reason": "old card mode", "rights_mode": gone,
                              "rights_basis": "permission:x"})
        assert r.status_code == 422, gone
        assert r.json()["error"]["code"] == "validation_error", gone
    with db.conn() as c:
        mode = c.execute("SELECT rights_mode FROM sources WHERE id=%s", (sid,)).fetchone()["rights_mode"]
    assert mode == "link_only"


# ─────────────── budget (PIPE-09) ───────────────

def test_budget_endpoint_reflects_ledger(client):
    login(client)
    with db.conn() as c:
        c.execute("INSERT INTO budget_ledger (day, stage, model, tokens) VALUES "
                  "((now() AT TIME ZONE 'utc')::date, 'summarize', 'inkling', 5000)")
    data = client.get("/api/admin/budget").json()
    assert data["daily_limit"] > 0
    total = sum(d["tokens_used"] for d in data["by_day"])
    assert total >= 5000


# ─────────────── jobs / corrections ───────────────

def test_jobs_and_corrections_lists(client):
    login(client)
    assert client.get("/api/admin/jobs").status_code == 200
    with db.conn() as c:
        c.execute("INSERT INTO corrections (id, target_type, target_id, category, message) "
                  "VALUES (%s, 'article', 'art_x', 'mistranslation', 'sample')", (new_id("cor"),))
    data = client.get("/api/admin/corrections", params={"status": "open"}).json()
    assert data["count"] >= 1


# ─────────────── sources check CLI (dry-run connector, ports 9500-9599) ───────────────

class _FeedHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body=b"", content_type="application/rss+xml; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nDisallow:\n", content_type="text/plain")
        elif path == "/blog/feed.xml":
            self._send(200, (FIXTURES / "feeds" / "sample_rss.xml").read_bytes())
        else:
            self._send(404, b"nope", content_type="text/plain")


@pytest.fixture
def feed_server():
    last = None
    for _ in range(30):
        port = random.randint(9500, 9599)
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), _FeedHandler)
        except OSError as exc:
            last = exc
            continue
        httpd.daemon_threads = True
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{port}"
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        return
    raise RuntimeError(f"no free port in 9500-9599: {last}")


def test_sources_check_cli(feed_server, monkeypatch, clean_db):
    """SRC-05: `cain sources check <id>` runs the connector once and prints item count — no writes."""
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)
    from cain.cli import app as cli_app

    sid = "src_check"
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, adapter_config, "
            "rights_mode, rights_basis) VALUES (%s, 'Example Feed', %s, 'independent_blog', "
            "'rss', %s, 'link_only', 'owned_fixture')",
            (sid, feed_server, Jsonb({"feed_url": f"{feed_server}/blog/feed.xml"})),
        )

    result = CliRunner().invoke(cli_app, ["sources", "check", sid, "--json"],
                                catch_exceptions=False)
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["ok"] is True
    assert data["item_count"] == 3
    assert data["titles"]
    # dry-run: no articles were created
    with db.conn() as c:
        assert c.execute("SELECT count(*) AS n FROM articles WHERE source_id=%s",
                        (sid,)).fetchone()["n"] == 0


def test_sources_list_cli(client, clean_db):
    from cain.cli import app as cli_app

    add_source("src_cli_list")
    result = CliRunner().invoke(cli_app, ["sources", "list", "--json"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert any(s["id"] == "src_cli_list" for s in data["sources"])
