"""Ingest pipeline: source registry sync, dispatcher, poll_source, extract (AC-01, AC-02, AC-03).

No internet is used anywhere: fixture pages/feeds are served by a local ``http.server`` on ports
9300-9399 (``fetch_allow_private`` is a test-only switch), the DNS guard below fails loudly if a
real lookup is attempted, and the model provider is the fake (set by conftest).

All served content is synthetic (Example Lab, dates in 2026) — no real news is fabricated.
"""
from __future__ import annotations

import http.server
import ipaddress
import pathlib
import random
import socket
import threading
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

import pytest
from psycopg.types.json import Jsonb

from cain import config, db, ids
from cain.extract.extract import extract_article
from cain.fetch import robots
from cain.jobs import queue, runner, scheduler
from cain.jobs.scheduler import tick
from cain.pipeline import registry, state
from cain.sources import registry as source_registry

FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures"

#: article_basic.html declares 2026-05-01T09:30+08:00
BASIC_PUBLISHED = datetime(2026, 5, 1, 1, 30, tzinfo=UTC)
BASIC_RFC822 = "Fri, 01 May 2026 09:30:00 +0800"
# Disallow first: same answer under first-match (older CPython) and RFC 9309 longest-match parsers.
ROBOTS_BODY = b"User-agent: *\nDisallow: /secret\nAllow: /\n"


# ───────────────────────────── environment guards ─────────────────────────────
@pytest.fixture(autouse=True)
def allow_private(monkeypatch):
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    """IP literals only — a real resolution means a test escaped the sandbox."""

    def getaddrinfo(host, port=0, *args, **kwargs):
        host = str(host)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise AssertionError(f"test tried to resolve {host!r}") from None
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def fresh_robots():
    robots.reset()
    yield
    robots.reset()


@pytest.fixture(autouse=True)
def stage_handlers():
    """Stage handlers must be registered; leave the registry as we found it for other modules."""
    saved = dict(runner.HANDLERS)
    _ensure_registered()
    yield
    runner.HANDLERS.clear()
    runner.HANDLERS.update(saved)


def _ensure_registered() -> None:
    registry.load_all()
    missing = {"poll_source", "extract"} - set(runner.HANDLERS)
    if missing:  # another module cleared HANDLERS; re-executing a module re-registers its kind
        import importlib

        for name in sorted(missing):
            importlib.reload(importlib.import_module(f"cain.pipeline.{name}"))


# ───────────────────────────── local fixture site ─────────────────────────────
class _Site(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    routes: dict
    hits: dict

    def handle_error(self, request, client_address):  # client may abort; not a test failure
        pass


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status: int, body: bytes = b"", *, headers: dict[str, str] | None = None,
              content_type: str = "text/html; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        self.server.hits[path] = self.server.hits.get(path, 0) + 1
        if path == "/robots.txt":
            self._send(200, ROBOTS_BODY, content_type="text/plain; charset=utf-8")
            return
        route = self.server.routes.get(path)
        if route is None:
            self._send(404, b"<html><body>no route</body></html>")
            return
        route(self)


@pytest.fixture
def site():
    """One fixture server per test, on a free port in 9300-9399."""
    httpd: _Site | None = None
    last_error: Exception | None = None
    for _ in range(40):
        port = random.randint(9300, 9399)
        try:
            httpd = _Site(("127.0.0.1", port), _Handler)
            break
        except OSError as exc:  # port taken by a parallel worker
            last_error = exc
    if httpd is None:
        raise RuntimeError(f"no free port in 9300-9399: {last_error}")
    httpd.routes, httpd.hits = {}, {}
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield _Fixture(httpd)
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


class _Fixture:
    """Route helpers: feeds, pages (with conditional GET) and canned error responses."""

    def __init__(self, httpd: _Site):
        self.httpd = httpd
        self.base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def url(self, path: str) -> str:
        return self.base + path

    def hits(self, path: str) -> int:
        return self.httpd.hits.get(path, 0)

    def add_feed(self, path: str, items: list[dict], *, etag: str | None = None) -> None:
        body = rss_feed(items)

        def route(handler: _Handler) -> None:
            if etag and handler.headers.get("If-None-Match") == etag:
                handler._send(304, headers={"ETag": etag})
                return
            handler._send(200, body, headers={"ETag": etag} if etag else None,
                          content_type="application/rss+xml; charset=utf-8")

        self.httpd.routes[path] = route

    def add_page(self, path: str, fixture_name):
        """Serve a fixtures/html file; ``fixture_name`` may be a callable for changing content."""

        def route(handler: _Handler) -> None:
            name = fixture_name() if callable(fixture_name) else fixture_name
            handler._send(200, (FIXTURES / "html" / name).read_bytes())

        self.httpd.routes[path] = route

    def add_status(self, path: str, status: int, *, headers: dict[str, str] | None = None,
                   body: bytes = b"") -> None:
        self.httpd.routes[path] = lambda handler: handler._send(status, body, headers=headers)

    def replace_with_status(self, path: str, status: int, body: bytes = b"") -> None:
        self.add_status(path, status, body=body)


def rss_feed(items: list[dict]) -> bytes:
    """Minimal RSS 2.0. Keys: title, link, date (RFC-822 or absent), summary, author, content."""
    channel = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
        '<channel><title>Example Lab 合成测试源</title><link>http://example.test/</link>'
    )
    parts = [channel]
    for item in items:
        parts.append("<item>")
        parts.append(f"<title>{escape(item['title'])}</title>")
        parts.append(f"<link>{escape(item['link'])}</link>")
        if item.get("date"):
            parts.append(f"<pubDate>{escape(item['date'])}</pubDate>")
        if item.get("summary"):
            parts.append(f"<description>{escape(item['summary'])}</description>")
        if item.get("author"):
            parts.append(f"<author>{escape(item['author'])}</author>")
        if item.get("content"):
            parts.append('<content:encoded><![CDATA[' + item["content"] + ']]></content:encoded>')
        parts.append("</item>")
    parts.append("</channel></rss>")
    return "".join(parts).encode("utf-8")


# ───────────────────────────── db / job helpers ─────────────────────────────
def insert_source(source_id: str, **overrides) -> dict:
    """A source row with everything else at its schema default (tests stay about behaviour)."""
    row = {
        "id": source_id,
        "name": f"{source_id} fixture source",
        "homepage": "http://example.test/",
        "source_type": "independent_blog",
        "adapter": "rss",
        "adapter_config": {"feed_url": "http://example.test/feed.xml"},
        "enabled": True,
        "poll_interval_s": 3600,
        "priority": 50,
        "rights_mode": "summary_only",
        "rights_basis": "owned_fixture",
        "allow_model_processing": True,
        "next_due_at": datetime(2026, 1, 1, tzinfo=UTC),  # due immediately
    }
    row.update(overrides)
    keys = list(row)
    values = [Jsonb(v) if k == "adapter_config" else v for k, v in row.items()]
    with db.conn() as c:
        c.execute(
            f"INSERT INTO sources ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))})",
            values,
        )
    return row


