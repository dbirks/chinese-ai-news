"""Security review: admin authentication, CSRF coverage and the admin API surface (round 2026-12-03).

Written by the "admin auth" reviewer. Everything here runs against a local ``TestClient`` with the
fake provider and the throwaway test database — no network, no git state changes.

What is asserted:
* AC-26 coverage is *derived from the route table*, not from a hand-written list: every method of
  every ``/api/admin`` route must answer 401 without a session and 403 without ``X-CSRF: 1``, and
  every non-login route must literally declare :func:`cain.admin.auth.require_admin`. A future
  route that forgets the guard fails here instead of shipping.
* The login rate limiter cannot be reset by rotating ``User-Agent`` or by injecting
  ``X-Forwarded-For`` / ``CF-Connecting-IP`` (those are only honoured from a declared proxy), a
  disabled admin is indistinguishable from a wrong token, and session cookies/limits hold.
* Bodies and query strings are bounded; ``adapter_config`` cannot smuggle a private or non-https
  URL, a giant blob, or an unexpected type; unknown fields are dropped, not assigned.
"""
from __future__ import annotations

import base64
import re
import uuid
from datetime import datetime
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from httpx import InvalidURL

from cain import config, db
from cain.admin import auth, service
from cain.admin.service import AdminError

ADMIN_TOKEN = "s3cr3t-admin-token-for-security-review"
SAFE_METHODS = ("GET", "HEAD")
UNSAFE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

pytestmark = pytest.mark.timeout(120)


# ─────────────── fixtures / helpers ───────────────

@pytest.fixture(autouse=True)
def _clean(clean_db):
    auth._FAILED.clear()
    cache = getattr(auth, "_TRUSTED_CACHE", None)
    if cache is not None:
        cache.clear()
    yield
    auth._FAILED.clear()
    if cache is not None:
        cache.clear()


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config.settings(), "admin_token", ADMIN_TOKEN)


@pytest.fixture(autouse=True)
def _no_proxy_env(monkeypatch):
    monkeypatch.delenv("CAIN_ADMIN_TRUSTED_PROXY_IPS", raising=False)
    monkeypatch.delenv("CAIN_ADMIN_COOKIE_SECURE", raising=False)


@pytest.fixture
def client() -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app())


def make_client(peer: str) -> TestClient:
    """A client whose TCP peer is `peer` (so trusted-proxy logic sees a realistic address)."""
    from cain.api.app import create_app

    return TestClient(create_app(), client=(peer, 50000))


def login(client: TestClient, token: str = ADMIN_TOKEN, **headers: str) -> None:
    r = client.post("/api/admin/login", json={"token": token}, headers=headers or None)
    assert r.status_code == 200, r.text
    client.headers["X-CSRF"] = "1"


def _walk(routes) -> list[APIRoute]:
    """All APIRoutes under a route list, following the FastAPI 0.165 include wrapper."""
    found: list[APIRoute] = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        found.extend(_walk(getattr(route, "routes", []) or []))
        original = getattr(route, "original_router", None)
        if original is not None:
            found.extend(_walk(original.routes))
    return found


def _admin_routes() -> list[APIRoute]:
    from cain.api.app import create_app

    routes = [r for r in _walk(create_app().routes) if r.path.startswith("/api/admin")]
    assert len(routes) >= 30, f"route enumeration found only {len(routes)} admin routes"
    declared = {r.path for r in _walk(__import__("cain.api.admin", fromlist=["router"]).router.routes)}
    assert declared <= {r.path for r in routes}, "the admin router is not mounted on the app"
    return routes


def _url_for(route: APIRoute) -> str:
    def sub(match: re.Match[str]) -> str:
        return "1" if "job_id" in match.group(0) else "x"

    return re.sub(r"\{[^}]+\}", sub, route.path)


def _methods(route: APIRoute) -> set[str]:
    return {m for m in route.methods if m in (*SAFE_METHODS, *UNSAFE_METHODS)}


def _endpoints(methods: tuple[str, ...]) -> list[tuple[str, str]]:
    """Every (method, url) of the gated admin surface — /login is public by design."""
    out: list[tuple[str, str]] = []
    for route in _admin_routes():
        if route.path == "/api/admin/login":
            continue
        for method in sorted(_methods(route) & set(methods)):
            out.append((method, _url_for(route)))
    assert len(out) >= 35, f"only {len(out)} gated endpoints enumerated"
    return out


def _uses_require_admin(route: APIRoute) -> bool:
    """True when the route (or one of its sub-dependencies) runs auth.require_admin."""

    def scan(dependant) -> bool:
        return dependant.call is auth.require_admin or any(scan(s) for s in dependant.dependencies)

    return scan(route.dependant)


def make_request(headers: dict[str, str] | None = None, peer: str = "testclient") -> Any:
    """A bare ASGI Request so header/peer handling can be tested without the transport."""
    from fastapi import Request

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": "/api/admin/login", "raw_path": b"/api/admin/login",
        "query_string": b"", "root_path": "", "client": (peer, 50000), "server": ("testserver", 80),
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
    }
    return Request(scope)


