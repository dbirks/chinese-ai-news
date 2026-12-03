"""Acceptance harness (spec §16, AC-01..AC-29): a synthetic mini-web served locally, real pipeline stages, fake models.

Fixtures
- ``web``: a local HTTP server for the test. ``web.article(path, title, paragraphs, date=...)`` serves a page,
  ``web.feed(path, items)`` an RSS feed, ``web.status(path, code, headers)`` an error, ``web.hits(path)`` counts requests.
- ``pipe``: ``pipe.source(id, rights_mode=..., items=[...])`` creates a feed + pages + a ``sources`` row in one call
  (items are dicts: slug, title, paragraphs, date (RFC-822 or None), author);
  ``pipe.drain()`` runs ``scheduler.tick()`` then every claimable job until the queue is idle (single thread,
  deterministic; model calls hit the deterministic FakeProvider).
- ``client``: FastAPI TestClient for the public + admin API. ``admin(client)`` logs in (token "acc-token").
- ``fake``: the FakeProvider singleton (``fake.script[SchemaName] = [...]`` to inject outputs/failures).
Every page text here is synthetic (sources are "示例…" / Example Lab).
"""
from __future__ import annotations

import http.server
import ipaddress
import random
import socket
import threading
from datetime import UTC, datetime
from email.utils import format_datetime
from xml.sax.saxutils import escape

import pytest
from fastapi.testclient import TestClient

from cain import config, db
from cain.db import Jsonb
from cain.fetch import robots
from cain.jobs import queue, runner, scheduler
from cain.pipeline import registry

ROBOTS = b"User-agent: *\nDisallow: /private\nAllow: /\n"
ADMIN_TOKEN = "acc-token"


# ───────────── environment ─────────────
@pytest.fixture(autouse=True)
def _env(monkeypatch, clean_db):
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)
    monkeypatch.setattr(config.settings(), "admin_token", ADMIN_TOKEN)

    def getaddrinfo(host, port=0, *args, **kwargs):  # IP literals only: tests never resolve real hosts
        host = str(host)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise AssertionError(f"acceptance test tried to resolve {host!r}") from None
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    robots.reset()
    saved = dict(runner.HANDLERS)
    registry.load_all()
    from cain.providers import fake_generators, router

    fake = router.fake_provider()
    fake.reset()
    fake_generators.install()
    from cain.glossary.seed import load_seed

    load_seed()
    yield
    fake.reset()
    runner.HANDLERS.clear()
    runner.HANDLERS.update(saved)
    robots.reset()


@pytest.fixture(autouse=True)
def _publication_policy(monkeypatch):
    """Run the acceptance walkthroughs under the shipped publication policy (ADR 0005, D-038).

    The scenarios drive the whole pipeline, so every story they publish ends up with a complete,
    reviewed translation and an approved summary — exactly what the site requires. The policy is
    pinned here through :mod:`publication_policy` so the walkthroughs do not depend on what the
    operator happens to have tuned in ``config/pipeline.toml`` today.
    """
    from publication_policy import set_publication

    return set_publication(monkeypatch, require_summary=True, max_chars=20000)


@pytest.fixture
def fake():
    from cain.providers import router

    return router.fake_provider()


# ───────────── local web ─────────────
class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send(self, status: int, body: bytes = b"", ctype: str = "text/html; charset=utf-8",
             headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        self.server.hits[path] = self.server.hits.get(path, 0) + 1
        if path == "/robots.txt":
            return self.send(200, ROBOTS, "text/plain; charset=utf-8")
        route = self.server.routes.get(path)
        if route is None:
            return self.send(404, b"not found")
        route(self)


class Web:
    def __init__(self, httpd: _Server):
        self.httpd = httpd
        self.base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def url(self, path: str) -> str:
        return self.base + path

    def hits(self, path: str) -> int:
        return self.httpd.hits.get(path, 0)

    def raw(self, path: str, body: bytes, ctype: str = "text/html; charset=utf-8", status: int = 200,
            headers: dict | None = None) -> None:
        self.httpd.routes[path] = lambda h: h.send(status, body, ctype, headers)

    def status(self, path: str, code: int, headers: dict | None = None) -> None:
        self.raw(path, b"", status=code, headers=headers)

    def article(self, path: str, title: str, paragraphs: list[str], *, author: str | None = None) -> None:
        ps = "".join(f"<p>{escape(p)}</p>" for p in paragraphs)
        by = f'<p class="byline">作者：{escape(author)}</p>' if author else ""
        html = (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{escape(title)}</title>'
                f'</head><body><nav>首页 | 关于</nav><article><h1>{escape(title)}</h1>{by}{ps}</article>'
                f'<footer>示例页脚</footer></body></html>')
        self.raw(path, html.encode("utf-8"))

    def feed(self, path: str, items: list[dict]) -> None:
        parts = []
        for it in items:
            date = f"<pubDate>{it['date']}</pubDate>" if it.get("date") else ""
            author = f"<author>{escape(it['author'])}</author>" if it.get("author") else ""
            parts.append(f"<item><title>{escape(it['title'])}</title><link>{escape(it['link'])}</link>{date}"
                         f"{author}<description>{escape(it.get('summary', ''))}</description></item>")
        body = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>示例源</title>'
                f'<link>{self.base}/</link>{"".join(parts)}</channel></rss>')
        self.raw(path, body.encode("utf-8"), "application/rss+xml; charset=utf-8")


