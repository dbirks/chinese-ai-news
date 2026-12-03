"""robots.txt checking with a small in-process cache (SRC-04, ING-02).

One entry per origin, TTL 24h. Failures are deliberately not all equal: a missing robots.txt is
permission, an authentication wall is not, and a flaky network must not permanently disable a
source, so we allow and simply do not cache (and log) so the next poll re-checks.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from cain.fetch import safe

log = logging.getLogger(__name__)

USER_AGENT = "ChineseAINewsBot"
CACHE_TTL_S = 24 * 3600
ROBOTS_MAX_BYTES = 256_000
MISSING_STATUSES = (404, 410)
#: Origins whose rules we hold in memory. The key is derived from a *source-supplied* URL (every
#: link in a feed can name another host), so an unbounded dict is a slow memory leak reachable by
#: one hostile feed with ten thousand distinct hosts.
MAX_CACHED_ORIGINS = 512
_DEFAULT_PORTS = {"http": 80, "https": 443}
#: a hostname we may fetch: ASCII, lowercase, no percent-encoding, no funny business. IPv6 literals
#: arrive from urlsplit without brackets and are checked canonically below.
_HOST_OK = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,251}[a-z0-9])?")


@dataclass
class _Entry:
    """Decision for an origin: either a parsed ruleset, or allow/disallow everything.

    ``expires_at`` in the past means "do not cache" (transient failure).
    """

    rules: RobotFileParser | None  # None => use allow_all
    allow_all: bool
    expires_at: float


_lock = threading.Lock()
_cache: dict[str, _Entry] = {}


def origin_of(url: str) -> str:
    """Cache/robots key for a URL: lowercase scheme+host, userinfo dropped, default port dropped.

    Dropping userinfo matters twice over: the origin is the key of a shared cache, and
    ``http://x@victim.example`` and ``http://victim.example`` are the same site whose one robots.txt
    governs both — so they must not be allowed to hold separate decisions.
    """
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise safe.FetchError("permanent", f"not an origin-carrying url: {url}")
    scheme = parts.scheme.lower()
    try:
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise safe.FetchError("permanent", f"malformed host in url: {url}") from exc
    if not host or "%" in host:
        raise safe.FetchError("permanent", f"malformed host in url: {url}")
    if ":" in host:  # IPv6 literal: only the canonical spelling
        try:
            if str(ipaddress.ip_address(host)) != host:
                raise ValueError
        except ValueError:
            raise safe.FetchError("permanent", f"malformed host in url: {url}") from None
    elif not _HOST_OK.fullmatch(host):
        raise safe.FetchError("permanent", f"malformed host in url: {url}")
    if ":" in host:
        host = f"[{host}]"
    if port is None or _DEFAULT_PORTS.get(scheme) == port:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def redirect_disallowed(original_url: str, final_url: str, *, user_agent: str = USER_AGENT) -> bool:
    """Did a redirect move us to another origin whose own robots.txt forbids the destination?

    ``allowed()`` can only speak for the URL it was given; following a redirect to a host that says
    no would make our robots compliance a joke, so adapters ask this after the fetch.
    """
    if not final_url or final_url == original_url:
        return False
    try:
        if origin_of(original_url) == origin_of(final_url):
            return False
        return not allowed(final_url, user_agent=user_agent)
    except safe.FetchError:
        return True  # an origin we cannot even name is not permission to fetch it


def reset() -> None:
    """Drop the cache (tests, or after a policy change)."""
    with _lock:
        _cache.clear()


def cached_origins() -> list[str]:
    with _lock:
        return sorted(_cache)


def _remember(origin: str, entry: _Entry) -> None:
    """Store one decision, keeping the cache bounded (see MAX_CACHED_ORIGINS)."""
    with _lock:
        if origin not in _cache and len(_cache) >= MAX_CACHED_ORIGINS:
            for stale in [key for key, val in _cache.items() if val.expires_at <= time.monotonic()]:
                _cache.pop(stale, None)
            while len(_cache) >= MAX_CACHED_ORIGINS:
                _cache.pop(min(_cache, key=lambda key: _cache[key].expires_at))
        if entry.expires_at > time.monotonic():
            _cache[origin] = entry
        else:
            _cache.pop(origin, None)


def _decide(entry: _Entry, url: str, user_agent: str) -> bool:
    if entry.rules is None:
        return entry.allow_all
    return entry.rules.can_fetch(user_agent, url)


def _load(origin: str, user_agent: str) -> _Entry:
    robots_url = f"{origin}/robots.txt"
    now = time.monotonic()
    try:
        result = safe.fetch(robots_url, accept="text/plain", max_bytes=ROBOTS_MAX_BYTES)
    except safe.FetchError as exc:
        if exc.error_class == "rights" or exc.status in (401, 403, 451):
            log.info("robots: %s denied to us (%s) -> disallow all", origin, exc.status)
            return _Entry(rules=None, allow_all=False, expires_at=now + CACHE_TTL_S)
        if exc.error_class == "transient":
            log.warning("robots: transient failure for %s (%s) -> allow, not cached", origin, exc)
            return _Entry(rules=None, allow_all=True, expires_at=0.0)
        if exc.status in MISSING_STATUSES:
            return _Entry(rules=None, allow_all=True, expires_at=now + CACHE_TTL_S)
        log.info("robots: unusable for %s (%s) -> allow, not cached", origin, exc)
        return _Entry(rules=None, allow_all=True, expires_at=0.0)

    if result.status not in (200, 206):
        log.warning("robots: unexpected http %s for %s -> allow, not cached", result.status, origin)
        return _Entry(rules=None, allow_all=True, expires_at=0.0)

    rules = RobotFileParser()
    rules.set_url(robots_url)
    try:
        rules.parse(result.body.decode("utf-8", "replace").splitlines())
    except Exception as exc:  # noqa: BLE001 - any broken robots.txt must be permissive, never fatal
        log.warning("robots: unparseable file for %s (%s) -> allow", origin, exc)
        return _Entry(rules=None, allow_all=True, expires_at=now + CACHE_TTL_S)
    return _Entry(rules=rules, allow_all=True, expires_at=now + CACHE_TTL_S)


def allowed(url: str, *, user_agent: str = USER_AGENT) -> bool:
    """May we fetch ``url`` for ``user_agent``? Missing/unreadable robots.txt is permissive."""
    origin = origin_of(url)
    now = time.monotonic()
    with _lock:
        entry = _cache.get(origin)
        if entry is not None and entry.expires_at > now:
            return _decide(entry, url, user_agent)
    entry = _load(origin, user_agent)
    _remember(origin, entry)
    return _decide(entry, url, user_agent)