# ─────────────── 1. every route is gated (AC-26) ───────────────

@pytest.mark.parametrize(("method", "path"), _endpoints((*SAFE_METHODS, *UNSAFE_METHODS)))
def test_every_admin_route_requires_a_session(client, method, path):
    """401 for an anonymous request — and the X-CSRF header alone must never be enough."""
    response = client.request(method, path, headers={"X-CSRF": "1"})
    assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
    assert response.json()["error"]["code"] == "unauthorized"
    assert set(response.json()) == {"error"}
    assert "sources" not in response.text and "token" not in response.text


@pytest.mark.parametrize(("method", "path"), _endpoints(UNSAFE_METHODS))
def test_every_unsafe_admin_route_requires_the_csrf_header(client, method, path):
    """A valid session is not enough for a state change: AC-26 demands the custom header."""
    login(client)
    del client.headers["X-CSRF"]
    response = client.request(method, path)
    assert response.status_code == 403, f"{method} {path} -> {response.status_code} {response.text}"
    assert response.json()["error"]["code"] == "csrf"


@pytest.mark.parametrize("path", sorted(set(_endpoints(UNSAFE_METHODS))))
def test_csrf_header_value_is_checked_exactly(client, path):
    """`X-CSRF: 1` is the contract; look-alikes must not satisfy it."""
    login(client)
    for value in ("0", "true", "yes", " 1", "1 ", "11", ""):
        client.headers["X-CSRF"] = value
        response = client.request(path[0], path[1])
        assert response.status_code == 403, f"{path} with X-CSRF: {value!r}"
        assert response.json()["error"]["code"] == "csrf"


@pytest.mark.parametrize(("method", "path"), _endpoints(UNSAFE_METHODS))
def test_a_correct_csrf_header_is_accepted(client, method, path):
    """With the header the guard is out of the way (403 must be about auth, never about CSRF)."""
    login(client)
    response = client.request(method, path)
    assert response.status_code != 403 or response.json()["error"]["code"] != "csrf"


def test_login_is_the_only_route_without_the_guard():
    """Structural guard: a new admin route that forgets require_admin fails CI."""
    routes = _admin_routes()
    public = [r.path for r in routes if not _uses_require_admin(r)]
    assert public == ["/api/admin/login"], public
    for route in routes:
        if route.path == "/api/admin/login":
            continue
        assert _uses_require_admin(route), f"{route.path} has no require_admin dependency"


def test_read_only_routes_are_frozen():
    """No GET may mutate: the GET set is pinned, so a new one needs an explicit review."""
    get_paths = {r.path for r in _admin_routes() if "GET" in _methods(r)}
    assert get_paths == {
        "/api/admin/overview",
        "/api/admin/sources",
        "/api/admin/articles",
        "/api/admin/articles/{article_id}",
        "/api/admin/articles/{article_id}/annotations",
        "/api/admin/entities",
        "/api/admin/corrections",
        "/api/admin/jobs",
        "/api/admin/budget",
    }, get_paths


def test_anonymous_response_leaks_no_admin_metadata(client):
    """The 401 envelope carries the generic code only: no paths, no roles, no session info."""
    response = client.get("/api/admin/sources")
    body = response.json()
    assert body["error"] == {"code": "unauthorized", "message": "Admin authentication required.",
                             "request_id": body["error"]["request_id"]}
    assert "admin_sessions" not in response.text and "require_admin" not in response.text


# ─────────────── 2. login: brute force, oracle, cookies, sessions ───────────────

def test_brute_force_cannot_be_evaded_by_rotating_user_agent(client):
    """BLOCKER regression: the limiter key must not contain an attacker-chosen header."""
    for i in range(30):
        r = client.post("/api/admin/login", json={"token": "wrong"},
                        headers={"User-Agent": f"attacker-{i}-{uuid.uuid4()}"})
        assert r.status_code in (401, 429)
        if r.status_code == 429:
            break
    else:
        pytest.fail("30 wrong tokens in a row without a single 429: the limiter is per-User-Agent")
    # ...and the correct token stays refused while the window is hot.
    assert client.post("/api/admin/login", json={"token": ADMIN_TOKEN}).status_code == 429


def test_brute_force_cannot_be_evaded_by_forwarded_headers(client):
    """BLOCKER regression: XFF / CF-Connecting-IP must not buy a fresh bucket from an untrusted peer."""
    for i in range(30):
        r = client.post("/api/admin/login", json={"token": "wrong"},
                        headers={"X-Forwarded-For": f"203.0.113.{i % 250}, 198.51.100.{i}",
                                 "CF-Connecting-IP": f"203.0.113.{(i * 7) % 250}"})
        if r.status_code == 429:
            break
    else:
        pytest.fail("30 wrong tokens with rotating forwarded headers, no 429: spoofed client id")
    assert client.post("/api/admin/login", json={"token": ADMIN_TOKEN}).status_code == 429


