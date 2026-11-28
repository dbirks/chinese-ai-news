"""Admin authentication + CSRF guard (ADM-01, AC-24/25/26).

Sessions are opaque, single-purpose tokens stored as a SHA-256 hash in ``admin_sessions`` (never
the raw value). A login exchanges the bootstrap ``CAIN_ADMIN_TOKEN`` for an ``admin_sessions`` row
and a ``cain_admin`` cookie scoped to ``/api/admin``. Every non-login admin route runs through
:func:`require_admin`, which also demands the custom ``X-CSRF: 1`` header on unsafe methods — the
cookie is ``SameSite=Strict`` *and* the header cannot be set cross-origin, so the pair is the CSRF
defence (AC-26). Failed logins are rate limited per salted client id (10 / 15 min → 429).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request

from cain import db, log
from cain.config import settings

logger = log.get("admin.auth")

__all__ = ["COOKIE_NAME", "SESSION_TTL", "require_admin"]

COOKIE_NAME = "cain_admin"
SESSION_TTL = timedelta(hours=12)

_MAX_ATTEMPTS = 10
_ATTEMPT_WINDOW_S = 15 * 60
_UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Process-local sliding window of failed logins per salted client id. A restart forgets it, which
# is acceptable: the real secret is the (long) admin token, this only slows brute force.
_FAILED: dict[str, deque[float]] = defaultdict(deque)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def client_hash(request: Request) -> str:
    """Salted pseudonym for rate limiting (never the raw IP)."""
    ip = request.client.host if request.client else ""
    ua = request.headers.get("user-agent", "")
    raw = f"{settings().session_secret}|{ip}|{ua}"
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


def clear_failures(client: str) -> None:
    _FAILED.pop(client, None)


def issue_session(actor: str) -> tuple[str, datetime]:
    """Create an ``admin_sessions`` row and return ``(raw_token, expires_at)``.

    The caller sets the cookie; only the hash is ever stored, so a database leak cannot replay a
    session (the raw token is shown exactly once, in the response cookie).
    """
    raw = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + SESSION_TTL
    with db.conn() as c:
        c.execute(
            "INSERT INTO admin_sessions (token_hash, actor, expires_at) VALUES (%s, %s, %s)",
            (_hash(raw), actor, expires),
        )
    return raw, expires


def revoke_session(raw_token: str) -> bool:
    with db.conn() as c:
        row = c.execute(
            "DELETE FROM admin_sessions WHERE token_hash = %s RETURNING token_hash",
            (_hash(raw_token),),
        ).fetchone()
    return row is not None


def verify_session(raw_token: str) -> str | None:
    """Return the actor for a valid, unexpired token; expired rows are swept as a side effect."""
    with db.conn() as c:
        c.execute("DELETE FROM admin_sessions WHERE expires_at <= now()")
        row = c.execute(
            "SELECT actor, expires_at FROM admin_sessions WHERE token_hash = %s",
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

    503 when admin is disabled (no token configured), 429 when the client is rate limited,
    401 on a wrong/missing token (the failed attempt is recorded).
    """
    if not admin_enabled():
        raise HTTPException(status_code=503, detail={"code": "admin_disabled",
                                                     "message": "Admin access is disabled."})
    client = client_hash(request)
    if _too_many_failures(client):
        raise HTTPException(status_code=429, detail={"code": "rate_limited",
                                                     "message": "Too many failed logins; try later."})
    if not check_token(token):
        _record_failure(client)
        logger.warning("admin login failed", extra={"client": client})
        raise HTTPException(status_code=401, detail={"code": "unauthorized",
                                                     "message": "Invalid admin token."})
    clear_failures(client)
    return issue_session("admin")


def cookie_secure(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return proto == "https"


def _client_ip(request: Request) -> str:  # pragma: no cover - helper kept symmetric with client_hash
    return request.client.host if request.client else ""


def require_admin(request: Request) -> str:
    """FastAPI dependency: the actor for an authenticated admin request.

    401 for a missing/invalid/expired session cookie; 403 when an unsafe method arrives without
    the ``X-CSRF: 1`` header (AC-26). Returns the actor name (``"admin"``).
    """
    token = request.cookies.get(COOKIE_NAME)
    actor = verify_session(token) if token else None
    if actor is None:
        raise HTTPException(status_code=401, detail={"code": "unauthorized",
                                                     "message": "Admin authentication required."})
    if request.method in _UNSAFE and request.headers.get("x-csrf", "") != "1":
        raise HTTPException(status_code=403, detail={"code": "csrf",
                                                     "message": "Missing X-CSRF header."})
    return actor