def all_rows(sql: str, *params) -> list[dict]:
    with db.conn() as c:
        return c.execute(sql, params).fetchall()


def one_row(table: str, id_value: object, id_col: str = "id") -> dict | None:
    rows = all_rows(f"SELECT * FROM {table} WHERE {id_col} = %s", id_value)
    return rows[0] if rows else None


def scalar(sql: str, *params):
    with db.conn() as c:
        row = c.execute(sql, params).fetchone()
    return next(iter(row.values())) if row else None


def jobs_of(kind: str, **payload) -> list[dict]:
    if payload:
        cond = " AND ".join(["payload->>%s = %s"] * len(payload))
        return all_rows(f"SELECT * FROM jobs WHERE kind = %s AND {cond} ORDER BY id",
                        kind, *[v for pair in payload.items() for v in pair])
    return all_rows("SELECT * FROM jobs WHERE kind = %s ORDER BY id", kind)


def run_job(kind: str, *, worker: str = "test-worker"):
    """Claim one job of ``kind`` and run its handler exactly as ``runner.run_one`` would.

    Returns ``(job, outcome)`` where outcome is the handler's result or the raised exception
    (already recorded through ``queue.fail``, so the job's retry policy is visible in its row).
    """
    _ensure_registered()
    job = queue.claim(worker, kinds=[kind], limits={}, lease_s=600)
    assert job is not None, f"no claimable {kind} job"
    handler = runner.HANDLERS[kind]
    try:
        result = handler(job)
    except runner.JobError as exc:
        queue.fail(job.id, worker, f"{type(exc).__name__}: {exc}", exc.error_class)
        return job, exc
    except Exception as exc:  # noqa: BLE001 - the runner treats bugs as transient too
        queue.fail(job.id, worker, f"{type(exc).__name__}: {exc}", "transient")
        return job, exc
    queue.complete(job.id, worker, result)
    return job, result


def enqueue_poll(source_id: str, tag: str) -> int:
    """A poll job outside the dispatcher's slot scheme (for repeated-poll tests)."""
    job_id = queue.enqueue("poll_source", {"source_id": source_id},
                           key=f"poll_source:{source_id}:test-{tag}")
    assert job_id is not None
    return job_id


def article_for(fragment: str) -> dict:
    """Article whose canonical URL contains ``fragment`` (or whose id equals it)."""
    rows = all_rows(
        "SELECT * FROM articles WHERE canonical_url LIKE %s OR id = %s", f"%{fragment}%", fragment
    )
    assert len(rows) == 1, f"expected exactly one article for {fragment!r}, got {len(rows)}"
    return rows[0]


def revision_of(revision_id: str) -> dict:
    row = one_row("article_revisions", revision_id)
    assert row is not None, f"unknown revision {revision_id}"
    return row


# ───────────────────────────── registry sync (SRC-01/02) ─────────────────────────────
def test_registry_sync_is_idempotent_and_preserves_health(clean_db, tmp_path):
    path = FIXTURES / "sources_test.yaml"
    assert source_registry.sync_from_yaml(path) == {"inserted": 3, "updated": 0, "unchanged": 0}

    alpha = source_registry.get_source("src_fixture_alpha")
    assert alpha["name_zh"] == "阿尔法合成博客"
    assert alpha["languages"] == ["zh-Hans"] and alpha["topics"] == ["models", "open_weights"]
    assert alpha["adapter_config"] == {"feed_url": "http://example.test/alpha/feed.xml"}
    assert alpha["enabled"] is True and alpha["priority"] == 80
    # non-schema keys survive as JSON instead of vanishing
    assert "verified_at" in alpha["editor_notes"] and "verification" in alpha["editor_notes"]
    # an explicit editor_notes from the file is used verbatim
    assert source_registry.get_source("src_fixture_beta")["editor_notes"] \
        == "Written by hand; sync must not overwrite it."

    # health state collected by a running poller must survive a re-sync untouched (SRC-02)
    with db.conn() as c:
        c.execute(
            """
            UPDATE sources SET etag = 'W/"live"', last_modified = 'Tue, 05 May 2026 01:00:00 GMT',
                               last_attempt_at = now(), last_success_at = now(),
                               consecutive_errors = 3, last_error = 'transient: boom',
                               next_due_at = '2030-01-01', backoff_until = '2030-01-01',
                               item_count = 42
            WHERE id = 'src_fixture_alpha'
            """
        )
    assert source_registry.sync_from_yaml(path) == {"inserted": 0, "updated": 0, "unchanged": 3}
    after = source_registry.get_source("src_fixture_alpha")
    assert after["etag"] == 'W/"live"' and after["item_count"] == 42
    assert after["consecutive_errors"] == 3 and after["last_error"] == "transient: boom"
    assert after["backoff_until"] > datetime(2029, 1, 1, tzinfo=UTC)
    assert after["next_due_at"] > datetime(2029, 1, 1, tzinfo=UTC)

    # a genuine content change is applied, health still untouched
    changed = path.read_text(encoding="utf-8").replace(
        "Alpha Synthetic Blog", "Alpha Synthetic Blog (renamed)", 1)
    edited = tmp_path / "sources_changed.yaml"
    edited.write_text(changed, encoding="utf-8")
    assert source_registry.sync_from_yaml(edited) == {"inserted": 0, "updated": 1, "unchanged": 2}
    after = source_registry.get_source("src_fixture_alpha")
    assert after["name"] == "Alpha Synthetic Blog (renamed)"
    assert after["etag"] == 'W/"live"' and after["item_count"] == 42
    assert [s["id"] for s in source_registry.list_sources()] == [
        "src_fixture_alpha", "src_fixture_gamma", "src_fixture_beta"]  # priority order
    assert [s["id"] for s in source_registry.list_sources(enabled_only=True)] == [
        "src_fixture_alpha", "src_fixture_gamma"]


def test_registry_syncs_the_shipped_production_config(clean_db):
    """config/sources.yaml is the operator-facing file: it must load into the real schema."""
    first = source_registry.sync_from_yaml()  # default path = settings().sources_file
    assert first["inserted"] >= 1
    assert source_registry.sync_from_yaml() == {"inserted": 0, "updated": 0,
                                                "unchanged": first["inserted"]}
    for source in source_registry.list_sources():
        assert source["id"] and source["adapter"] in ("rss", "html_list")
        assert source["rights_mode"] in ("link_only", "summary_only", "excerpt", "full")
        assert source["poll_interval_s"] >= 300 and 0 <= source["priority"] <= 100
        assert isinstance(source["adapter_config"], dict)
        if source["enabled"]:  # an active source must be pollable as-is
            assert source["adapter_config"].get("feed_url") or source["adapter_config"].get("list_url")