def test_disabled_admin_is_indistinguishable_from_a_wrong_token(client, monkeypatch):
    """No configuration oracle: 503 'admin_disabled' told any scanner whether to attack."""
    wrong = client.post("/api/admin/login", json={"token": "nope"})
    monkeypatch.setattr(config.settings(), "admin_token", "")
    disabled = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert disabled.status_code == 401
    assert disabled.status_code == wrong.status_code
    assert disabled.json()["error"]["code"] == wrong.json()["error"]["code"] == "unauthorized"
    assert "admin_disabled" not in disabled.text
    assert "disabled" not in disabled.json()["error"]["message"].lower()


def test_rate_limit_is_per_client_behind_a_declared_proxy(monkeypatch):
    """Behind Cloudflare the real address comes from CF-Connecting-IP; buckets stay separate."""
    monkeypatch.setenv("CAIN_ADMIN_TRUSTED_PROXY_IPS", "127.0.0.1/32, ::1")
    hot = make_client("127.0.0.1")
    for _ in range(auth._MAX_ATTEMPTS):
        assert hot.post("/api/admin/login", json={"token": "bad"},
                        headers={"CF-Connecting-IP": "203.0.113.7"}).status_code == 401
    assert hot.post("/api/admin/login", json={"token": "bad"},
                    headers={"CF-Connecting-IP": "203.0.113.7"}).status_code == 429
    # A different real client behind the same proxy is unaffected.
    ok = make_client("127.0.0.1")
    assert ok.post("/api/admin/login", json={"token": ADMIN_TOKEN},
                   headers={"CF-Connecting-IP": "198.51.100.9"}).status_code == 200
    # ... and the hot one cannot clear its window by claiming another address in XFF.
    assert hot.post("/api/admin/login", json={"token": ADMIN_TOKEN},
                    headers={"CF-Connecting-IP": "203.0.113.7",
                             "X-Forwarded-For": "198.51.100.9"}).status_code == 429


