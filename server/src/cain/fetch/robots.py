"""robots.txt checking with a small in-process cache (SRC-04, ING-02).

One entry per origin, TTL 24h. Failures are deliberately not all equal: a missing robots.txt is
permission, an authentication wall is not, and a flaky network must not permanently disable a
source, so we allow and simply do not cache (and log) so the next poll re-checks.
"""
from __future__ import annotations

import logging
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
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise safe.FetchError("permanent", f"not an origin-carrying url: {url}")
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


def reset() -> None:
    """Drop the cache (tests, or after a policy change)."""
    with _lock:
        _cache.clear()


def cached_origins() -> list[str]:
    with _lock:
        return sorted(_cache)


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
    with _lock:
        if entry.expires_at > time.monotonic():
            _cache[origin] = entry
        else:
            _cache.pop(origin, None)
    return _decide(entry, url, user_agent)
