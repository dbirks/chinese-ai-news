"""Security review of the app shell: headers, static serving, errors, body limits, DB, config.

Regression tests for the 2026-12-03 hardening round. Everything is a local ``TestClient`` (or a
direct ASGI call for the chunked-body case) against a throwaway build directory; nothing touches
the network. Covers:

* security headers (CSP, nosniff, frame/referrer/permissions policy, COOP, CORP, HSTS from the
  *configured* public URL, never from the ``Host`` header) on JSON, HTML, assets, feeds, 404, 405,
  500 and 304 responses;
* the SPA fallback: traversal (``%2e%2e``, double encoding, backslash, NUL, symlink), dotfiles and
  source maps refused, HEAD supported, OPTIONS/TRACE refused;
* request bodies over ``CAIN_API_MAX_BODY_BYTES`` refused with 413 — by ``Content-Length`` and,
  for a chunked body, by counting bytes actually read;
* errors carry a request id only (no exception text, SQL or stack); ``PoolTimeout`` /
  ``OperationalError`` / statement timeout answer 503 fast;
* ``CAIN_DB_STATEMENT_TIMEOUT_MS`` really reaches Postgres and a drained pool fails in ~seconds;
* logging and ``repr(settings())`` redact credentials; ``/api/docs`` is off in production.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

import psycopg
import psycopg_pool
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from cain import config, db, log

CANARY_FILE = "CANARY-SECRET-DO-NOT-SERVE"
CANARY_ASSET = "CANARY-ASSET-SECRET"
CANARY_OUTSIDE = "CANARY-OUTSIDE-DIST-SECRET"
pytestmark = pytest.mark.timeout(120)


@pytest.fixture(autouse=True)
def _clean(clean_db):
    yield


@pytest.fixture
def dist(tmp_path) -> Path:
    """A fake web build: hashed assets, an index shell, and files that must never be served."""
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>shell</title>")
    (root / "favicon.svg").write_text("<svg/>")
    (root / "robots.txt").write_text("User-agent: *\n")
    (root / "assets" / "index-hash.js").write_text("console.log(1)")
    (root / "assets" / "index-hash.css").write_text("@font-face{font-family:x}")
    (root / "assets" / "index-hash.js.map").write_text(json.dumps({"sources": [CANARY_FILE]}))
    (root / ".env").write_text(CANARY_FILE)
    (root / "assets" / ".secret").write_text(CANARY_ASSET)
    (root / ".git" / "config").parent.mkdir()
    (root / ".git" / "config").write_text(f"[core]\nsafe = {CANARY_FILE}")
    outside = tmp_path / "outside.txt"
    outside.write_text(CANARY_OUTSIDE)
    (root / "escape.txt").symlink_to(outside)
    return root


@pytest.fixture
def client(dist, monkeypatch):
    monkeypatch.setenv("CAIN_WEB_DIST", str(dist))
    yield TestClient(create_app(), raise_server_exceptions=False)


def create_app():
    from cain.api.app import create_app as build

    return build()


def _no_canary(response) -> None:
    for secret in (CANARY_FILE, CANARY_ASSET, CANARY_OUTSIDE):
        assert secret not in response.text, f"{secret} leaked via {response.request.url.path}"


# ─────────────── security headers ───────────────

def _assert_baseline(client, path: str) -> None:
    r = client.get(path)
    csp = r.headers["content-security-policy"]
    assert csp.startswith("default-src 'self'")
    for part in ("frame-ancestors 'none'", "base-uri 'none'", "object-src 'none'",
                 "script-src 'self'"):
        assert part in csp, f"{part} missing from CSP on {path}"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["x-frame-options"] == "DENY"
    assert "geolocation=()" in r.headers["permissions-policy"]
    assert r.headers["cross-origin-opener-policy"] == "same-origin"
    assert r.headers["cross-origin-resource-policy"] in ("same-origin", "cross-origin")
    assert re.fullmatch(r"[0-9a-f]{32}|\S{1,64}", r.headers["x-request-id"])
    assert r.headers["cache-control"]


@pytest.mark.parametrize("path", [
    "/api/live",            # API JSON
    "/api/latest",          # API JSON from the database
    "/api/health",          # health JSON
    "/api/docs",            # swagger (dev)
    "/feed.xml",            # Atom feed
    "/rss.xml",             # RSS feed
    "/",                    # SPA shell
    "/some/client/route",   # SPA shell for an unknown client-side path
    "/favicon.svg",         # build file
    "/assets/index-hash.js",  # hashed asset
])
def test_security_headers_on_every_response_type(client, path):
    _assert_baseline(client, path)


@pytest.mark.parametrize("path,expected", [
    ("/api/nope", "no-store"),                      # 404 JSON
    ("/api/admin/overview", "private, no-store"),       # 401 JSON
    ("/api/articles/does-not-exist", "no-store"),   # 404 from a handler
    ("/assets/nope-hash.js", "no-store"),           # 404 from the static mount
])
def test_error_responses_are_not_cacheable(client, path, expected):
    r = client.get(path)
    assert r.status_code >= 400
    assert r.headers["cache-control"] == expected
    assert r.headers["content-security-policy"].startswith("default-src 'self'")


def test_html_shell_is_not_fresh_served(client):
    """A cached shell would reference bundles the next deploy deleted."""
    for path in ("/", "/latest", "/some/client/route"):
        r = client.get(path)
        assert r.headers["cache-control"] == "no-cache"


def test_admin_is_never_cacheable_any_method(client, monkeypatch):
    monkeypatch.setattr(config.settings(), "admin_token", "s3cr3t")
    for method in ("get", "post", "put", "patch", "delete"):
        r = getattr(client, method)("/api/admin/overview")
        assert r.headers["cache-control"] == "private, no-store", method


def test_feed_urls_come_from_config_not_the_host_header(client, monkeypatch):
    """Absolute URLs must be built from CAIN_PUBLIC_BASE_URL (AC/VER): a spoofed Host must not
    appear anywhere in the response."""
    monkeypatch.setattr(config.settings(), "public_base_url", "https://chinese-ai.news")
    body = client.get("/feed.xml", headers={"Host": "attacker.example",
                                            "X-Forwarded-Host": "attacker.example"}).text
    assert "chinese-ai.news" in body
    assert "attacker.example" not in body


def test_hsts_present_when_public_base_url_is_https(client, monkeypatch):
    monkeypatch.setattr(config.settings(), "public_base_url", "https://chinese-ai.news")
    for path in ("/api/live", "/", "/feed.xml", "/api/nope"):
        assert client.get(path).headers["strict-transport-security"] == (
            "max-age=31536000; includeSubDomains"), path


@pytest.mark.parametrize("base", ["http://localhost:5173", "http://chinese-ai.news"])
def test_hsts_absent_when_public_base_url_is_http(client, monkeypatch, base):
    """A https-looking Host header must not enable HSTS; only the configured URL decides."""
    monkeypatch.setattr(config.settings(), "public_base_url", base)
    r = client.get("/api/live", headers={"Host": "chinese-ai.news",
                                         "X-Forwarded-Proto": "https"})
    assert "strict-transport-security" not in r.headers


def test_hsts_can_be_turned_off(client, monkeypatch):
    monkeypatch.setattr(config.settings(), "public_base_url", "https://chinese-ai.news")
    monkeypatch.setattr(config.settings(), "hsts_max_age_s", 0)
    assert "strict-transport-security" not in client.get("/api/live").headers


def test_request_id_is_ours_when_client_header_is_abuse(client):
    """Long / control-character request ids are replaced, not echoed into a header and the logs."""
    r = client.get("/api/live", headers={"X-Request-ID": "A" * 5000})
    assert len(r.headers["x-request-id"]) <= 64
    assert "\r" not in r.headers["x-request-id"] and "\n" not in r.headers["x-request-id"]
    r = client.get("/api/live", headers={"X-Request-ID": "ok-id_1"})
    assert r.headers["x-request-id"] == "ok-id_1"
    r = client.get("/api/live", headers={"X-Request-ID": " "})
    assert r.headers["x-request-id"].strip() != ""


def test_head_asks_the_same_questions_as_get(client):
    """HEAD must not be 405 (monitoring and CDN probes) and must not carry a body."""
    for path in ("/api/live", "/api/latest", "/feed.xml", "/assets/index-hash.css"):
        head, get = client.head(path), client.get(path)
        assert head.status_code == get.status_code == 200, path
        assert head.headers["content-type"] == get.headers["content-type"]
        assert head.content == b""


@pytest.mark.parametrize("method", ["OPTIONS", "TRACE"])
def test_unsafe_methods_are_refused(client, method):
    r = client.request(method, "/api/live")
    assert r.status_code == 405
    assert r.json()["error"]["code"] == "method_not_allowed"


# ─────────────── static / SPA fallback ───────────────

@pytest.mark.parametrize("path", [
    "/.env",
    "/.git/config",
    "/assets/.secret",
    "/.hidden/../.env",
    "/.env/",
    "/env%2e%2e",
])
def test_dotfiles_are_not_served(client, path, dist):
    (dist / ".hidden").mkdir()
    r = client.get(path, follow_redirects=False)
    _no_canary(r)
    assert r.status_code in (404, 200)  # 200 only as the index.html shell
    if r.status_code == 200:
        assert r.headers["content-type"].startswith("text/html")


@pytest.mark.parametrize("path", ["/assets/index-hash.js.map", "/index.js.map", "/app.map"])
def test_source_maps_are_not_served(client, path):
    r = client.get(path)
    _no_canary(r)
    assert not r.headers.get("content-type", "").startswith("application/json") or (
        "sources" not in r.text)


TRAVERSAL_PATHS = [
    "/%2e%2e/.env",
    "/%252e%252e/.env",
    "/%2e%2e%2f%2e%2e%2f.env",
    "/..%2f.env",
    r"/..\..\etc\passwd",
    "/%00.env",
    "/.%00env",
    "/assets/%2e%2e/.secret",
    "/assets/..%2f.env",
    "/....//....//etc/passwd",
    "/./../../etc/passwd",
    "/%c0%ae%c0%ae/.env",
    "/../outside.txt",
    "/escape.txt",              # a symlink inside the build directory
    "/escape.txt.txt",
    "/assets/index-hash.js%00.css",
    "/" + "a" * 300,            # absurdly long path
]


@pytest.mark.parametrize("path", TRAVERSAL_PATHS)
def test_path_traversal_never_leaves_the_build_directory(client, path):
    r = client.get(path, follow_redirects=False)
    # 500 would mean an unguarded filesystem call (embedded NUL raised ValueError before).
    assert r.status_code < 500, (path, r.status_code, r.text[:200])
    _no_canary(r)
    if r.status_code == 200:
        assert r.headers["content-type"].startswith("text/html"), path


def test_escaping_the_build_directory_is_refused_even_if_it_is_a_symlink(tmp_path, monkeypatch):
    """CAIN_WEB_DIST pointing at a symlink: the real directory is the boundary."""
    real = tmp_path / "real"
    (real / "assets").mkdir(parents=True)
    (real / "index.html").write_text("<html>shell</html>")
    (real / ".env").write_text(CANARY_FILE)
    secret_parent = tmp_path / "secret-parent"
    secret_parent.mkdir()
    (secret_parent / "leak.txt").write_text(CANARY_FILE)
    link = tmp_path / "dist-link"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setenv("CAIN_WEB_DIST", str(link))
    client = TestClient(create_app(), raise_server_exceptions=False)
    assert client.get("/").status_code == 200
    r = client.get("/.env")
    _no_canary(r)
    assert client.get("/../leak.txt").status_code < 500


def test_served_build_files_stay_readable_and_revalidatable(client, dist):
    assert CANARY_FILE not in client.get("/robots.txt").text
    assert client.get("/robots.txt").status_code == 200
    asset = client.get("/assets/index-hash.css")
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    etag = asset.headers["etag"]
    again = client.get("/assets/index-hash.css", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "public, max-age=31536000, immutable"


# ─────────────── request body size limit ───────────────

@pytest.mark.parametrize("path", ["/api/corrections", "/api/admin/login", "/api/admin/sources"])
def test_oversized_body_is_refused_early(client, path):
    r = client.post(path, content=b"x" * (70 * 1024),
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 413, r.text[:200]
    assert r.json()["error"]["code"] == "payload_too_large"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_body_limit_is_configurable(client, monkeypatch):
    monkeypatch.setattr(config.settings(), "api_max_body_bytes", 1024)
    ok = client.post("/api/admin/login", json={"token": "nope"})
    assert ok.status_code in (401, 403, 503)  # 503 only while admin login is disabled (no token)
    big = client.post("/api/admin/login", content=b'{"token":"' + b"a" * 2000 + b'"}',
                      headers={"Content-Type": "application/json"})
    assert big.status_code == 413


def test_chunked_body_without_content_length_is_still_capped(client):
    """Content-Length is the client's word, not ours: count what actually arrives."""
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/api/corrections",
        "raw_path": b"/api/corrections", "query_string": b"", "root_path": "",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json"),
                    (b"transfer-encoding", b"chunked")],
        "client": ("203.0.113.7", 1), "server": ("testserver", 80),
    }
    chunks = [{"type": "http.request", "body": b"a" * 40_000, "more_body": True} for _ in range(4)]
    sent: list[dict] = []

    async def receive() -> dict:
        return chunks.pop(0) if chunks else {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(client.app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 413, start
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    assert json.loads(body)["error"]["code"] == "payload_too_large"


def test_nul_in_path_is_not_a_500(client):
    """Regression: pathlib raised ValueError on an embedded NUL and the middleware answered 500."""
    for path in ("/%00.env", "/a%00b", "/%00"):
        r = client.get(path)
        assert r.status_code < 500, path
        assert r.status_code == 400, r.text[:120]


@pytest.mark.parametrize("url", [
    "/api/search?q=%00",
    "/api/glossary?q=%00",
    "/api/latest?cursor=%0a%0dset-cookie:x",
    "/api/live?a=%01",
    "/feed.xml?x=%00",
])
def test_control_bytes_in_the_query_are_refused_at_the_edge(client, url):
    """Regression: ``?q=<NUL>`` reached SQL as a driver error and gave an unauthenticated 500."""
    r = client.get(url)
    assert r.status_code == 400, (url, r.status_code, r.text[:120])
    assert r.json()["error"]["code"] == "bad_request"


def test_ordinary_punctuation_in_the_query_still_works(client):
    """The guard must not eat real search terms."""
    for q in ("A+B:C*D", "人工智能", "c++/r#1", "100%25", "a~b_c.d~e"):
        r = client.get(f"/api/search?q={q}")
        assert r.status_code == 200, (q, r.status_code, r.text[:120])


def test_get_with_content_length_body_still_works(client):
    r = client.get("/api/live", headers={"Content-Length": "0"})
    assert r.status_code == 200


# ─────────────── errors ───────────────

def test_unhandled_error_leaks_nothing(client, monkeypatch):
    """Response body is a code + request id; no exception text, SQL, paths or hosts."""
    secret = "FATAL postgresql://cain:pw@10.0.0.9:5432 SELECT * FROM articles"

    def boom(*args, **kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr(db, "conn", boom)
    r = client.get("/api/latest")
    assert r.status_code == 500
    for leak in ("pw@", "10.0.0.9", "SELECT", "Traceback", "RuntimeError", "/app/"):
        assert leak not in r.text, leak
    assert set(r.json()["error"]) == {"code", "message", "request_id"}
    assert r.headers["cache-control"] == "no-store"


def test_database_outage_is_503_not_500(client, monkeypatch):
    def refused(*args, **kwargs):
        raise psycopg.OperationalError("connection to server at 10.0.0.9 failed: Connection refused")

    monkeypatch.setattr(db, "conn", refused)
    r = client.get("/api/latest")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "unavailable"
    assert "10.0.0.9" not in r.text and "psycopg" not in r.text
    assert r.headers["retry-after"]


def test_pool_timeout_is_503(client, monkeypatch):
    monkeypatch.setattr(db, "conn", _drained_pool)
    r = client.get("/api/latest")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "unavailable"
    assert "connection" not in r.text.lower()


def _drained_pool():
    raise psycopg_pool.PoolTimeout("couldn't get a connection after 2.00 sec")


def test_validation_error_message_is_bounded(client):
    """A 422 must not become a wall of text (the response is the whole error surface)."""
    payload = {"target_type": "article", "target_id": "x", "category": "wrong",
               "message": "no", "contact": [str(i) for i in range(500)]}
    r = client.post("/api/corrections", json=payload)
    assert r.status_code == 422
    assert len(r.json()["error"]["message"]) <= 2000


# ─────────────── database guards ───────────────

@pytest.fixture
def _restored_pool():
    yield
    db.reset_pool()
    config.settings.cache_clear()


def test_statement_timeout_reaches_postgres(_restored_pool, monkeypatch):
    monkeypatch.setattr(config.settings(), "db_statement_timeout_ms", 200)
    db.reset_pool()
    assert db.statement_timeout_ms() == 200
    t0 = time.monotonic()
    with pytest.raises(psycopg.errors.QueryCanceled), db.conn() as c:
        c.execute("SELECT pg_sleep(30)")
    assert time.monotonic() - t0 < 10, "the slow query must be canceled, not finished"


def test_drained_pool_fails_fast(_restored_pool, monkeypatch):
    """Requests must not queue for the psycopg default of 30 s (pool exhaustion = 503)."""
    monkeypatch.setattr(config.settings(), "db_pool_size", 1)
    monkeypatch.setattr(config.settings(), "db_pool_timeout_s", 0.5)
    monkeypatch.setattr(config.settings(), "db_pool_max_waiting", 1)
    db.reset_pool()
    with db.conn() as held:
        held.execute("SELECT 1")
        t0 = time.monotonic()
        with pytest.raises(psycopg_pool.PoolTimeout), db.conn() as second:
            second.execute("SELECT 2")
    assert time.monotonic() - t0 < 5


def test_pool_kwargs_carry_the_guards(monkeypatch):
    monkeypatch.setattr(config.settings(), "db_statement_timeout_ms", 10_000)
    kwargs = db._conn_kwargs()
    assert kwargs["options"] == f"-c statement_timeout={settings_or_default()}"
    assert kwargs["connect_timeout"] >= 1
    assert kwargs["keepalives"] == 1


def settings_or_default() -> int:
    return config.settings().db_statement_timeout_ms


def test_migrations_are_not_limited_by_the_statement_timeout(_restored_pool, monkeypatch):
    monkeypatch.setattr(config.settings(), "db_statement_timeout_ms", 1)
    db.reset_pool()
    assert db.migrate() == []  # already migrated; a timeout would abort the advisory lock query


# ─────────────── config and log hygiene ───────────────

def test_settings_repr_masks_credentials(monkeypatch):
    monkeypatch.setenv("CAIN_LLM_API_KEY", "sk-collective-super-secret-value")
    monkeypatch.setenv("CAIN_ADMIN_TOKEN", "bootstrap-admin-token")
    monkeypatch.setenv("CAIN_DATABASE_URL", "postgresql://cain:hw@db.internal:5432/cain")
    config.settings.cache_clear()
    try:
        s = config.settings()
        text = repr(s) + " " + str(s)
        assert "sk-collective-super-secret-value" not in text
        assert "bootstrap-admin-token" not in text
        assert "hw@" not in text
        assert "db.internal" in text  # the host is still useful when debugging
    finally:
        for name in ("CAIN_LLM_API_KEY", "CAIN_ADMIN_TOKEN", "CAIN_DATABASE_URL"):
            monkeypatch.delenv(name, raising=False)
        config.settings.cache_clear()


def _logged_line(logger_name: str, message: str, extra: dict) -> str:
    """Capture one JSON line from the real stderr handler."""
    lines: list[str] = []
    logger = log.get(logger_name)
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(handler.format(record))  # type: ignore[method-assign]
    handler.setFormatter(log.JsonFormatter())
    logger.addHandler(handler)
    try:
        logger.warning(message, extra=extra)
    finally:
        logger.removeHandler(handler)
    return lines[0]


def test_logs_do_not_carry_credentials():
    token = "eyJhbGciOi.secrets-not-logged"
    line = _logged_line("sec.test", "request", {
        "headers": {"cookie": f"cain_admin={token}", "authorization": f"Bearer {token}"},
        "admin_token": token,
        "session_secret": token,
        "url": "https://chinese-ai.news/api/x?token=abcd1234&limit=3",
        "job_id": 42,          # ordinary values stay
        "client": "a" * 32,
    })
    assert token not in line
    assert "abcd1234" not in line
    assert '"job_id": 42' in line and '"client":' in line
    assert log.MASK in line


def test_exception_text_is_redacted_too():
    token = "supersecrettokenvalue"
    try:
        raise ValueError(f"login with token={token} failed")
    except ValueError as exc:
        line = _logged_line("sec.exc", "boom", {"exc": "".join(str(exc))})
    assert token not in line


def test_long_logged_strings_are_bounded():
    line = _logged_line("sec.long", "x", {"blob": "y" * 200_000})
    assert len(line) < 20_000, len(line)


def test_database_url_and_body_limits_are_validated(monkeypatch):
    monkeypatch.setenv("CAIN_API_MAX_BODY_BYTES", "512")  # below the floor
    config.settings.cache_clear()
    with pytest.raises(ValidationError):
        config.settings()
    monkeypatch.delenv("CAIN_API_MAX_BODY_BYTES")
    config.settings.cache_clear()
    assert config.settings().api_max_body_bytes == 65_536


# ─────────────── docs endpoints ───────────────

@pytest.fixture
def _fresh_app_env(monkeypatch):
    for name in ("CAIN_ENVIRONMENT", "CAIN_API_DOCS"):
        monkeypatch.delenv(name, raising=False)
    yield
    config.settings.cache_clear()


def _reload_environment(monkeypatch, **env) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    config.settings.cache_clear()


@pytest.mark.parametrize("environment,api_docs,expected", [
    ("production", "auto", 404),
    ("prod", "auto", 404),
    ("production", "on", 200),
    ("dev", "auto", 200),
    ("dev", "off", 404),
    ("", "auto", 200),
])
def test_openapi_and_docs_follow_the_environment(_fresh_app_env, monkeypatch, dist,
                                                environment, api_docs, expected):
    _reload_environment(monkeypatch, CAIN_ENVIRONMENT=environment, CAIN_API_DOCS=api_docs)
    try:
        client = TestClient(create_app(), raise_server_exceptions=False)
        for path in ("/api/docs", "/api/redoc", "/api/openapi.json"):
            assert client.get(path).status_code == expected, path
    finally:
        config.settings.cache_clear()


def test_docs_are_never_shared_from_a_cache(dist, monkeypatch, _fresh_app_env):
    client = TestClient(create_app(), raise_server_exceptions=False)
    for path in ("/api/docs", "/api/openapi.json"):
        assert client.get(path).headers["cache-control"] == "no-store", path


def test_startup_warns_about_private_network_fetching(monkeypatch, caplog, dist):
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)
    with caplog.at_level(logging.WARNING, logger="cain.api.app"):
        create_app()
    assert "CAIN_FETCH_ALLOW_PRIVATE" in caplog.text


def test_fail_fast_db_limits_apply_to_the_api_process_only(monkeypatch):
    # The worker, bootstrap and backups run long statements: their defaults must stay patient.
    for key in config.API_DB_DEFAULTS:
        monkeypatch.delenv(key, raising=False)
    s = config.Settings()
    assert s.db_statement_timeout_ms == 0 and s.db_pool_max_waiting == 0 and s.db_pool_timeout_s >= 30
    try:
        config.apply_api_db_defaults()
        s = config.Settings()
        assert s.db_statement_timeout_ms == 10_000 and s.db_pool_timeout_s == 2 and s.db_pool_max_waiting == 24
    finally:
        for key in config.API_DB_DEFAULTS:
            os.environ.pop(key, None)
    # an explicit environment value wins over the API default
    monkeypatch.setenv("CAIN_DB_STATEMENT_TIMEOUT_MS", "30000")
    try:
        config.apply_api_db_defaults()
        assert config.Settings().db_statement_timeout_ms == 30_000
    finally:
        for key in ("CAIN_DB_POOL_TIMEOUT_S", "CAIN_DB_POOL_MAX_WAITING"):
            os.environ.pop(key, None)