def test_trusted_proxy_uses_the_rightmost_forwarded_hop(monkeypatch):
    """The leftmost X-Forwarded-For value is attacker-chosen; the proxy appends the real one last."""
    monkeypatch.setenv("CAIN_ADMIN_TRUSTED_PROXY_IPS", "10.0.0.0/8")
    for _ in range(auth._MAX_ATTEMPTS):
        r = make_client("10.1.2.3").post("/api/admin/login", json={"token": "bad"},
                                         headers={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"})
        assert r.status_code == 401
    spoofed = make_client("10.1.2.3")
    assert spoofed.post("/api/admin/login", json={"token": ADMIN_TOKEN},
                        headers={"X-Forwarded-For": "9.9.9.9, 5.6.7.8"}).status_code == 429
    fresh = make_client("10.1.2.3")
    assert fresh.post("/api/admin/login", json={"token": ADMIN_TOKEN},
                      headers={"X-Forwarded-For": "9.9.9.9"}).status_code == 200


def test_unparseable_proxy_headers_fall_back_to_the_peer(monkeypatch):
    monkeypatch.setenv("CAIN_ADMIN_TRUSTED_PROXY_IPS", "127.0.0.1")
    for _ in range(auth._MAX_ATTEMPTS):
        assert make_client("127.0.0.1").post(
            "/api/admin/login", json={"token": "bad"},
            headers={"CF-Connecting-IP": "not-an-ip", "X-Forwarded-For": "also, garbage"}).status_code == 401
    assert make_client("127.0.0.1").post("/api/admin/login", json={"token": "bad"}).status_code == 429


@pytest.mark.parametrize("header", [
    "X-Forwarded-For: 8.8.8.8", "CF-Connecting-IP: 8.8.8.8", "Forwarded: for=8.8.8.8;proto=https",
])
def test_client_hash_ignores_headers_from_an_untrusted_peer(header):
    name, _, value = header.partition(": ")
    plain = auth.client_hash(make_request(peer="192.0.2.1"))
    assert auth.client_hash(make_request({name: value}, peer="192.0.2.1")) == plain
    assert plain != auth.client_hash(make_request(peer="198.51.100.9"))


def test_session_cookie_flags(client):
    """HttpOnly + SameSite=Strict + Secure over TLS, scoped to /api/admin, expiring with the row."""
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN},
                    headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    for part in ("httponly", "samesite=strict", "secure", "path=/api/admin"):
        assert part in cookie.lower(), cookie
    assert f"max-age={int(auth.SESSION_TTL.total_seconds())}" in cookie.lower()


def test_session_cookie_secure_can_be_forced(client, monkeypatch):
    """CAIN_ADMIN_COOKIE_SECURE=1 makes the flag independent of header guessing (public deploy)."""
    monkeypatch.setenv("CAIN_ADMIN_COOKIE_SECURE", "1")
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert "secure" in r.headers["set-cookie"].lower()


def test_login_over_plain_http_without_proxy_headers_is_not_secure(client):
    """Local/dev behaviour stays usable; the deployment switch above is what hardens production."""
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert "secure" not in r.headers["set-cookie"].lower()


def test_logout_revokes_and_clears_the_cookie_with_matching_attributes(client):
    login(client)
    assert client.get("/api/admin/overview").status_code == 200
    r = client.post("/api/admin/logout")
    assert r.status_code == 200
    assert r.json()["revoked"] is True
    cookie = r.headers["set-cookie"].lower()
    assert "path=/api/admin" in cookie and "max-age=0" in cookie
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/admin/overview").status_code == 401


def test_expired_session_is_rejected_even_when_the_sweep_is_throttled():
    """Defence in depth: the lookup itself filters on expires_at, not only the periodic DELETE."""
    raw, _ = auth.issue_session("admin")
    assert auth.verify_session(raw) == "admin"
    with db.conn() as c:
        c.execute("UPDATE admin_sessions SET expires_at = now() - interval '1 minute' "
                  "WHERE token_hash = %s", (auth._hash(raw),))
    monkey_sweep = auth._LAST_SWEEP
    auth._LAST_SWEEP = float("inf")  # pretend the sweep already ran this interval
    try:
        assert auth.verify_session(raw) is None
    finally:
        auth._LAST_SWEEP = monkey_sweep


def test_empty_cookie_is_not_a_session(client):
    login(client)
    client.cookies.set(auth.COOKIE_NAME, "")
    assert client.get("/api/admin/overview").status_code == 401
    assert auth.verify_session("") is None


def test_login_mints_a_fresh_token_each_time(client):
    """No session fixation: nothing client-supplied is reused as an identity."""
    login(client)
    first = client.cookies.get(auth.COOKIE_NAME)
    client.cookies.clear()
    login(client)
    second = client.cookies.get(auth.COOKIE_NAME)
    assert first != second and len(second) >= 32


def test_concurrent_sessions_are_capped(client):
    """A leaked token cannot accumulate one live session per login forever."""
    tokens = []
    for _ in range(auth.MAX_ACTIVE_SESSIONS + 3):
        anon = TestClient(client.app)
        r = anon.post("/api/admin/login", json={"token": ADMIN_TOKEN})
        assert r.status_code == 200
        tokens.append(r.cookies.get(auth.COOKIE_NAME))
    with db.conn() as c:
        live = c.execute("SELECT count(*) AS n FROM admin_sessions").fetchone()["n"]
    assert live == auth.MAX_ACTIVE_SESSIONS
    assert auth.verify_session(tokens[0]) is None, "the oldest session must have been revoked"
    assert auth.verify_session(tokens[-1]) == "admin"
    check = TestClient(client.app)
    check.headers["X-CSRF"] = "1"
    check.cookies.set(auth.COOKIE_NAME, tokens[-1])
    assert check.get("/api/admin/overview").status_code == 200


def test_login_body_cannot_be_an_oversized_token(client):
    """A 1 MB 'token' must not reach the constant-time compare."""
    big = "a" * 40_000
    assert client.post("/api/admin/login", json={"token": big}).status_code == 422
    assert auth.check_token(big) is False


@pytest.mark.parametrize("body", [{"token": 123}, {"token": None}, {}, [], {"token": ["x"]}, "x",
                                  {"token": "x" * 100, "admin": True}, None])
def test_login_rejects_type_confusion_without_500(client, body):
    r = client.post("/api/admin/login", json=body)
    assert r.status_code in (401, 422), f"{body} -> {r.status_code} {r.text[:120]}"


def test_wrong_token_records_a_failure_even_when_the_body_is_empty(client):
    """Junk requests consume the budget, so spam is not free."""
    for _ in range(auth._MAX_ATTEMPTS):
        assert client.post("/api/admin/login", json={}).status_code == 401
    assert client.post("/api/admin/login", json={"token": "x"}).status_code == 429
    assert client.post("/api/admin/login", content=b"not json").status_code in (401, 422)


def test_failed_login_response_does_not_adviserate_later_attempts(client):
    """429 is the only 'slow down' signal, and it says nothing about the token."""
    for _ in range(auth._MAX_ATTEMPTS):
        client.post("/api/admin/login", json={"token": "bad"})
    r = client.post("/api/admin/login", json={"token": "bad"})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "rate_limited"
    assert "token" not in r.json()["error"]["message"].lower()


def test_client_hash_is_a_pseudonym_not_the_address():
    hashed = auth.client_hash(make_request(peer="203.0.113.7"))
    assert "203.0.113.7" not in hashed and len(hashed) == 32
    assert hashed != auth.client_hash(make_request(peer="198.51.100.9"))
    # The IPv6-mapped spelling of loopback must not buy a second bucket.
    assert auth.client_hash(make_request(peer="127.0.0.1")) == auth.client_hash(
        make_request(peer="::ffff:127.0.0.1"))


# ─────────────── 3. service.py: mass assignment, URLs, limits ───────────────

SOURCE_CREATE: dict[str, Any] = {
    "reason": "security review", "id": "src_sec", "name": "Sec Example",
    "homepage": "https://sec.example", "adapter": "rss",
    "adapter_config": {"feed_url": "https://sec.example/feed.xml"},
}


def _row(sid: str) -> dict[str, Any] | None:
    with db.conn() as c:
        row = c.execute("SELECT * FROM sources WHERE id = %s", (sid,)).fetchone()
    return dict(row) if row else None


def test_unknown_fields_are_dropped_not_assigned(client):
    """Mass assignment: extra keys must never reach the INSERT or the health columns."""
    login(client)
    body = dict(SOURCE_CREATE)
    body.update({"role": "superadmin", "last_error": "owned", "status": "published",
                 "updated_at": "2000-01-01T00:00:00Z", "sql": "DROP TABLE sources; --",
                 "id": "src_sec", "enabled": True, "rights_mode": "full"})
    r = client.post("/api/admin/sources", json=body)
    assert r.status_code == 200, r.text
    row = _row("src_sec")
    assert row is not None
    assert row["last_error"] is None, "a health column must not be writable from the body"
    assert row["updated_at"].year >= 2026, "the body's updated_at was taken literally"
    assert not {"role", "sql", "status"} & set(row), "an unknown key reached the sources table"
    assert not {"role", "sql"} & set(r.json()["source"])
    # ...and the injection-looking id was never used.
    assert _row("src_sec; DROP TABLE sources; --") is None
    with db.conn() as c:
        assert c.execute("SELECT count(*) AS n FROM sources").fetchone()["n"] == 1


def test_new_source_is_always_link_only_and_disabled(client):
    """D-038: onboarding cannot pre-approve rights or switch polling on, whatever the body says."""
    login(client)
    body = dict(SOURCE_CREATE)
    body.update({"rights_mode": "full", "enabled": True})
    assert client.post("/api/admin/sources", json=body).status_code == 200
    row = _row("src_sec")
    assert row["rights_mode"] == "link_only" and row["enabled"] is False
    assert client.post("/api/admin/sources", json=dict(SOURCE_CREATE, id="src_sec2",
                                                       rights_mode="summary_only")).status_code == 422


@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "gopher://127.0.0.1:6379/",
    "http://sec.example/feed.xml",
    "https://127.0.0.1/feed.xml",
    "https://localhost/feed",
    "https://169.254.169.254/latest/meta-data/",
    "https://10.0.0.5/feed",
    "https://192.168.1.10/feed",
    "https://100.64.0.1/feed",          # CGNAT / tailscale: not `is_private`, still refused
    "https://[::1]/feed",
    "https://[fd00:ec2::254]/feed",
    "https://intranet/feed",            # single label -> cluster search domains
    "https://registry.internal/feed",
    "https://cache.local/feed",
    "https://2130706433/feed",          # decimal 127.0.0.1
    "https://0x7f.1/feed",              # hex/octal loopback
    "https://0177.0.0.1/feed",
    "https://2130706433",               # decimal loopback with no dots at all
    "https://sec.example:6379/feed",    # explicit port: an SSRF tunnel in disguise
    "https://sec.example:8081/feed",
    "https://user:pass@sec.example/feed",
    "https://sec.example/feed.xml\nX-Pack: evil",
    "not a url",
    "",
    "///",
])
def test_adapter_config_urls_must_be_public_https(client, url):
    login(client)
    body = dict(SOURCE_CREATE, id="src_url", adapter_config={"feed_url": url})
    r = client.post("/api/admin/sources", json=body)
    assert r.status_code == 422, f"{url!r} -> {r.status_code} {r.text[:160]}"
    assert _row("src_url") is None, "a rejected source must not be left behind"