@pytest.fixture
def web():
    httpd = None
    for _ in range(50):
        try:
            httpd = _Server(("127.0.0.1", random.randint(9600, 9699)), _Handler)
            break
        except OSError:
            continue
    assert httpd is not None, "no free port in 9600-9699"
    httpd.routes, httpd.hits = {}, {}
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield Web(httpd)
    httpd.shutdown()
    httpd.server_close()


def rfc822(dt: datetime) -> str:
    return format_datetime(dt.astimezone(UTC), usegmt=True)


# ───────────── pipeline driver ─────────────
class Pipe:
    def __init__(self, web: Web):
        self.web = web

    def source(self, source_id: str, *, items: list[dict], rights_mode: str = "full",
               rights_basis: str = "owner_accepted", source_type: str = "independent_blog",
               priority: int = 50, affiliation: str | None = None, max_excerpt_chars: int = 0,
               section_hint: str = "open_source") -> dict:
        feed_path = f"/{source_id}/feed.xml"
        feed_items = []
        for it in items:
            path = f"/{source_id}/{it['slug']}.html"
            if it.get("paragraphs") is not None:
                self.web.article(path, it["title"], it["paragraphs"], author=it.get("author"))
            feed_items.append({"title": it["title"], "link": self.web.url(path), "date": it.get("date"),
                               "author": it.get("author"), "summary": it.get("summary", "")})
        self.web.feed(feed_path, feed_items)
        row = {
            "id": source_id, "name": f"{source_id} (sample)", "homepage": self.web.url(f"/{source_id}/"),
            "source_type": source_type, "adapter": "rss",
            "adapter_config": {"feed_url": self.web.url(feed_path)}, "enabled": True,
            "poll_interval_s": 3600, "priority": priority, "rights_mode": rights_mode,
            "rights_basis": rights_basis, "allow_model_processing": True, "affiliation": affiliation,
            "max_excerpt_chars": max_excerpt_chars, "section_hint": section_hint,
            "next_due_at": datetime(2026, 1, 1, tzinfo=UTC),
        }
        keys = list(row)
        vals = [Jsonb(v) if k == "adapter_config" else v for k, v in row.items()]
        with db.conn() as c:
            c.execute(f"INSERT INTO sources ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))})", vals)
        return row

    def drain(self, max_jobs: int = 2000, *, tick: bool = True) -> dict:
        """Tick the dispatcher once, then run jobs until nothing is claimable."""
        if tick:
            scheduler.tick()
        ran = 0
        while ran < max_jobs:
            if not runner.run_one("acc-worker", limits={}, lease_s=600):
                break
            ran += 1
        assert ran < max_jobs, "queue did not drain"
        return {"ran": ran, **queue.stats()}


@pytest.fixture
def pipe(web):
    return Pipe(web)


@pytest.fixture
def client():
    from cain.api.app import create_app

    with TestClient(create_app()) as c:
        yield c


def admin(client: TestClient) -> TestClient:
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert r.status_code == 200, r.text
    client.headers.update({"X-CSRF": "1"})
    return client


def rows(sql: str, *params) -> list[dict]:
    with db.conn() as c:
        return c.execute(sql, params).fetchall()


def scalar(sql: str, *params):
    with db.conn() as c:
        row = c.execute(sql, params).fetchone()
    return None if row is None else next(iter(row.values()))
