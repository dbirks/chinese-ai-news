"""Admin authentication + CSRF guard (ADM-01, AC-24/25/26).

Sessions are opaque, single-purpose tokens stored as a SHA-256 hash in ``admin_sessions`` (never
the raw value). A login exchanges the bootstrap ``CAIN_ADMIN_TOKEN`` for an ``admin_sessions`` row
and a ``cain_admin`` cookie scoped to ``/api/admin``. Every non-login admin route runs through
:func:`require_admin`, which also demands the custom ``X-CSRF: 1`` header on unsafe methods — the
cookie is ``SameSite=Strict`` *and* the header cannot be set cross-origin, so the pair is the CSRF
defence (AC-26). Failed logins are rate limited per client (10 / 15 min → 429).

Hardening notes (security review 2026-12-03):

* **Login never discloses configuration.** A deployment with no ``CAIN_ADMIN_TOKEN`` answers the
  same 401 envelope as a wrong token; the disabled state is logged, not returned (an unauthenticated
  oracle would tell a scanner whether to bother).
* **The rate-limit key is not attacker-controlled.** It is a salted hash of the *client address*
  only. The old key mixed in the ``User-Agent`` header, which rotates freely, so 10 distinct UAs
  bought 10 fresh buckets and the limit protected nothing. Address headers (``CF-Connecting-IP``,
  ``X-Forwarded-For``) are honoured only when the TCP peer is a proxy the operator declared in
  ``CAIN_ADMIN_TRUSTED_PROXY_IPS`` (comma-separated IPs/CIDRs); otherwise the socket peer is used and
  the headers are ignored — so a client cannot pick its own bucket.
* **Sessions are capped** at :data:`MAX_ACTIVE_SESSIONS` per actor; the oldest are revoked.
* **Expired sessions are never trusted** even if the sweep has not run: the lookup filters on
  ``expires_at`` itself.

Environment knobs (this module reads them directly; they are deployment switches, not tunables):
``CAIN_ADMIN_TRUSTED_PROXY_IPS`` and ``CAIN_ADMIN_COOKIE_SECURE`` (``1``/``0`` to force the
``Secure`` cookie flag; default = auto-detect from the request).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, Request

from cain import db, log
from cain.config import settings

logger = log.get("admin.auth")

__all__ = ["COOKIE_NAME", "MAX_ACTIVE_SESSIONS", "SESSION_TTL", "require_admin"]

COOKIE_NAME = "cain_admin"
SESSION_TTL = timedelta(hours=12)
#: At most this many live sessions per actor; minting one more revokes the oldest (SEC, 2026-12-03).
MAX_ACTIVE_SESSIONS = 8

_MAX_ATTEMPTS = 10
_ATTEMPT_WINDOW_S = 15 * 60
#: Ceiling on tracked client buckets: behind a declared proxy every forged ``CF-Connecting-IP`` is a
#: new bucket, so an unbounded map would be a memory DoS on the API process (SEC, 2026-12-03).
_MAX_TRACKED_CLIENTS = 4096
_UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_TRUSTED_PROXIES_ENV = "CAIN_ADMIN_TRUSTED_PROXY_IPS"
_COOKIE_SECURE_ENV = "CAIN_ADMIN_COOKIE_SECURE"
_SWEEP_INTERVAL_S = 300.0

# Process-local sliding window of failed logins per salted client address. A restart forgets it,
# which is acceptable: the real secret is the (long) admin token, this only slows brute force.
_FAILED: dict[str, deque[float]] = defaultdict(deque)
_LAST_SWEEP = 0.0
_TRUSTED_CACHE: dict[str, list[Any]] = {}

_UNAUTHORIZED = {"code": "unauthorized", "message": "Admin authentication required."}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail=dict(_UNAUTHORIZED))


def _networks(raw: str) -> list[Any]:
    """Parse the trusted-proxy list once per value; invalid entries are dropped, never trusted."""
    if raw in _TRUSTED_CACHE:
        return _TRUSTED_CACHE[raw]
    nets: list[Any] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            nets.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            logger.warning("ignoring invalid CAIN_ADMIN_TRUSTED_PROXY_IPS entry", extra={"entry": item})
    _TRUSTED_CACHE.clear()
    _TRUSTED_CACHE[raw] = nets
    return nets


def _normalize_ip(value: str) -> str:
    """Canonical address text for a socket peer / header value ('' when it is not an IP)."""
    candidate = (value or "").strip().strip("[]")
    if not candidate:
        return ""
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return ""
    return str(getattr(addr, "ipv4_mapped", None) or addr)


def peer_ip(request: Request) -> str:
    """The address we actually accepted the connection from (normalised, '' when unknown)."""
    return _normalize_ip(request.client.host if request.client else "")


def trusted_proxy_networks() -> list[Any]:
    return _networks(os.environ.get(_TRUSTED_PROXIES_ENV, ""))


def _from_forwarded(request: Request) -> str:
    """Client address as reported by a trusted proxy: CF-Connecting-IP, else the rightmost XFF hop.

    Only called when the TCP peer is in :data:`_TRUSTED_PROXIES_ENV`. The *rightmost*
    ``X-Forwarded-For`` entry is used because everything left of it was appended by an earlier hop
    and is attacker-chosen; the leftmost value is the classic spoof.
    """
    direct = _normalize_ip(request.headers.get("cf-connecting-ip", ""))
    if direct:
        return direct
    xff = request.headers.get("x-forwarded-for", "")
    for hop in reversed([part.strip() for part in xff.split(",") if part.strip()]):
        addr = _normalize_ip(hop)
        if addr:
            return addr
    return ""


def client_ip(request: Request) -> str:
    """Authoritative client address for rate limiting ('' = whatever the socket says)."""
    peer = peer_ip(request)
    if not peer:
        return ""
    nets = trusted_proxy_networks()
    if not nets:
        return peer
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:  # pragma: no cover - peer_ip only returns parseable addresses
        return peer
    if any(address in net for net in nets):
        return _from_forwarded(request) or peer
    return peer


def client_hash(request: Request) -> str:
    """Salted pseudonym for rate limiting (never the raw IP, never a header the client picks)."""
    raw = f"{settings().session_secret}|{client_ip(request)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _prune(bucket: deque[float]) -> None:
    cutoff = time.monotonic() - _ATTEMPT_WINDOW_S
    while bucket and bucket[0] < cutoff:
        bucket.popleft()


def _too_many_failures(client: str) -> bool:
    bucket = _FAILED[client]
    _prune(bucket)
    return len(bucket) >= _MAX_ATTEMPTS


def _record_failure(client: str) -> None:
    _FAILED[client].append(time.monotonic())
    if len(_FAILED) > _MAX_TRACKED_CLIENTS:
        _trim_failures()


def _trim_failures() -> None:
    """Forget stale buckets, then the least recently active ones, to bound the map's size."""
    for bucket in _FAILED.values():
        _prune(bucket)
    for key in [key for key, bucket in _FAILED.items() if not bucket]:
        _FAILED.pop(key, None)
    overflow = len(_FAILED) - _MAX_TRACKED_CLIENTS
    if overflow > 0:
        stale = sorted(_FAILED, key=lambda key: _FAILED[key][-1])[:overflow]
        for key in stale:
            _FAILED.pop(key, None)
        logger.warning("dropped the oldest admin login rate-limit buckets", extra={"dropped": len(stale)})