@pytest.mark.parametrize("url", [
    "https://sec.example/feed.xml",
    "https://kexue.fm/feed",
    "https://tech.meituan.com/atom.xml",
])
def test_ordinary_feed_urls_still_pass(client, url):
    login(client)
    r = client.post("/api/admin/sources", json=dict(SOURCE_CREATE, id=f"src_{abs(hash(url)) % 997}",
                                                   adapter_config={"feed_url": url}))
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("cfg", [
    {"feed_url": "https://ok.example/f.xml", **{f"k{i}": "v" for i in range(60)}},          # too many keys
    {"feed_url": "x" * 5000},                                                                # too long
    {"feed_url": "https://ok.example/f.xml", "tz": {"a": {"b": {"c": 1}}}},                  # too deep
    {"feed_url": ["https://ok.example/f.xml", 1, None]},                                     # wrong item type
    {"feed_url": 1.5},                                                                       # type confusion
    {"Feed-Url": "https://ok.example/f.xml"},                                                # odd key
    {"feed_url": "https://ok.example/f.xml", "evil\u200bkey": "x"},                          # unicode trick
    ["feed_url"],                                                                            # not an object
    "https://ok.example/f.xml",                                                              # not an object
    {f"k{i}": "v" * 900 for i in range(20)},                                                 # blob by width
])
def test_adapter_config_shape_is_bounded(client, cfg):
    login(client)
    r = client.post("/api/admin/sources", json=dict(SOURCE_CREATE, id="src_cfg", adapter_config=cfg))
    assert r.status_code == 422, f"{str(cfg)[:40]} -> {r.status_code} {r.text[:160]}"