def test_registry_set_enabled_records_editorial_action(clean_db):
    insert_source("src_toggle", enabled=True)
    assert source_registry.set_enabled("src_toggle", False, "editor@example.test", "rights concern")
    assert source_registry.get_source("src_toggle")["enabled"] is False
    action = all_rows("SELECT * FROM editorial_actions WHERE target_id = 'src_toggle'")[0]
    assert action["action"] == "disable" and action["actor"] == "editor@example.test"
    assert action["reason"] == "rights concern"
    assert action["before"] == {"enabled": True} and action["after"] == {"enabled": False}
    assert source_registry.set_enabled("src_missing", True, "editor", "no such row") is False


def test_registry_sync_validates_its_input(clean_db, tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("sources:\n  - id: src_no_adapter\n    name: Missing adapter\n"
                   "    homepage: http://x.test/\n    source_type: other\n", encoding="utf-8")
    with pytest.raises(ValueError, match="adapter"):
        source_registry.sync_from_yaml(bad)
    empty = tmp_path / "empty.yaml"
    empty.write_text("sources: []", encoding="utf-8")
    assert source_registry.sync_from_yaml(empty) == {"inserted": 0, "updated": 0, "unchanged": 0}
    nonsense = tmp_path / "nonsense.yaml"
    nonsense.write_text("sources: 42", encoding="utf-8")
    with pytest.raises(TypeError, match="sources"):
        source_registry.sync_from_yaml(nonsense)
    not_a_mapping = tmp_path / "entries.yaml"
    not_a_mapping.write_text("sources:\n  - just a string\n", encoding="utf-8")
    with pytest.raises(TypeError, match="mappings"):
        source_registry.sync_from_yaml(not_a_mapping)


# ───────────────────────────── dispatcher (AC: cadence) ─────────────────────────────
#: fixed dispatcher clock (10:01:40 UTC today): +1 min, +1 h and +1 h 2 m offsets can never cross
#: an hour or day boundary mid-test, which is what makes these cadence assertions deterministic.
def _slot_safe_now(*, hours: int = 10) -> datetime:
    return datetime.now(UTC).replace(hour=hours, minute=1, second=40, microsecond=0)


def test_scheduler_tick_enqueues_due_sources_once_per_slot(clean_db):
    insert_source("due_one", poll_interval_s=3600, priority=70)
    insert_source("due_two", poll_interval_s=7200, priority=30)
    insert_source("not_due", next_due_at=datetime.now(UTC) + timedelta(days=1))
    insert_source("disabled", enabled=False)
    insert_source("in_backoff", backoff_until=datetime.now(UTC) + timedelta(days=1))

    now = _slot_safe_now()
    counts = tick(now)
    assert counts["polls_enqueued"] == 2 and counts["polls_skipped"] == 0
    jobs = jobs_of("poll_source")
    assert {j["payload"]["source_id"] for j in jobs} == {"due_one", "due_two"}
    by_id = {j["payload"]["source_id"]: j for j in jobs}
    assert by_id["due_one"]["resource"] == "fetch"
    assert by_id["due_one"]["priority"] == 70 and by_id["due_two"]["priority"] == 30
    assert by_id["due_one"]["idempotency_key"].startswith("poll_source:due_one:")
    due = source_registry.get_source("due_one")
    assert now + timedelta(minutes=59) < due["next_due_at"] < now + timedelta(hours=2)
    assert source_registry.get_source("in_backoff")["next_due_at"] <= now  # left alone

    # a second tick inside the same slot never enqueues a second poll (due stamp holds)
    again = tick(now + timedelta(seconds=5))
    assert again["polls_enqueued"] == 0 and again["polls_skipped"] == 0
    assert len(jobs_of("poll_source")) == 2

    # if a due stamp is ever replayed inside the same slot, the idempotency key absorbs it
    with db.conn() as c:
        c.execute("UPDATE sources SET next_due_at = %s - interval '1 hour' WHERE id = 'due_two'",
                  (now,))
    replayed = tick(now + timedelta(seconds=10))
    assert replayed["polls_enqueued"] == 0 and replayed["polls_skipped"] == 1
    assert len(jobs_of("poll_source")) == 2

    # the following slot is enqueued exactly once as well
    tick(now + timedelta(hours=1, minutes=2))
    assert len(jobs_of("poll_source")) == 3


def test_scheduler_tick_enqueues_cadence_jobs(clean_db):
    insert_source("quiet", next_due_at=datetime.now(UTC) + timedelta(days=1))
    now = _slot_safe_now()  # +1 min stays in the hour; +1 h moves to the next one
    assert tick(now)["cadence_enqueued"] == 3
    assert [j["kind"] for j in jobs_of("trends")] == ["trends"]
    featured = jobs_of("featured_word")
    assert featured[0]["idempotency_key"] == f"featured_word:{featured[0]['payload']['day']}"
    assert len(jobs_of("reconcile")) == 1
    tick(now + timedelta(minutes=1))
    assert len(jobs_of("trends")) == 1 and len(jobs_of("reconcile")) == 1
    tick(now + timedelta(hours=1))  # next hour → another trends job, still one daily job
    assert len(jobs_of("trends")) == 2 and len(jobs_of("reconcile")) == 1
    # nothing of *this* test is claimable; whether the cadence kinds are runnable depends on which
    # later stages are registered in this process (cain.pipeline.registry.load_all decides)
    assert queue.claim("probe", kinds=["poll_source", "extract"], limits={}, lease_s=60) is None


def test_scheduler_tick_reaps_expired_leases(clean_db):
    insert_source("quiet2", next_due_at=datetime.now(UTC) + timedelta(days=1))
    job_id = enqueue_poll("quiet2", "stale")
    with db.conn() as c:
        c.execute("UPDATE jobs SET state='running', lease_owner='ghost',"
                  " lease_expires_at = now() - interval '1 second' WHERE id = %s", (job_id,))
    assert tick()["reaped"] == 1
    assert one_row("jobs", job_id)["state"] == "queued"


# ───────────────────────────── AC-01: identity + idempotency ─────────────────────────────
def _ac01_feed(site: _Fixture) -> None:
    site.add_page("/blog/basic.html", "article_basic.html")
    site.add_page("/blog/nodate.html", "article_no_date.html")
    site.add_feed("/blog/feed.xml", [
        {"title": "开源模型训练笔记（合成示例）", "link": site.url("/blog/basic.html"),
         "date": BASIC_RFC822, "summary": "合成摘要：训练流程说明。",
         "author": "Example Lab 合成作者"},
        # the same article again, differing only in tracking parameters (ING-04)
        {"title": "开源模型训练笔记（合成示例）",
         "link": site.url("/blog/basic.html") + "?utm_source=newsletter&spm=abc123",
         "date": BASIC_RFC822},
        {"title": "无日期评测记录（合成示例）", "link": site.url("/blog/nodate.html"),
         "date": None, "summary": "合成摘要：没有日期的评测。"},
    ], etag='"feed-v1"')


def test_ac01_repeated_polls_one_identity_and_idempotent_extract(clean_db, site):
    _ac01_feed(site)
    insert_source("src_ac01", adapter_config={"feed_url": site.url("/blog/feed.xml")})
    assert tick(datetime.now(UTC))["polls_enqueued"] == 1

    _job, result = run_job("poll_source")
    assert result == {"discovered": 3, "new": 2, "duplicates": 1, "outcome": "ok"}
    assert scalar("SELECT count(*) FROM articles") == 2
    basic = article_for("/blog/basic.html")
    assert basic["status"] == "discovered" and basic["id"].startswith("art_")
    assert basic["canonical_url"] == site.url("/blog/basic.html")  # variant folded onto the base
    assert basic["published_at"] == BASIC_PUBLISHED
    assert basic["published_at_raw"] == BASIC_RFC822
    assert basic["author_name"] == "Example Lab 合成作者"
    assert basic["feed_summary"] == "合成摘要：训练流程说明。"
    assert len(basic["url_fingerprint"]) == 64

    # poll 2: conditional GET answers 304 → not_modified, nothing new
    enqueue_poll("src_ac01", "p2")
    _job, result = run_job("poll_source")
    assert result["outcome"] == "not_modified" and result["new"] == 0
    assert site.hits("/blog/feed.xml") == 2

    # poll 3: validators forgotten → whole body again → still no duplicate article
    with db.conn() as c:
        c.execute("UPDATE sources SET etag = NULL, last_modified = NULL WHERE id = 'src_ac01'")
    enqueue_poll("src_ac01", "p3")
    _job, result = run_job("poll_source")
    assert result == {"discovered": 3, "new": 0, "duplicates": 3, "outcome": "ok"}
    assert scalar("SELECT count(*) FROM articles") == 2
    polls = all_rows("SELECT outcome, discovered, new_items, http_status FROM source_polls"
                     " ORDER BY started_at, id")
    assert [p["outcome"] for p in polls] == ["ok", "not_modified", "ok"]
    assert polls[0]["discovered"] == 3 and polls[0]["new_items"] == 2
    assert polls[1]["http_status"] == 304
    assert scalar("SELECT item_count FROM sources WHERE id='src_ac01'") == 2

    # extract both articles, then extract one of them a second time
    _job, first = run_job("extract")
    _job, second = run_job("extract")
    assert first["scope"] == second["scope"] == "full_text"
    assert scalar("SELECT count(*) FROM article_revisions") == 2
    article_id = revision_of(first["revision_id"])["article_id"]
    queue.enqueue("extract", {"article_id": article_id}, key=f"extract:{article_id}:reprocess")
    _job, again = run_job("extract")
    assert again.get("unchanged") is True and again["revision_id"] == first["revision_id"]
    assert scalar("SELECT count(*) FROM article_revisions") == 2, "same content → one revision"
    assert scalar("SELECT count(*) FROM source_segments") >= 6
    # one screen job per (article, revision): no duplicate enrichment (PIPE-02)
    screens = jobs_of("screen")
    assert len(screens) == 2 == len({j["idempotency_key"] for j in screens})
    assert all(j["resource"] == "model:flash" for j in screens)


def test_ac01_empty_feed_is_recorded_as_success(clean_db, site):
    site.add_feed("/blog/empty.xml", [], etag='"empty-v1"')
    insert_source("src_empty", adapter_config={"feed_url": site.url("/blog/empty.xml")})
    assert tick()["polls_enqueued"] == 1
    _job, result = run_job("poll_source")
    assert result["outcome"] == "empty" and result["discovered"] == 0 and result["new"] == 0
    src = source_registry.get_source("src_empty")
    assert src["last_success_at"] is not None and src["consecutive_errors"] == 0
    assert src["last_error"] is None and src["item_count"] == 0
    poll = all_rows("SELECT * FROM source_polls")[0]
    assert poll["outcome"] == "empty" and poll["http_status"] == 200
    assert poll["finished_at"] >= poll["started_at"]


def test_poll_skips_a_source_still_in_backoff(clean_db, site):
    """A queue-level retry must not punch through Retry-After (ING-02)."""
    site.add_status("/a/feed.xml", 429, headers={"Retry-After": "600"}, body=b"slow")
    insert_source("src_bf", adapter_config={"feed_url": site.url("/a/feed.xml")})
    enqueue_poll("src_bf", "1")
    _job, outcome = run_job("poll_source")
    assert isinstance(outcome, runner.TransientError)
    assert site.hits("/a/feed.xml") == 1
    # the re-queued attempt runs, sees the backoff window, and returns without touching the network
    job_id = jobs_of("poll_source", source_id="src_bf")[0]["id"]
    with db.conn() as c:  # the queue re-queued it with its own backoff; let it run now
        c.execute("UPDATE jobs SET run_after = now() - interval '1 minute' WHERE id = %s", (job_id,))
    _job, result = run_job("poll_source")
    assert result == {"skipped": "backoff"}
    assert site.hits("/a/feed.xml") == 1, "no request while the source is parked"
    assert one_row("jobs", job_id)["state"] == "succeeded"


def test_poll_skips_disabled_source(clean_db, site):
    _ac01_feed(site)
    insert_source("src_off", enabled=False,
                  adapter_config={"feed_url": site.url("/blog/feed.xml")})
    assert tick()["polls_enqueued"] == 0  # the dispatcher never schedules it
    enqueue_poll("src_off", "manual")
    _job, result = run_job("poll_source")
    assert result == {"skipped": "disabled"}
    assert site.hits("/blog/feed.xml") == 0
    assert all_rows("SELECT * FROM source_polls") == []


def test_poll_requires_a_known_source_and_adapter(clean_db):
    enqueue_poll("src_ghost", "1")
    _job, outcome = run_job("poll_source")
    assert isinstance(outcome, runner.PermanentError)
    assert jobs_of("poll_source")[0]["state"] == "dead"

    insert_source("src_pigeon", adapter="carrier_pigeon")
    enqueue_poll("src_pigeon", "1")
    _job, outcome = run_job("poll_source")
    assert isinstance(outcome, runner.PermanentError)

    queue.enqueue("poll_source", {}, key="poll_source:nopayload:1")
    _job, outcome = run_job("poll_source")
    assert isinstance(outcome, runner.PermanentError)


def test_poll_carries_feed_content_into_the_extract_job(clean_db, site):
    site.add_page("/blog/basic.html", "article_basic.html")
    body = ("<article><h1>合成全文条目</h1>"
            "<p>这是摘要的完整版本，比截断版长很多，用来验证携带(feed content)路径不会重新抓取页面。"
            "第二段继续说明合成流程，包含 train_model 与 30% 之类的原文标记，以便检查逐字保留。</p>"
            "<p>第三段：仍然属于同一条目，不是真实新闻。</p></article>")
    site.add_feed("/blog/full.xml", [
        {"title": "合成全文条目", "link": site.url("/blog/basic.html"), "date": BASIC_RFC822,
         "summary": "合成摘要（截断版）。", "content": body},
    ])
    insert_source("src_full", adapter_config={"feed_url": site.url("/blog/full.xml")})
    tick()
    run_job("poll_source")
    extract_job = jobs_of("extract")[0]
    assert extract_job["payload"]["content_html"] == body
    assert extract_job["payload"]["has_feed_content"] is True
    assert extract_job["resource"] == "host:127.0.0.1"
    before = site.hits("/blog/basic.html")
    _job, result = run_job("extract")
    assert site.hits("/blog/basic.html") == before, "carried feed body means no extra fetch"
    texts = [s["text"] for s in all_rows(
        "SELECT text FROM source_segments WHERE revision_id = %s ORDER BY ordinal",
        result["revision_id"])]
    assert any("这是摘要的完整版本" in t and "逐字保留" in t for t in texts), texts
    assert result["scope"] in {"full_text", "partial_text"}


# ───────────────────────────── AC-02: 429 / 403 / healthy peer ─────────────────────────────
def test_ac02_rate_limit_backs_off_denial_is_dead_others_continue(clean_db, site):
    site.add_status("/a/feed.xml", 429, headers={"Retry-After": "120"}, body=b"slow down")
    site.add_status("/b/feed.xml", 403, body=b"no entry")
    site.add_page("/c/post.html", "article_traditional.html")
    site.add_feed("/c/feed.xml", [{"title": "合成傳統條目", "link": site.url("/c/post.html"),
                                   "date": "Sun, 03 May 2026 14:00:00 +0800"}])
    insert_source("src_a", priority=90, adapter_config={"feed_url": site.url("/a/feed.xml")})
    insert_source("src_b", priority=80, adapter_config={"feed_url": site.url("/b/feed.xml")})
    insert_source("src_c", priority=70, adapter_config={"feed_url": site.url("/c/feed.xml")})

    assert tick(datetime.now(UTC))["polls_enqueued"] == 3
    outcomes = [run_job("poll_source")[1] for _ in range(3)]
    assert isinstance(outcomes[0], runner.TransientError), "429 retries later"
    assert isinstance(outcomes[1], runner.RightsDenied), "403 is never retried"
    assert isinstance(outcomes[2], dict), "the healthy source is unaffected"

    job_a = jobs_of("poll_source", source_id="src_a")[0]
    assert job_a["state"] == "queued" and job_a["error_class"] == "transient"
    assert job_a["attempts"] == 1 and job_a["run_after"] > datetime.now(UTC)
    src_a = source_registry.get_source("src_a")
    assert src_a["consecutive_errors"] == 1
    gap = (src_a["backoff_until"] - datetime.now(UTC)).total_seconds()
    assert 100 < gap < 130, f"Retry-After: 120 not honoured ({gap}s)"
    assert "429" in src_a["last_error"]

    job_b = jobs_of("poll_source", source_id="src_b")[0]
    assert job_b["state"] == "dead" and job_b["error_class"] == "rights"
    src_b = source_registry.get_source("src_b")
    assert src_b["enabled"] is True, "kept enabled but parked for a day; the editor decides"
    day_gap = (src_b["backoff_until"] - datetime.now(UTC)).total_seconds()
    assert 23 * 3600 < day_gap < 24 * 3600 + 120
    assert src_b["consecutive_errors"] == 1

    src_c = source_registry.get_source("src_c")
    assert src_c["last_success_at"] is not None and src_c["consecutive_errors"] == 0
    assert src_c["backoff_until"] is None and src_c["item_count"] == 1
    assert article_for("/c/post.html")["original_title"] == "合成傳統條目"
    polls = {r["outcome"]: r for r in all_rows("SELECT * FROM source_polls")}
    assert {"rate_limited", "denied", "ok"} <= set(polls)
    assert polls["rate_limited"]["retry_after_s"] == 120 and polls["rate_limited"]["http_status"] == 429
    assert polls["denied"]["http_status"] == 403
    assert polls["ok"]["discovered"] == 1 and polls["ok"]["new_items"] == 1
    assert all(p["finished_at"] is not None for p in polls.values())


def test_ac02_repeated_transient_errors_widen_the_backoff(clean_db, site):
    site.add_status("/a/feed.xml", 500, body=b"boom")
    insert_source("src_flaky", adapter_config={"feed_url": site.url("/a/feed.xml")})
    with db.conn() as c:
        c.execute("UPDATE sources SET consecutive_errors = 4 WHERE id = 'src_flaky'")
    enqueue_poll("src_flaky", "1")
    _job, outcome = run_job("poll_source")
    assert isinstance(outcome, runner.TransientError)
    src = source_registry.get_source("src_flaky")
    assert src["consecutive_errors"] == 5
    gap = (src["backoff_until"] - datetime.now(UTC)).total_seconds()
    assert 3500 < gap < 3700, "the fifth consecutive error parks the source for an hour"
    assert all_rows("SELECT outcome FROM source_polls")[0]["outcome"] == "http_error"

    # fewer errors: no source-level backoff yet, only the queue's own retry
    insert_source("src_newish", adapter_config={"feed_url": site.url("/a/feed.xml")})
    enqueue_poll("src_newish", "1")
    run_job("poll_source")
    assert source_registry.get_source("src_newish")["backoff_until"] is None
    assert jobs_of("poll_source", source_id="src_newish")[0]["state"] == "queued"


def test_extract_transient_fetch_error_retries_without_changing_state(clean_db, site):
    site.add_page("/blog/basic.html", "article_basic.html")
    site.add_feed("/blog/feed.xml", [{"title": "合成条目", "link": site.url("/blog/basic.html"),
                                      "date": BASIC_RFC822}])
    insert_source("src_fetch", adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    assert run_job("poll_source")[1]["new"] == 1
    site.replace_with_status("/blog/basic.html", 503, b"<html>down</html>")
    _job, outcome = run_job("extract")
    assert isinstance(outcome, runner.TransientError)
    assert jobs_of("extract")[0]["state"] == "queued"
    assert article_for("/blog/basic.html")["status"] == "discovered"
    assert all_rows("SELECT * FROM article_revisions") == []


def test_extract_permanent_fetch_error_fails_the_article(clean_db, site):
    site.add_page("/blog/basic.html", "article_basic.html")
    site.add_feed("/blog/feed.xml", [{"title": "合成消失条目", "link": site.url("/blog/basic.html"),
                                      "date": BASIC_RFC822}])
    insert_source("src_gone", adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    run_job("poll_source")
    site.replace_with_status("/blog/basic.html", 410, b"<html>gone</html>")
    _job, outcome = run_job("extract")
    assert isinstance(outcome, runner.PermanentError)
    assert article_for("/blog/basic.html")["status"] == "failed"
    assert article_for("/blog/basic.html")["status_reason"].startswith("fetch:")
    assert jobs_of("extract")[0]["state"] == "dead"


def test_extract_rights_modes(clean_db, site):
    site.add_page("/blog/basic.html", "article_basic.html")
    site.add_page("/secret/hidden.html", "article_basic.html")
    site.add_feed("/link/feed.xml", [{"title": "合成链接条目", "link": site.url("/blog/basic.html"),
                                      "date": BASIC_RFC822, "summary": "合成摘要：仅有链接权限。"}])
    site.add_feed("/robotsfeed.xml", [{"title": "合成受限条目",
                                       "link": site.url("/secret/hidden.html"),
                                       "date": BASIC_RFC822,
                                       "summary": "合成摘要：页面被 robots 禁止。"}])
    insert_source("src_link", priority=60, rights_mode="link_only",
                  adapter_config={"feed_url": site.url("/link/feed.xml")})
    insert_source("src_robots", priority=55, rights_mode="excerpt",
                  adapter_config={"feed_url": site.url("/robotsfeed.xml")})
    assert tick()["polls_enqueued"] == 2
    run_job("poll_source")
    run_job("poll_source")
    assert scalar("SELECT count(*) FROM articles") == 2

    # link_only: the page must never even be requested
    before = site.hits("/blog/basic.html")
    _job, result = run_job("extract")
    assert site.hits("/blog/basic.html") == before
    assert result["scope"] == "title_only" and result["stored_text"] is False
    rev = revision_of(result["revision_id"])
    assert rev["stored_text"] is False and rev["extraction_scope"] == "title_only"
    assert rev["rights_mode"] == "link_only" and rev["simhash"] is None
    assert rev["rights_decision"]["basis"] == "owned_fixture"
    assert rev["rights_decision"]["source_mode"] == "link_only"
    assert rev["rights_decision"]["decided_at"]
    assert all_rows("SELECT * FROM source_segments WHERE revision_id = %s", rev["id"]) == []
    article = article_for("/blog/basic.html")
    assert article["status"] == "extracted"
    assert article["current_revision_id"] == rev["id"], "even a title-only revision is the current one"
    assert len(jobs_of("screen")) == 1

    # robots-disallowed page: keep the feed excerpt, mark it blocked, do not retry
    _job, outcome = run_job("extract")
    assert isinstance(outcome, runner.RightsDenied)
    article = article_for("/secret/hidden.html")
    assert one_row("jobs", jobs_of("extract", article_id=article["id"])[0]["id"])["state"] == "dead"
    assert article["status"] == "blocked"
    rev = all_rows("SELECT * FROM article_revisions WHERE article_id = %s", article["id"])[0]
    assert rev["extraction_status"] == "blocked" and rev["extraction_scope"] == "feed_excerpt"
    assert [s["text"] for s in all_rows(
        "SELECT text FROM source_segments WHERE revision_id = %s", rev["id"])] \
        == ["合成摘要：页面被 robots 禁止。"]
    assert len(jobs_of("screen")) == 1, "a blocked revision is not sent to screening"


# ───────────────────────────── AC-03: unknown date + superseded artifacts ─────────────────────────────
def test_ac03_unknown_date_stays_unknown(clean_db, site):
    site.add_page("/blog/nodate.html", "article_no_date.html")
    site.add_feed("/blog/feed.xml", [{"title": "无日期评测记录（合成示例）",
                                      "link": site.url("/blog/nodate.html"), "date": None}])
    insert_source("src_nodate", adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    run_job("poll_source")
    assert article_for("/blog/nodate.html")["published_at"] is None
    _job, result = run_job("extract")
    assert result["scope"] == "full_text"
    article = article_for("/blog/nodate.html")
    assert article["published_at"] is None, "discovery time must not become publication time (ING-05)"
    assert article["published_at_raw"] is None
    assert article["status"] == "extracted" and article["discovered_at"] <= datetime.now(UTC)
    assert not revision_of(result["revision_id"])["raw_meta"].get("published_at_raw")


def test_ac03_content_change_supersedes_derived_artifacts(clean_db, site):
    serving = {"name": "article_basic.html"}
    site.add_page("/blog/changed.html", lambda: serving["name"])
    site.add_feed("/blog/feed.xml", [{"title": "开源模型训练笔记（合成示例）",
                                      "link": site.url("/blog/changed.html"),
                                      "date": BASIC_RFC822}])
    insert_source("src_change", rights_mode="excerpt",
                  adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    run_job("poll_source")
    article = article_for("/blog/changed.html")
    _job, first = run_job("extract")
    assert first["scope"] == "full_text"
    assert article_for("/blog/changed.html")["current_revision_id"] == first["revision_id"]

    # a derived summary exists for revision 1 (inserted here: the summariser is a later stage)
    run_id, sum_id = ids.new_id("run"), ids.new_id("sum")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO processing_runs (id, stage, article_id, revision_id, provider,
                                         requested_model, started_at, outcome)
            VALUES (%s, 'summarize', %s, %s, 'fake', 'fake/test-model', now(), 'ok')
            """,
            (run_id, article["id"], first["revision_id"]),
        )
        c.execute(
            """
            INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en,
                                          data, status)
            VALUES (%s, %s, %s, 1, 'full_text', 'Synthetic title', '{"tldr": []}'::jsonb, 'passed')
            """,
            (sum_id, first["revision_id"], run_id),
        )

    serving["name"] = "article_updated.html"
    queue.enqueue("extract", {"article_id": article["id"]},
                  key=f"extract:{article['id']}:reprocess")
    _job, second = run_job("extract")
    assert second["scope"] == "full_text" and second["revision_id"] != first["revision_id"]
    article = article_for("/blog/changed.html")
    assert article["current_revision_id"] == second["revision_id"]
    assert article["status"] == "extracted"
    revisions = all_rows("SELECT ordinal, content_hash FROM article_revisions"
                         " WHERE article_id = %s ORDER BY ordinal", article["id"])
    assert [r["ordinal"] for r in revisions] == [1, 2]
    assert revisions[0]["content_hash"] != revisions[1]["content_hash"]
    assert one_row("summary_versions", sum_id)["status"] == "superseded", \
        "a source update invalidates derived outputs of that revision (PROV-04 / AC-03)"
    assert len(jobs_of("screen")) == 2, "the new revision is screened"
    assert article["published_at"] == BASIC_PUBLISHED, "the update must not invent a new date"

    # re-extracting the same version 2 changes nothing at all
    queue.enqueue("extract", {"article_id": article["id"]}, key=f"extract:{article['id']}:again")
    _job, again = run_job("extract")
    assert again.get("unchanged") is True
    assert len(all_rows("SELECT * FROM article_revisions WHERE article_id = %s", article["id"])) == 2


def test_near_duplicate_copy_is_linked_to_the_earlier_one(clean_db, site):
    # /two/post.html is a republication of /one/post.html: same body, different title and URL,
    # so exact hashing cannot catch it — the simhash must (ING-04).
    site.add_page("/one/post.html", "article_basic.html")
    site.add_page("/two/post.html", "article_syndicated.html")
    site.add_feed("/one/feed.xml", [{"title": "开源模型训练笔记（合成示例）",
                                     "link": site.url("/one/post.html"), "date": BASIC_RFC822}])
    site.add_feed("/two/feed.xml", [{"title": "开源模型训练笔记（合成示例·转载）",
                                     "link": site.url("/two/post.html"), "date": BASIC_RFC822,
                                     "summary": "合成摘要：转载版本。"}])
    insert_source("src_one", priority=60, adapter_config={"feed_url": site.url("/one/feed.xml")})
    insert_source("src_two", priority=55, rights_basis="unknown",
                  adapter_config={"feed_url": site.url("/two/feed.xml")})
    tick()
    run_job("poll_source")
    run_job("poll_source")
    run_job("extract")
    run_job("extract")
    first, second = article_for("/one/post.html"), article_for("/two/post.html")
    assert second["duplicate_of"] == first["id"] and first["duplicate_of"] is None
    relations = all_rows("SELECT * FROM article_relations")
    assert len(relations) == 1 and relations[0]["relation"] == "syndicated"  # other source
    assert relations[0]["from_article"] == second["id"]
    assert relations[0]["to_article"] == first["id"]
    assert relations[0]["evidence"]["hamming"] <= 6
    assert second["status"] == "extracted", "screening (a later stage) decides what to skip"


def test_extract_retries_an_empty_body(clean_db, site):
    site.add_page("/blog/basic.html", "article_basic.html")
    site.add_feed("/blog/feed.xml", [{"title": "合成空响应条目", "link": site.url("/blog/basic.html"),
                                      "date": BASIC_RFC822}])
    insert_source("src_emptybody", adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    run_job("poll_source")
    site.httpd.routes["/blog/basic.html"] = lambda handler: handler._send(200, b"   \n")
    _job, outcome = run_job("extract")
    assert isinstance(outcome, runner.TransientError)
    assert article_for("/blog/basic.html")["status"] == "discovered"
    assert all_rows("SELECT * FROM article_revisions") == []


def test_re_extract_of_a_screened_article_makes_a_revision_without_crashing(clean_db, site):
    """Reprocessing must not fight the state table (§3 has no backwards edge from screened)."""
    serving = {"name": "article_basic.html"}
    site.add_page("/blog/changed.html", lambda: serving["name"])
    site.add_feed("/blog/feed.xml", [{"title": "开源模型训练笔记（合成示例）",
                                      "link": site.url("/blog/changed.html"),
                                      "date": BASIC_RFC822}])
    insert_source("src_screened", rights_mode="excerpt",
                  adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    run_job("poll_source")
    article = article_for("/blog/changed.html")
    _job, first = run_job("extract")
    with db.conn() as c:  # pretend the screening stage already ran
        state.transition(c, article["id"], "screened")

    serving["name"] = "article_updated.html"
    queue.enqueue("extract", {"article_id": article["id"]},
                  key=f"extract:{article['id']}:reprocess")
    _job, second = run_job("extract")
    assert second["revision_id"] != first["revision_id"]
    article = article_for("/blog/changed.html")
    assert article["status"] == "screened", "the later stage's progress is not rolled back"
    assert article["current_revision_id"] == second["revision_id"]
    screen_keys = {j["idempotency_key"] for j in jobs_of("screen")}
    assert screen_keys == {f"screen:{article['id']}:{first['revision_id']}",
                           f"screen:{article['id']}:{second['revision_id']}"}


# ───────────────────────────── extraction unit tests ─────────────────────────────
def test_extract_article_keeps_code_and_punctuation():
    result = extract_article((FIXTURES / "html" / "article_basic.html").read_text(encoding="utf-8"),
                             "http://example.test/blog/basic.html")
    assert result.title == "开源模型训练笔记（合成示例）"
    assert result.author == "Example Lab 合成作者"
    assert result.published_at == BASIC_PUBLISHED
    assert result.published_at_raw == "2026-05-01T09:30:00+08:00"
    assert result.language == "zh-Hans" and result.scope == "full_text"

    code = [s for s in result.segments if s.kind == "code"]
    assert len(code) == 1, [s.kind for s in result.segments]
    assert code[0].text == ("def train(model, data):\n"
                            "    for epoch in range(3):\n"
                            "        loss = step(model, data)\n"
                            "    return loss")

    prose = "\n".join(s.text for s in result.segments if s.kind != "code")
    for token in ("——", "「开放权重」", "、", "30%", "train_model", "1:3", "3e-4", "。"):
        assert token in prose, f"{token} lost from the extracted text"
    kinds = [s.kind for s in result.segments]
    assert kinds[0] == "h" and "quote" in kinds and kinds[-1] == "p"
    assert sum(1 for s in result.segments if s.kind == "li") == 3


def test_extract_article_fenced_code_and_traditional_script():
    fenced = extract_article((FIXTURES / "html" / "article_no_date.html").read_text(encoding="utf-8"),
                             "http://example.test/blog/nodate.html")
    assert fenced.published_at is None and fenced.published_at_raw is None
    blocks = [s for s in fenced.segments if s.kind == "code"]
    assert len(blocks) == 1
    assert blocks[0].text == ("```python\n"
                              "def score(items, weights):\n"
                              "    total = 0.0\n"
                              "    for item in items:\n"
                              "        total += item * weights.get(item, 1)\n"
                              "    return round(total, 3)\n"
                              "```")

    trad = extract_article((FIXTURES / "html" / "article_traditional.html").read_text(encoding="utf-8"),
                           "http://example.test/blog/trad.html")
    assert trad.language == "zh-Hant"
    assert trad.published_at == datetime(2026, 5, 3, 6, 0, tzinfo=UTC)
    assert "傳統中文" in trad.text and "／" not in trad.text
    assert next(iter(s.kind for s in trad.segments)) == "h"


def test_extract_article_empty_and_thin_pages():
    assert extract_article("", "http://example.test/x.html").segments == []
    assert extract_article("", "http://example.test/x.html").scope == "partial_text"
    thin = extract_article(
        "<html><body><article><p>第一段：这是一个几乎没有结构的合成页面。</p>"
        "<p>第二段：仍然包含足够的中文文字以便抽取（合成），用来测试回退路径。</p></article>"
        "<div class='nav'>导航与页脚</div></body></html>",
        "http://example.test/blog/thin.html")
    assert thin.scope in {"full_text", "partial_text"}
    assert thin.language == "zh-Hans"
    assert any("第一段" in s.text for s in thin.segments)


def test_language_detection_boundaries():
    from cain.extract.extract import detect_language

    assert detect_language("This article is entirely in English, about models.") == "en"
    assert detect_language("这篇合成文章讨论模型训练与评测，几乎没有英文。") == "zh-Hans"
    assert detect_language("這篇合成文章討論模型訓練與評測。") == "zh-Hant"
    assert detect_language("") is None
    # Chinese still dominates when a few Latin identifiers appear (they stay verbatim, ING-06)
    assert detect_language("本文討論 GPT-4 與 Llama 的訓練成本與評測結果。") == "zh-Hant"
    assert detect_language("This blurb mixes English with 中文 but is mostly English prose here.") \
        == "en"


# ───────────────────────────── wiring / payload details ─────────────────────────────
def test_pipeline_registry_loads_implemented_stages():
    loaded = registry.load_all()
    assert {"poll_source", "extract", "screen", "summarize", "review_summary", "translate",
            "review_translation", "publish", "trends_job", "featured_job", "reconcile"} <= set(loaded)
    assert {"poll_source", "extract"} <= set(runner.HANDLERS)
    # the list is append-only and every name is a real module or a known future stage
    assert registry.STAGE_MODULES[:2] == ("poll_source", "extract")
    assert set(registry.STAGE_MODULES) >= {"screen", "translate", "publish", "trends_job", "reconcile"}


def test_run_dispatcher_loops_until_stopped(clean_db, monkeypatch):
    calls: list[object] = []
    stop = threading.Event()

    def fake_tick(now=None):
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("database is down")  # a failing tick must not kill the dispatcher
        stop.set()

    monkeypatch.setattr("cain.jobs.scheduler.tick", fake_tick)
    scheduler.run_dispatcher(stop, interval_s=1)
    assert len(calls) == 2, "tick runs repeatedly until the stop event is set"


def test_extract_payload_only_carries_content_when_the_feed_ships_it(clean_db, site):
    site.add_page("/blog/basic.html", "article_basic.html")
    _ac01_feed(site)
    insert_source("src_nocarry", adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    run_job("poll_source")
    for job in jobs_of("extract"):
        assert "content_html" not in job["payload"], "summary-only feeds carry no body"
        assert job["payload"].get("has_feed_content") is not True


def test_extract_twice_on_a_link_only_source_makes_one_revision(clean_db, site):
    site.add_page("/blog/basic.html", "article_basic.html")
    site.add_feed("/blog/feed.xml", [{"title": "合成链接条目", "link": site.url("/blog/basic.html"),
                                      "date": BASIC_RFC822}])
    insert_source("src_link2", rights_mode="link_only",
                  adapter_config={"feed_url": site.url("/blog/feed.xml")})
    tick()
    run_job("poll_source")
    article_id = article_for("/blog/basic.html")["id"]
    _job, first = run_job("extract")
    queue.enqueue("extract", {"article_id": article_id}, key=f"extract:{article_id}:again")
    _job, again = run_job("extract")
    assert again["revision_id"] == first["revision_id"]
    assert len(all_rows("SELECT * FROM article_revisions WHERE article_id = %s", article_id)) == 1
    assert len(jobs_of("screen")) == 1


def test_extract_fills_language_and_revision_title(clean_db, site):
    # the feed said nothing about language; the page is traditional Chinese
    site.add_page("/c/post.html", "article_traditional.html")
    site.add_feed("/c/feed.xml", [{"title": "合成傳統條目", "link": site.url("/c/post.html"),
                                   "date": "Sun, 03 May 2026 14:00:00 +0800"}])
    insert_source("src_lang", rights_mode="excerpt",
                  adapter_config={"feed_url": site.url("/c/feed.xml")})
    tick()
    run_job("poll_source")
    assert article_for("/c/post.html")["language"] is None, "unknown from the feed stays unknown"
    _job, result = run_job("extract")
    article = article_for("/c/post.html")
    assert article["language"] == "zh-Hant" and article["status"] == "extracted"
    rev = revision_of(result["revision_id"])
    assert rev["title"] == "合成傳統條目"  # D-036: the feed item's headline wins over the page <title>
    assert rev["parser_version"] == "extract-1"
    assert rev["simhash"] is not None and -2**63 <= rev["simhash"] < 2**63
    assert rev["raw_meta"]["url"] == site.url("/c/post.html")
    assert rev["raw_meta"]["origin"] == "page" and rev["raw_meta"]["language"] == "zh-Hant"
    assert rev["rights_decision"]["source_mode"] == "excerpt"
    segments = all_rows("SELECT id, ordinal, kind, text, text_hash FROM source_segments"
                        " WHERE revision_id = %s ORDER BY ordinal", rev["id"])
    assert [s["id"] for s in segments] == [f'{rev["id"]}:s{s["ordinal"]}' for s in segments]
    assert [s["ordinal"] for s in segments] == list(range(1, len(segments) + 1))
    assert all(len(s["text_hash"]) == 64 for s in segments)


# ───────────────────────────── state machine (PIPE-04) ─────────────────────────────
def _article(status: str = "discovered") -> str:
    insert_source("src_state")
    article_id = ids.new_id("art")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                  status)
            VALUES (%s, 'src_state', %s, 'fp', '合成状态机文章', %s)
            """,
            (article_id, f"http://example.test/state/{article_id}", status),
        )
    return article_id


def test_state_machine_table_matches_the_contract():
    assert state.ALLOWED["discovered"] >= {"extracted", "skipped", "withdrawn"}
    assert state.ALLOWED["extracted"] >= {"screened", "skipped"}
    assert state.ALLOWED["screened"] >= {"enriching", "skipped", "review_required"}
    assert state.ALLOWED["enriching"] >= {"eligible", "review_required", "skipped"}
    assert state.ALLOWED["review_required"] >= {"eligible", "skipped"}
    assert state.ALLOWED["eligible"] >= {"published", "blocked"}
    assert state.ALLOWED["published"] >= {"superseded", "withdrawn"}
    assert state.ALLOWED["withdrawn"] >= {"eligible"}  # editor restore (AC-21)
    assert state.STATES == set(state.ALLOWED)
    # “any → failed|blocked|withdrawn” holds for every state (§3)
    for current in state.ALLOWED:
        assert {"failed", "blocked", "withdrawn"} - {current} <= state.ALLOWED[current], current


def test_state_machine_transitions_are_enforced(clean_db):
    article_id = _article()
    with db.conn() as c:
        state.transition(c, article_id, "extracted")
    assert one_row("articles", article_id)["status"] == "extracted"
    with pytest.raises(ValueError, match="illegal"), db.conn() as c:
        state.transition(c, article_id, "published")
    with db.conn() as c:  # any state can reach the terminal ones, with a reason
        state.transition(c, article_id, "withdrawn", "editor request")
    row = one_row("articles", article_id)
    assert row["status"] == "withdrawn" and row["status_reason"] == "editor request"
    with pytest.raises(ValueError, match="unknown article status"), db.conn() as c:
        state.transition(c, article_id, "made_up")
    with db.conn() as c:
        state.transition(c, article_id, "eligible")  # restore
        state.transition(c, article_id, "blocked", "rights")
        state.transition(c, article_id, "discovered")  # re-run after a fix
        state.transition(c, article_id, "extracted")
    assert one_row("articles", article_id)["status"] == "extracted"
    with db.conn() as c:  # same-state re-runs are a no-op, not an error
        state.transition(c, article_id, "extracted", "already done")
    assert one_row("articles", article_id)["status_reason"] is None


def test_state_transition_rejects_unknown_article(clean_db):
    with pytest.raises(ValueError, match="not found"), db.conn() as c:
        state.transition(c, "art_missing", "extracted")
