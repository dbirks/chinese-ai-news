"""Public-release hardening: no private defaults, admin never cached, SSRF allowlist, salt hygiene.

Covers the security fixes made before the repository goes public:
* ``CAIN_LLM_BASE_URL`` ships empty and the collective provider refuses to build without it (PROV/SEC);
* ``CAIN_SESSION_SECRET`` ships empty; an effective random per-process salt is used instead;
* every ``/api/admin`` response (any method) is ``private, no-store`` while public feeds keep
  ``public, max-age=60``;
* ``_blocked_ip`` blocks carrier-grade NAT / Tailscale space, not just ``is_private`` ranges (SEC-02);
* ``sources check --allow-private`` restores the process-wide setting afterwards (SEC-02).

DB + fake provider only; no network.
"""
from __future__ import annotations

import ipaddress
import logging
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from cain import config

ADMIN_TOKEN = "s3cr3t-admin-token"

pytestmark = pytest.mark.timeout(60)


@pytest.fixture(autouse=True)
def _clean(clean_db):
    yield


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
    client.headers["X-CSRF"] = "1"


def _reload_settings(monkeypatch, *, admin_token: str | None = ADMIN_TOKEN) -> None:
    """Rebuild the cached settings from the environment (as a restart does), then pin the admin token."""
    config.settings.cache_clear()
    if admin_token is not None:
        monkeypatch.setattr(config.settings(), "admin_token", admin_token)


# ─────────────── admin cache policy (SEC) ───────────────

def test_admin_get_is_not_cacheable(client):
    login(client)
    r = client.get("/api/admin/overview")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, no-store"


def test_admin_post_is_not_cacheable(client):
    login(client)
    r = client.post("/api/admin/logout")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, no-store"


def test_admin_get_without_session_is_not_cacheable(client):
    """Even the 401/405 error responses must not be cacheable."""
    r = client.get("/api/admin/sources")
    assert r.status_code == 401
    assert r.headers["cache-control"] == "private, no-store"


def test_public_feed_keeps_short_public_cache(client):
    r = client.get("/api/latest")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=60"


def test_health_still_no_store(client):
    r = client.get("/api/health")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"


# ─────────────── no private defaults in the shipped config (SEC) ───────────────

def test_settings_have_no_private_defaults():
    for name in ("llm_base_url", "session_secret"):
        default = config.Settings.model_fields[name].default
        assert default == "", f"{name} must ship empty, got {default!r}"


def test_collective_provider_without_base_url_raises_clear_error():
    from cain.providers.base import ProviderError
    from cain.providers.collective import CollectiveProvider

    with pytest.raises(ProviderError) as exc:
        CollectiveProvider("", "key")
    assert "CAIN_LLM_BASE_URL is not set" in str(exc.value)


def test_router_refuses_collective_without_base_url(monkeypatch):
    from cain.providers import router
    from cain.providers.base import ProviderError

    s = config.settings()
    monkeypatch.setattr(s, "llm_provider", "collective")
    monkeypatch.setattr(s, "llm_base_url", "")
    with pytest.raises(ProviderError, match="CAIN_LLM_BASE_URL is not set"):
        router.provider_for("summarize")


def test_fake_provider_works_with_empty_base_url(monkeypatch):
    """The fake must stay usable offline, with no base URL configured at all."""
    from cain.providers import router

    s = config.settings()
    monkeypatch.setattr(s, "llm_provider", "fake")
    monkeypatch.setattr(s, "llm_base_url", "")
    provider, model_id, alias = router.provider_for("summarize")
    assert provider.name == "fake"
    assert model_id and alias


# ─────────────── session secret / salt (SEC) ───────────────

def test_empty_session_secret_yields_stable_random_salt(monkeypatch):
    monkeypatch.setattr(config.settings(), "session_secret", "")
    salt = config.effective_session_secret()
    assert re.fullmatch(r"[0-9a-f]{64}", salt), salt
    assert config.effective_session_secret() == salt
    # a settings reload (cache_clear) must not rotate the salt mid-process
    config.settings.cache_clear()
    try:
        assert config.effective_session_secret() == salt
    finally:
        config.settings.cache_clear()


def test_configured_session_secret_is_used_verbatim(monkeypatch):
    monkeypatch.setenv("CAIN_SESSION_SECRET", "x" * 40)
    config.settings.cache_clear()
    try:
        assert config.effective_session_secret() == "x" * 40
        assert config.configured_session_secret() == "x" * 40
        assert not config.session_secret_weak()
        monkeypatch.delenv("CAIN_SESSION_SECRET", raising=False)
        config.settings.cache_clear()
        assert config.configured_session_secret() == ""
        assert config.session_secret_weak()
    finally:
        monkeypatch.delenv("CAIN_SESSION_SECRET", raising=False)
        config.settings.cache_clear()


def test_rate_limit_salt_uses_the_effective_secret(monkeypatch):
    """Empty config secret still gives a stable, non-literal salted hash."""
    from cain.api.ratelimit import correction_client_hash

    monkeypatch.setattr(config.settings(), "session_secret", "")
    first = correction_client_hash("203.0.113.7", "curl/8")
    assert re.fullmatch(r"[0-9a-f]{32}", first)
    assert correction_client_hash("203.0.113.7", "curl/8") == first
    assert correction_client_hash("198.51.100.9", "curl/8") != first
    monkeypatch.setattr(config.settings(), "session_secret", "y" * 40)
    assert correction_client_hash("203.0.113.7", "curl/8") != first