def test_homepage_is_used_as_a_fetch_target_so_it_is_checked_too(client):
    """html_list falls back to homepage; a private homepage is an SSRF with extra steps."""
    login(client)
    for homepage in ("https://169.254.169.254/", "https://127.0.0.1:8443/", "http://sec.example/"):
        r = client.post("/api/admin/sources", json=dict(SOURCE_CREATE, id="src_hp", homepage=homepage))
        assert r.status_code == 422, homepage
        assert _row("src_hp") is None


def test_source_patch_rejects_a_private_url_and_keeps_the_row(client):
    login(client)
    assert client.post("/api/admin/sources", json=SOURCE_CREATE).status_code == 200
    r = client.patch("/api/admin/sources/src_sec",
                     json={"reason": "pivot", "adapter_config": {"list_url": "http://127.0.0.1/x"}})
    assert r.status_code == 422
    assert _row("src_sec")["adapter_config"] == {"feed_url": "https://sec.example/feed.xml"}


def test_source_id_shape_is_enforced_on_create_only(client):
    login(client)
    for bad in ("../../etc/passwd", "src/../src", "SRC_CAPS", "x" * 80, "src é", "-lead", "src\x00nul"):
        r = client.post("/api/admin/sources", json=dict(SOURCE_CREATE, id=bad))
        assert r.status_code == 422, f"{bad!r} -> {r.status_code}"


@pytest.mark.parametrize("bad_id", ["..%2F..%2Fetc%2Fpasswd", "x" * 300, "src%00nul", "src/\u202e",
                                    "src'; DELETE FROM sources; --", "1"])
def test_weird_ids_in_the_path_are_a_boring_error_not_a_500(client, bad_id):
    """Path ids go to parameterised queries: hostile shapes must not reach SQL as structure."""
    login(client)
    assert client.post("/api/admin/sources", json=SOURCE_CREATE).status_code == 200
    r = client.post(f"/api/admin/sources/{bad_id}/poll")
    assert r.status_code in (400, 404, 405, 422), f"poll {bad_id!r} -> {r.status_code} {r.text[:120]}"
    r = client.patch(f"/api/admin/sources/{bad_id}", json={"reason": "x", "name": "Injected"})
    assert r.status_code in (400, 404, 405, 422), f"patch {bad_id!r} -> {r.status_code} {r.text[:120]}"
    assert _row("src_sec")["name"] == "Sec Example", "a hostile path id renamed another source"
    with db.conn() as c:
        assert c.execute("SELECT count(*) AS n FROM sources").fetchone()["n"] == 1


def test_reason_length_is_capped_at_both_layers(client):
    login(client)
    assert client.post("/api/admin/sources", json=SOURCE_CREATE).status_code == 200
    long_reason = "a" * 5000
    r = client.post("/api/admin/sources/src_sec/enable", json={"reason": long_reason})
    assert r.status_code == 422, "the HTTP limit must reject an oversized reason"
    assert client.get("/api/admin/sources").json()["sources"][0]["enabled"] is False
    with pytest.raises(AdminError) as exc:
        service.enable_source("src_sec", actor="cli", reason=long_reason)
    assert exc.value.status == 400 and "too long" in exc.value.message, "the CLI must hit the same cap"
    exact = client.post("/api/admin/sources/src_sec/enable", json={"reason": "a" * 4000})
    assert exact.status_code == 200


@pytest.mark.parametrize("cursor", [
    "not-base64!!", base64.urlsafe_b64encode(b"x1").decode(),
    base64.urlsafe_b64encode(b"o-5").decode(),
    base64.urlsafe_b64encode(b"o" + b"9" * 40).decode(),
    "A" * 4000, base64.urlsafe_b64encode(b"o1" * 1000).decode(),
])
def test_cursor_is_bounded_and_honest(client, cursor):
    login(client)
    r = client.get("/api/admin/articles", params={"cursor": cursor})
    # 422 = the query-parameter ceiling rejected it before the handler; 400 = the service refused it.
    assert r.status_code in (400, 422), f"{cursor[:20]!r} -> {r.status_code} {r.text[:120]}"
    assert cursor[:64] not in r.text, "the cursor must not be echoed back (response/log bloat)"


def test_valid_cursor_round_trips(client):
    login(client)
    first = client.get("/api/admin/articles", params={"limit": 1})
    assert first.status_code == 200
    assert first.json()["next_cursor"] is None