def clear_failures(client: str) -> None:
    _FAILED.pop(client, None)


def issue_session(actor: str) -> tuple[str, datetime]:
    """Create an ``admin_sessions`` row and return ``(raw_token, expires_at)``.

    The caller sets the cookie; only the hash is ever stored, so a database leak cannot replay a
    session (the raw token is shown exactly once, in the response cookie). The number of live
    sessions per actor is capped at :data:`MAX_ACTIVE_SESSIONS` — older tokens stop working.
    """
    raw = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + SESSION_TTL
    with db.conn() as c:
        c.execute(
            "INSERT INTO admin_sessions (token_hash, actor, expires_at) VALUES (%s, %s, %s)",
            (_hash(raw), actor, expires),
        )
        c.execute(
            "DELETE FROM admin_sessions WHERE token_hash IN ("
            "  SELECT token_hash FROM admin_sessions WHERE actor = %s"
            "   ORDER BY created_at DESC OFFSET %s)",
            (actor, MAX_ACTIVE_SESSIONS),
        )
    return raw, expires


def revoke_session(raw_token: str) -> bool:
    with db.conn() as c:
        row = c.execute(
            "DELETE FROM admin_sessions WHERE token_hash = %s RETURNING token_hash",
            (_hash(raw_token),),
        ).fetchone()
    return row is not None


