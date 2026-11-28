"""Adapter tests (SRC-04, ING-01..07): RSS/Atom + declarative HTML lists.

No internet: fixtures from /fixtures are served by a local http.server (fetch_allow_private is a
test-only switch) and the autouse DNS guard below fails loudly if anything tries a real lookup.
"""
from __future__ import annotations

import http.server
import ipaddress
import pathlib
import random
import socket
import threading
from datetime import UTC, datetime

import pytest

from cain import config
from cain.fetch import robots, safe
from cain.sources.adapters import ADAPTERS, FeedItem, HtmlListAdapter, PollResult, RssAdapter, SourceAdapter

FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures"
# the fixture feeds use this made-up domain for item links (they are not fetched by adapters)
EX = "http://example.test"
RSS_ETAG = '"rss-v1"'

ROBOTSBODY = {
    "allow": b"User-agent: *\nAllow: /\n",
    "disallow_ua": b"User-agent: ChineseAINewsBot\nDisallow: /\n",
    "disallow_all": b"User-agent: *\nDisallow: /\n",
    "missing": None,          # robots.txt itself answers 404
    "denied": b"secret",      # robots.txt itself answers 401
    "server_error": b"boom",  # robots.txt itself answers 500
}


@pytest.fixture(autouse=True)
def allow_private(monkeypatch):
    """Tests only: permit the loopback fixture server on a high port."""
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    """Nothing in these tests may resolve a name — IP literals only."""

    def getaddrinfo(host, port=0, *args, **kwargs):
        host = str(host)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise AssertionError(f"test tried to resolve {host!r}")
        return [(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def fresh_robots():
    robots.reset()
    yield
    robots.reset()


class BaseHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    robots_mode = "allow"

    def log_message(self, *args):
        pass

    def _send(self, status, body=b"", *, headers=None, content_type="text/plain; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _file(self, name):
        return (FIXTURES / name).read_bytes()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/robots.txt":
            body = ROBOTSBODY[self.robots_mode]
            if body is None:
                self._send(404, b"")
            elif self.robots_mode == "denied":
                self._send(401, body)
            elif self.robots_mode == "server_error":
                self._send(500, body)
            else:
                self._send(200, body, content_type="text/plain; charset=utf-8")
        elif path == "/blog/feed.xml":
            if self.headers.get("If-None-Match") == RSS_ETAG:
                self._send(304)
            else:
                self._send(
                    200,
                    self._file("feeds/sample_rss.xml"),
                    headers={"ETag": RSS_ETAG, "Last-Modified": "Tue, 07 May 2024 02:00:00 GMT"},
                    content_type="application/rss+xml; charset=utf-8",
                )
        elif path == "/blog/atom.xml":
            self._send(200, self._file("feeds/sample_atom.xml"), content_type="application/atom+xml; charset=utf-8")
        elif path in ("/blog/index.html", "/blog/"):
            self._send(200, self._file("html/list_page.html"), content_type="text/html; charset=utf-8")
        elif path == "/blog/long.xml":
            text = "示例" * 3000  # oversized feed summary
            body = (
                '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>长摘要源</title>'
                "<item><title>长摘要</title><link>http://example.test/a</link><description>"
                + text
                + "</description></item></channel></rss>"
            ).encode("utf-8")
            self._send(200, body, content_type="application/rss+xml; charset=utf-8")
        else:
            self._send(404, b"unrouted")


@pytest.fixture
def start_server(request):
    """Start fixture servers on random ports in 9100-9199; stop them at teardown."""
    running = []

    def _start(robots_mode="allow"):
        last_error = None
        for _ in range(30):
            port = random.randint(9100, 9199)
            handler = type(f"Handler_{robots_mode}", (BaseHandler,), {"robots_mode": robots_mode})

            class Server(http.server.ThreadingHTTPServer):
                daemon_threads = True

                def handle_error(self, request, client_address):
                    pass  # the client may abort a stream mid-body; that is under test, not a bug

            try:
                httpd = Server(("127.0.0.1", port), handler)
            except OSError as exc:  # port busy (other workers use the same range)
                last_error = exc
                continue
            httpd.daemon_threads = True
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            running.append((httpd, thread))
            return f"http://127.0.0.1:{port}"
        raise RuntimeError(f"no free port in 9100-9199: {last_error}")

    yield _start
    for httpd, thread in running:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def rss_source(base, **extra):
    source = {
        "id": "src_example_blog",
        "homepage": f"{base}/blog/",
        "adapter_config": {"feed_url": f"{base}/blog/feed.xml"},
        "etag": None,
        "last_modified": None,
    }
    source.update(extra)
    return source


def html_source(base, **overrides):
    config = {
        "list_url": f"{base}/blog/index.html",
        "item": "article.post",
        "link": "a.post-link",
        "title": "h2.post-title",
        "date": "time.post-date",
        "date_attr": "datetime",
        "summary": "p.post-excerpt",
        "author": ".post-author",
    }
    config.update(overrides)
    return {"id": "src_example_html", "homepage": f"{base}/blog/", "adapter_config": config, "etag": None,
            "last_modified": None}


# --------------------------------------------------------------------------- registry


def test_registry_exposes_both_adapters():
    assert set(ADAPTERS) == {"rss", "html_list"}
    for adapter in ADAPTERS.values():
        assert isinstance(adapter, SourceAdapter)
        assert adapter.version


def test_adapter_classes_are_the_shared_instances():
    assert isinstance(ADAPTERS["rss"], RssAdapter)
    assert isinstance(ADAPTERS["html_list"], HtmlListAdapter)


# --------------------------------------------------------------------------- RSS


def test_rss_discover_normalizes_items(start_server):
    base = start_server("allow")
    result = ADAPTERS["rss"].discover(rss_source(base))
    assert isinstance(result, PollResult)
    assert result.not_modified is False and result.status == 200
    assert result.final_url.endswith("/blog/feed.xml")
    assert result.etag == RSS_ETAG
    assert result.last_modified == "Tue, 07 May 2024 02:00:00 GMT"
    assert len(result.items) == 3
    assert all(isinstance(item, FeedItem) for item in result.items)

    first = result.items[0]
    # tracking params dropped, identity param kept (ING-04)
    assert first.url == f"{EX}/blog/2024/train-notes?id=101"
    assert first.title == "示例：开源模型训练笔记（合成内容）"
    assert first.author == "张三（合成作者）"
    assert first.guid == "sample-guid-101"
    assert first.language == "zh-CN"  # inherited from the channel
    assert first.published_at == datetime(2024, 5, 7, 1, 30, tzinfo=UTC)
    assert first.published_raw == "Tue, 07 May 2024 01:30:00 GMT"
    assert first.published_at.tzinfo is not None
    # summary is plain text with the block tags turned into whitespace
    assert "<" not in first.summary and "href" not in first.summary
    assert "第一段" in first.summary and "第二段" in first.summary
    # full body survives untouched when the feed ships it
    assert "完整正文（第一段）" in first.content_html


def test_rss_unknown_date_stays_unknown(start_server):
    result = ADAPTERS["rss"].discover(rss_source(start_server("allow")))
    no_date = result.items[1]
    assert no_date.published_at is None
    assert no_date.published_raw is None
    assert no_date.author == "李四（合成作者）"


def test_rss_offset_dates_become_utc_and_fragments_go(start_server):
    result = ADAPTERS["rss"].discover(rss_source(start_server("allow")))
    third = result.items[2]
    assert "#" not in third.url  # fragment removed
    assert third.url == f"{EX}/blog/2024/benchmark.html"
    assert third.published_at == datetime(2024, 5, 7, 1, 0, tzinfo=UTC)  # 18:00 -0700
    assert third.published_raw == "Mon, 06 May 2024 18:00:00 -0700"


def test_rss_conditional_get_returns_not_modified(start_server):
    base = start_server("allow")
    result = ADAPTERS["rss"].discover(rss_source(base, etag=RSS_ETAG, last_modified="Tue, 07 May 2024 02:00:00 GMT"))
    assert result.not_modified is True
    assert result.items == []
    assert result.status == 304
    assert result.etag == RSS_ETAG  # validators are carried forward (SRC-02)


def test_rss_caps_oversized_summary(start_server):
    base = start_server("allow")
    source = rss_source(base, adapter_config={"feed_url": f"{base}/blog/long.xml"})
    result = ADAPTERS["rss"].discover(source)
    summary = result.items[0].summary
    assert len(summary) <= 2001 and summary.startswith("示例")


def test_rss_requires_feed_url():
    with pytest.raises(safe.FetchError) as excinfo:
        ADAPTERS["rss"].discover({"id": "x", "homepage": "", "adapter_config": {}})
    assert excinfo.value.error_class == "permanent"


# --------------------------------------------------------------------------- Atom


def test_atom_entries_with_full_content(start_server):
    base = start_server("allow")
    source = rss_source(base, adapter_config={"feed_url": f"{base}/blog/atom.xml"})
    result = ADAPTERS["rss"].discover(source)
    assert len(result.items) == 2

    entry = result.items[0]
    assert entry.url == f"{EX}/blog/2024/inference-tradeoffs"  # spm/ref removed
    assert entry.published_at == datetime(2024, 5, 7, 23, 15, tzinfo=UTC)  # +08:00 -> UTC
    assert entry.published_raw == "2024-05-08T07:15:00+08:00"
    assert entry.author == "王五（合成作者）"
    assert entry.guid == "urn:uuid:sample-entry-201"
    assert "<strong>" not in entry.summary and "带标签" in entry.summary
    assert "完整正文第一小节" in entry.content_html and "<pre>" in entry.content_html

    # `updated` alone must not be reported as a publication time (ING-05)
    updated_only = result.items[1]
    assert updated_only.published_at is None
    assert "纯文本完整正文" in updated_only.content_html


# --------------------------------------------------------------------------- HTML lists


def test_html_list_resolves_relative_links_and_dates(start_server):
    base = start_server("allow")
    result = ADAPTERS["html_list"].discover(html_source(base))
    assert result.status == 200 and result.final_url.endswith("/blog/index.html")
    assert result.not_modified is False
    # five article nodes on the page, one of them a tracking-param repeat of the first
    assert len(result.items) == 4
    urls = [item.url for item in result.items]
    assert urls[0] == f"{base}/blog/2024/train-notes.html"
    assert urls[1] == f"{base}/blog/2024/inference-tradeoffs.html"  # utm_source/scene stripped
    assert urls[2] == f"{base}/about.html"  # ../ resolved against the list URL
    assert urls[3] == f"{base}/blog/2024/benchmark-notes.html"
    assert len(set(urls)) == 4

    first = result.items[0]
    assert first.title == "开源模型训练笔记（合成第一条）"
    assert first.published_at == datetime(2024, 5, 6, 16, 0, tzinfo=UTC)  # naive -> Asia/Shanghai
    assert first.published_raw == "2024-05-07"
    assert first.author == "张三（合成作者）"
    assert "<strong>" not in first.summary and "训练" in first.summary
    assert first.content_html is None and first.guid == first.url

    # an explicit offset in the markup is respected, not re-guessed
    second = result.items[1]
    assert second.published_at == datetime(2024, 5, 6, 13, 5, tzinfo=UTC)


def test_html_list_honours_date_format_and_tz(start_server):
    base = start_server("allow")
    source = html_source(base, date_format="%Y-%m-%d", tz="UTC")
    result = ADAPTERS["html_list"].discover(source)
    assert result.items[0].published_at == datetime(2024, 5, 7, 0, 0, tzinfo=UTC)
    # the item whose datetime carries an offset does not match the pinned format:
    # keep the raw string, leave the timestamp unknown rather than guessing (ING-05)
    offset_item = next(item for item in result.items if "+08:00" in (item.published_raw or ""))
    assert offset_item.published_at is None
    assert offset_item.published_raw == "2024-05-06T21:05:00+08:00"


def test_html_list_max_items_and_defaults(start_server):
    base = start_server("allow")
    minimal = {"id": "src_min", "homepage": f"{base}/blog/", "etag": None, "last_modified": None,
               "adapter_config": {"list_url": f"{base}/blog/index.html", "item": "article.post",
                                  "link": "a.post-link", "max_items": 2}}
    result = ADAPTERS["html_list"].discover(minimal)
    assert len(result.items) == 2
    # without a "title" selector the link text is the title; no date selector -> unknown
    assert result.items[0].title.startswith("开源模型训练笔记")
    assert result.items[0].published_at is None and result.items[0].published_raw is None
    assert result.items[0].author is None and result.items[0].summary is None


def test_bad_adapter_config_is_a_permanent_error(start_server):
    base = start_server("allow")
    with pytest.raises(safe.FetchError) as excinfo:
        ADAPTERS["html_list"].discover(html_source(base, tz="Mars/Olympus_Mons"))
    assert excinfo.value.error_class == "permanent"
    with pytest.raises(safe.FetchError) as excinfo:
        ADAPTERS["html_list"].discover(html_source(base, max_items=0))
    assert excinfo.value.error_class == "permanent"


def test_html_list_needs_config():
    with pytest.raises(safe.FetchError) as excinfo:
        ADAPTERS["html_list"].discover({"adapter_config": {"list_url": "http://127.0.0.1:9199/x"}})
    assert excinfo.value.error_class == "permanent"


# --------------------------------------------------------------------------- robots


def test_robots_disallow_blocks_both_adapters(start_server):
    base = start_server("disallow_ua")
    with pytest.raises(safe.FetchError) as excinfo:
        ADAPTERS["rss"].discover(rss_source(base))
    assert excinfo.value.error_class == "rights"
    assert "robots" in str(excinfo.value)
    with pytest.raises(safe.FetchError) as excinfo:
        ADAPTERS["html_list"].discover(html_source(base))
    assert excinfo.value.error_class == "rights"


def test_robots_wildcard_disallow_blocks(start_server):
    base = start_server("disallow_all")
    assert robots.allowed(f"{base}/blog/feed.xml") is False


def test_robots_missing_file_allows(start_server):
    base = start_server("missing")
    assert robots.allowed(f"{base}/blog/feed.xml") is True
    assert ADAPTERS["rss"].discover(rss_source(base)).status == 200


def test_robots_auth_wall_disallows(start_server):
    base = start_server("denied")
    assert robots.allowed(f"{base}/blog/feed.xml") is False


def test_robots_network_error_allows_without_caching(start_server):
    base = start_server("server_error")
    assert robots.allowed(f"{base}/blog/feed.xml") is True
    assert robots.allowed(f"{base}/blog/feed.xml") is True  # re-checked, not cached
    assert robots.allowed(f"{base}/blog/feed.xml") is True


def test_robots_cache_is_per_origin_for_24h(start_server):
    base = start_server("allow")
    assert robots.allowed(f"{base}/blog/feed.xml") is True
    assert robots.allowed(f"{base}/blog/index.html") is True
    assert robots.allowed(f"{base}/blog/atom.xml") is True
    assert robots.cached_origins() == [base]


def test_robots_allow_rule_for_other_agent_does_not_block_us(start_server):
    base = start_server("allow")
    assert robots.allowed(f"{base}/blog/feed.xml", user_agent="SomeOtherBot") is True
    assert robots.origin_of("HTTP://Example.COM:8080/a?b=1#c") == "http://example.com:8080"


def test_parse_list_date_relative_and_month_day():
    from datetime import UTC, datetime

    from cain.sources.adapters.html_list import parse_list_date

    now = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)  # 16:00 in Shanghai
    assert parse_list_date("4小时前", now=now) == datetime(2026, 11, 28, 4, 0, tzinfo=UTC)
    assert parse_list_date("30分钟前", now=now) == datetime(2026, 11, 28, 7, 30, tzinfo=UTC)
    assert parse_list_date("11-27", now=now).date().isoformat() == "2026-11-27"
    assert parse_list_date("12-30", now=now).year == 2025  # would be in the future → last year
    assert parse_list_date("not a date", now=now) is None