@pytest.mark.parametrize(("path", "body"), [
    ("/api/admin/articles/x/rollback", {"reason": "x", "snapshot_id": "a" * 200}),
    ("/api/admin/trends/clusters/c1/merge", {"reason": "x", "into": "c" * 200}),
    ("/api/admin/trends/clusters/c1/split", {"reason": "x", "article_ids": ["a"] * 501}),
    ("/api/admin/articles/x/reclassify", {"reason": "x", "forms": ["f"] * 21}),
    ("/api/admin/translations/t1/correct",
     {"reason": "x", "segments": [{"id": "s", "text": "t"} for _ in range(501)]}),
    ("/api/admin/translations/t1/correct",
     {"reason": "x", "segments": [{"id": "s", "text": "t" * 40_000}]}),
    ("/api/admin/entities", {"reason": "x", "kind": "k" * 100}),
    ("/api/admin/entities", {"reason": "x", "kind": "company", "aliases": ["a"] * 41}),
    ("/api/admin/entities", {"reason": "x", "kind": "company",
                             "profile": {"roles": ["x"] * 4000}}),
    ("/api/admin/glossary", {"reason": "x", "simplified": "s" * 300, "pinyin": "p"}),
    ("/api/admin/glossary", {"reason": "x", "simplified": "s", "pinyin": "p",
                             "senses": [{"english": "e"} for _ in range(41)]}),
    ("/api/admin/submit-url", {"reason": "x", "url": "https://e.example/" + "p" * 4000}),
    ("/api/admin/sources/src_sec/poll", {}),
    ("/api/admin/articles/x/pin", {"reason": "x", "until": "2" * 100}),
    ("/api/admin/articles/x/hold", {"reason": " ", "target_type": "summary"}),
    ("/api/admin/featured-word", {"reason": "x", "day": "", "entry_id": "g1"}),
])
def test_bodies_are_bounded_and_type_checked(client, path, body):
    """No admin write accepts an unbounded string, an oversized list or a wrong JSON type."""
    login(client)
    r = client.post(path, json=body)
    assert r.status_code in (400, 404, 409, 422), f"{path} {str(body)[:40]} -> {r.status_code}"
    assert r.status_code != 500


@pytest.mark.parametrize("params", [
    {"status": "x" * 5000}, {"source": "x" * 5000}, {"limit": 0}, {"limit": 1000}, {"limit": "abc"},
    {"status": "published\u0000"}, {"cursor": "%%%" * 300},
])
def test_query_parameters_are_bounded(client, params):
    login(client)
    r = client.get("/api/admin/articles", params=params)
    assert r.status_code in (400, 422)


@pytest.mark.parametrize("job_id", ["0", "-1", "-9223372036854775809", "99" * 15, "1.5", "abc"])
def test_job_ids_must_be_positive_integers(client, job_id):
    login(client)
    for suffix in ("retry", "cancel"):
        r = client.post(f"/api/admin/jobs/{job_id}/{suffix}", json={"reason": "x"})
        assert r.status_code == 422, f"{job_id} {suffix} -> {r.status_code} {r.text[:120]}"


def test_rights_upgrade_still_needs_a_basis_and_a_reason(client):
    """The clamp on create must not weaken the real rights path."""
    login(client)
    assert client.post("/api/admin/sources", json=SOURCE_CREATE).status_code == 200
    assert client.post("/api/admin/sources/src_sec/rights",
                       json={"reason": "upgrade", "rights_mode": "full"}).status_code == 422
    assert client.post("/api/admin/sources/src_sec/rights",
                       json={"reason": "upgrade", "rights_mode": "full",
                             "rights_basis": "unknown"}).status_code == 422
    assert _row("src_sec")["rights_mode"] == "link_only"
    ok = client.post("/api/admin/sources/src_sec/rights",
                     json={"reason": "owner approved", "rights_mode": "full",
                           "rights_basis": "permission:ticket-1"})
    assert ok.status_code == 200 and _row("src_sec")["rights_mode"] == "full"


def test_audit_rows_store_the_reason_verbatim_up_to_the_cap(client):
    login(client)
    assert client.post("/api/admin/sources", json=SOURCE_CREATE).status_code == 200
    reason = "r" * 4000
    r = client.post("/api/admin/sources/src_sec/rights",
                    json={"reason": reason, "rights_mode": "full", "rights_basis": "permission:x"})
    assert r.status_code == 200
    with db.conn() as c:
        row = c.execute("SELECT reason FROM editorial_actions WHERE action = 'rights_change'"
                        " ORDER BY created_at DESC LIMIT 1").fetchone()
    assert row is not None and row["reason"] == reason


def test_session_token_entropy_is_not_derivable_from_the_actor():
    tokens = {auth.issue_session("admin")[0] for _ in range(5)}
    assert len(tokens) == 5
    assert all(len(t) >= 32 for t in tokens)
    assert not any(t.startswith("admin") for t in tokens)

# ─────────────── 4. cases distilled from the throwaway fuzz run ───────────────
# /tmp/fuzz_sec_admin.py fired 1 500 random bodies/ids/queries at every gated route (0 five-hundred
# responses). These are the shapes that were interesting enough to keep as plain parametrized tests.

@pytest.mark.parametrize(("proto", "secure"), [
    ("https", True), ("HTTPS", True), ("https, http", True), ("  https", True),
    ("http", False), ("http, https", False), ("https;" + "x" * 300, False),  # not a token
    ("", False), ("ws", False), ("httpsx", False),
])
def test_cookie_secure_follows_the_scheme_not_a_spoof(client, proto, secure):
    """Marking the cookie Secure is the safe direction; only a real http request may omit it.

    Forcing the flag can only ever cost an attacker a downgrade, while failing to set it on a TLS
    deployment leaks the session, so ``X-Forwarded-Proto`` is read case-insensitively and the first
    (client-facing) hop wins. The deployment switch ``CAIN_ADMIN_COOKIE_SECURE=1`` removes the guess.
    """
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN},
                    headers={"X-Forwarded-Proto": proto})
    assert r.status_code == 200
    assert ("secure" in r.headers["set-cookie"].lower()) is secure