def _sweep_expired(c: Any) -> None:
    """Drop expired rows at most every _SWEEP_INTERVAL_S; reads filter on expires_at anyway."""
    global _LAST_SWEEP
    now = time.monotonic()
    if now - _LAST_SWEEP < _SWEEP_INTERVAL_S:
        return
    _LAST_SWEEP = now
    c.execute("DELETE FROM admin_sessions WHERE expires_at <= now()")


def verify_session(raw_token: str) -> str | None:
    """Return the actor for a valid, unexpired token; expired rows are swept as a side effect."""
    if not raw_token:
        return None
    with db.conn() as c:
        _sweep_expired(c)
        row = c.execute(
            "SELECT actor FROM admin_sessions WHERE token_hash = %s AND expires_at > now()",
            (_hash(raw_token),),
        ).fetchone()
    if row is None:
        return None
    return str(row["actor"])


def admin_enabled() -> bool:
    return bool((settings().admin_token or "").strip())


def check_token(token: str | None) -> bool:
    """Constant-time comparison against the bootstrap token. Empty configured token → disabled."""
    expected = (settings().admin_token or "").strip()
    if not expected:
        return False
    if not token:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), token.encode("utf-8"))


def login(request: Request, token: str | None) -> tuple[str, datetime]:
    """Validate the bootstrap token and mint a session. Raises HTTPException on failure.

    429 when the client is rate limited, otherwise 401 for anything that is not a correct token —
    including the admin-disabled case, so an unauthenticated caller cannot learn whether an admin
    surface exists (the distinction is logged for the operator instead).
    """
    if not admin_enabled():
        logger.warning("admin login refused: no CAIN_ADMIN_TOKEN configured")
        raise _unauthorized()
    client = client_hash(request)
    if _too_many_failures(client):
        raise HTTPException(status_code=429, detail={"code": "rate_limited",
                                                     "message": "Too many failed logins; try later."})
    if not check_token(token):
        _record_failure(client)
        logger.warning("admin login failed", extra={"client": client})
        raise _unauthorized()
    clear_failures(client)
    return issue_session("admin")


def cookie_secure(request: Request) -> bool:
    """Whether to flag the session cookie ``Secure``.

    Auto: any hop reporting ``https`` (``X-Forwarded-Proto``/``Forwarded``) or a TLS socket. Forcing
    it on is always the safe direction, so a client that lies about the scheme can only make the
    cookie stricter. Set ``CAIN_ADMIN_COOKIE_SECURE=1`` to require it regardless of the request
    (recommended for the public deployment), ``=0`` only for local plain-http development.
    """
    flag = os.environ.get(_COOKIE_SECURE_ENV, "").strip().lower()
    if flag in {"1", "true", "yes", "on", "always"}:
        return True
    if flag in {"0", "false", "no", "off", "never"}:
        return False
    headers = request.headers
    proto = (headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto == "https":
        return True
    if not proto:
        forwarded = headers.get("forwarded") or ""
        for part in forwarded.split(";"):
            key, _, value = part.partition("=")
            if key.strip().lower() == "proto" and value.strip().strip('"').lower() == "https":
                return True
    return request.url.scheme.lower() == "https"


def _client_ip(request: Request) -> str:  # pragma: no cover - kept symmetric with client_hash
    return peer_ip(request)


def require_admin(request: Request) -> str:
    """FastAPI dependency: the actor for an authenticated admin request.

    401 for a missing/invalid/expired session cookie; 403 when an unsafe method arrives without
    the ``X-CSRF: 1`` header (AC-26). Returns the actor name (``"admin"``).
    """
    token = request.cookies.get(COOKIE_NAME)
    actor = verify_session(token) if token else None
    if actor is None:
        raise _unauthorized()
    if request.method in _UNSAFE and request.headers.get("x-csrf", "") != "1":
        raise HTTPException(status_code=403, detail={"code": "csrf",
                                                     "message": "Missing X-CSRF header."})
    return actor