def test_startup_warns_about_weak_session_secret(monkeypatch, caplog):
    """Admin enabled + absent secret = a warning at startup, never a crash."""
    monkeypatch.delenv("CAIN_SESSION_SECRET", raising=False)
    _reload_settings(monkeypatch)
    from cain.api.app import create_app

    try:
        with caplog.at_level(logging.WARNING, logger="cain.api.app"):
            app = create_app()
        assert app is not None
        assert "CAIN_SESSION_SECRET is unset or short; using a random per-process salt" in caplog.text
    finally:
        config.settings.cache_clear()


def test_startup_warns_about_a_short_session_secret(monkeypatch, caplog):
    monkeypatch.setenv("CAIN_SESSION_SECRET", "dev-only-change-me")
    _reload_settings(monkeypatch)
    from cain.api.app import create_app

    try:
        with caplog.at_level(logging.WARNING, logger="cain.api.app"):
            create_app()
        assert "CAIN_SESSION_SECRET is unset or short" in caplog.text
    finally:
        monkeypatch.delenv("CAIN_SESSION_SECRET", raising=False)
        config.settings.cache_clear()


def test_startup_silent_with_a_strong_session_secret(monkeypatch, caplog):
    monkeypatch.setenv("CAIN_SESSION_SECRET", "z" * 40)
    _reload_settings(monkeypatch)
    from cain.api.app import create_app

    try:
        with caplog.at_level(logging.WARNING, logger="cain.api.app"):
            create_app()
        assert "CAIN_SESSION_SECRET" not in caplog.text
    finally:
        monkeypatch.delenv("CAIN_SESSION_SECRET", raising=False)
        config.settings.cache_clear()


def test_startup_silent_without_admin(monkeypatch, caplog):
    """No admin token (login disabled) means the salt is not guarding an admin surface."""
    monkeypatch.delenv("CAIN_SESSION_SECRET", raising=False)
    _reload_settings(monkeypatch, admin_token="")
    from cain.api.app import create_app

    try:
        assert config.settings().admin_token == ""
        with caplog.at_level(logging.WARNING, logger="cain.api.app"):
            create_app()
        assert "CAIN_SESSION_SECRET" not in caplog.text
    finally:
        config.settings.cache_clear()


# ─────────────── SSRF allowlist (SEC-02) ───────────────

@pytest.mark.parametrize("ip", [
    "100.100.5.5",                # carrier-grade NAT / Tailscale — ipaddress says is_private False
    "100.64.0.1",
    "100.127.255.255",
    "fd7a:115c:a1e0::1",          # Tailscale IPv6 ULA
    "10.0.0.1",
    "127.0.0.1",
    "169.254.169.254",
    "fd00:ec2::254",
    "::",
    "0.0.0.0",
    "224.0.0.1",
    "::ffff:10.0.0.1",            # IPv4-mapped private
    "not-an-ip",
])
def test_blocked_addresses(ip):
    from cain.fetch.safe import _blocked_ip

    assert _blocked_ip(ip) is True, f"{ip} must never be contacted"


@pytest.mark.parametrize("ip", ["1.1.1.1", "2606:4700::1111", "8.8.8.8", "93.184.216.34"])
def test_allowed_addresses(ip):
    from cain.fetch.safe import _blocked_ip

    assert _blocked_ip(ip) is False
    assert ipaddress.ip_address(ip).is_global


# ─────────────── sources check leaves the process setting alone (SEC-02) ───────────────

class _Recorder:
    """Adapter stand-in: records the flag it saw, optionally fails like a broken connector."""

    version = "test"

    def __init__(self, seen: list[bool], *, fail: bool = False) -> None:
        self.seen = seen
        self.fail = fail

    def discover(self, source: dict):
        from cain.config import settings

        self.seen.append(settings().fetch_allow_private)
        if self.fail:
            raise RuntimeError("connector exploded")
        return SimpleNamespace(items=[], not_modified=False, status=200)


@pytest.fixture
def source_row():
    from cain import db

    sid = "src_hardening"
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, adapter_config, "
            "enabled, rights_mode, rights_basis) VALUES (%s, 'Hardening', 'https://example.org', "
            "'independent_blog', 'rss', '{}'::jsonb, true, 'summary_only', 'owned_fixture')",
            (sid,),
        )
    return sid


def _check(source_row: str, monkeypatch, *, fail: bool) -> dict:
    from cain.admin import service
    from cain.config import settings
    from cain.sources import adapters

    seen: list[bool] = []
    monkeypatch.setattr(settings(), "fetch_allow_private", False)
    monkeypatch.setitem(adapters.ADAPTERS, "rss", _Recorder(seen, fail=fail))
    out = service.check_source(source_row, allow_private=True)
    assert seen == [True], "the dry-run must have run with the private flag on"
    return out


def test_check_source_restores_allow_private(source_row, monkeypatch):
    from cain.config import settings

    out = _check(source_row, monkeypatch, fail=False)
    assert out["ok"] is True
    assert settings().fetch_allow_private is False


def test_check_source_restores_allow_private_after_failure(source_row, monkeypatch):
    from cain.config import settings

    out = _check(source_row, monkeypatch, fail=True)
    assert out["ok"] is False and "connector exploded" in out["error"]
    assert settings().fetch_allow_private is False, "a failed dry-run must not leave SSRF checks off"


def test_check_source_without_allow_private_does_not_touch_the_flag(source_row, monkeypatch):
    from cain.admin import service
    from cain.config import settings
    from cain.sources import adapters

    seen: list[bool] = []
    monkeypatch.setattr(settings(), "fetch_allow_private", False)
    monkeypatch.setitem(adapters.ADAPTERS, "rss", _Recorder(seen))
    service.check_source(source_row)
    assert seen == [False]
    assert settings().fetch_allow_private is False