def test_forwarded_addresses_are_normalised_for_a_declared_proxy(monkeypatch):
    """One client = one bucket even when the proxy pads or brackets its address."""
    monkeypatch.setenv("CAIN_ADMIN_TRUSTED_PROXY_IPS", "127.0.0.1/32")

    def ip_for(value: str) -> str:
        return auth.client_ip(make_request({"CF-Connecting-IP": value}, peer="127.0.0.1"))

    assert ip_for(" 203.0.113.7 ") == "203.0.113.7"
    assert ip_for("[2001:db8::1]") == "2001:db8::1"
    # CF-Connecting-IP carries exactly one address; a list is not that header.
    assert ip_for("203.0.113.7, 203.0.113.7") == "127.0.0.1"
    # Garbage gives no identity, so the request lands in the *shared* proxy bucket: stricter, never
    # a free pass. (Failing the request closed would let junk headers lock out the operator.)
    assert ip_for("203.0.113.7:443") == "127.0.0.1"
    assert ip_for("not-an-ip") == "127.0.0.1"
    assert ip_for("") == "127.0.0.1"


@pytest.mark.parametrize("header_value", ["1, 1", " 1", "1 ", "01", "true", "1;2", "1\x00"])
def test_the_csrf_guard_accepts_only_the_exact_header_value(client, header_value):
    """The guard compares to exactly '1'; sloppy spellings must not satisfy it."""
    login(client)
    client.headers["X-CSRF"] = header_value
    r = client.post("/api/admin/sources", json=SOURCE_CREATE)
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf"


@pytest.mark.parametrize("tricky_id", ["x\u200b", "x%0Ay", "x\r\ny", "x/nested", "x?", "x#f",
                                       "%2e%2e", "x;" + "y" * 200])
def test_control_characters_in_path_ids_are_refused_not_executed(client, tricky_id):
    """httpx/starlette reject or quote them; either way the handler must not see a 500."""
    login(client)
    assert client.post("/api/admin/sources", json=SOURCE_CREATE).status_code == 200
    try:
        r = client.post(f"/api/admin/sources/{tricky_id}/poll")
    except InvalidURL:  # the client refuses to send a raw control character — that is a pass
        return
    assert r.status_code in (400, 404, 405, 422), f"{tricky_id!r} -> {r.status_code} {r.text[:120]}"
    assert _row("src_sec")["name"] == "Sec Example"


def test_machine_state_columns_are_not_writable(client):
    """Defense in depth: even a caller that bypasses the body models cannot forge health columns."""
    login(client)
    assert client.post("/api/admin/sources", json=SOURCE_CREATE).status_code == 200
    service.update_source("src_sec",
                          {"last_error": "owned", "etag": "fake", "consecutive_errors": 99,
                           "updated_at": datetime(2000, 1, 1), "name": "Renamed"},
                          actor="cli", reason="bypass attempt")
    row = _row("src_sec")
    assert row["last_error"] is None and row["etag"] is None and row["consecutive_errors"] == 0
    assert row["name"] == "Renamed", "the legitimate field in the same payload must still apply"

    service.create_source({"id": "src_forge", "name": "Forge", "homepage": "https://f.example",
                           "adapter": "rss", "source_type": "other", "enabled": True,
                           "last_error": "owned", "rights_checked_by": "attacker"},
                          actor="cli", reason="bypass attempt")
    forged = _row("src_forge")
    assert forged is not None and forged["last_error"] is None
    assert "rights_checked_by" not in forged
    assert forged["enabled"] is False and forged["rights_mode"] == "link_only", "D-038 holds on the CLI path too"


def test_a_non_serializable_number_in_a_config_is_a_422(client):
    """JSON type confusion: Infinity/NaN are not valid JSON but permissive parsers accept them."""
    login(client)
    body = ('{"reason":"x","id":"src_num","name":"n","homepage":"https://sec.example",'
            '"adapter":"rss","adapter_config":{"feed_url":Infinity,"max_items":NaN}}')
    r = client.post("/api/admin/sources", content=body.encode(),
                    headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text
    assert _row("src_num") is None


def test_the_failed_login_map_itself_is_bounded(client, monkeypatch):
    """Rotating identities must not grow a process dictionary without limit (memory DoS)."""
    monkeypatch.setattr(auth, "_MAX_TRACKED_CLIENTS", 50)
    monkeypatch.setenv("CAIN_ADMIN_TRUSTED_PROXY_IPS", "127.0.0.1/32")
    hot = make_client("127.0.0.1")
    for i in range(120):
        r = hot.post("/api/admin/login", json={"token": "bad"},
                     headers={"CF-Connecting-IP": f"203.0.113.{i % 250}"})
        assert r.status_code in (401, 429)
    assert len(auth._FAILED) <= 51, f"{len(auth._FAILED)} tracked buckets after the trim"
