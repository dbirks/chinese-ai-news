"""Rate limiting for public write endpoints (corrections).

Postgres-backed: corrections rows salted-hashed per client, counted within a sliding hour.
"""
from __future__ import annotations

import hashlib
from typing import Any

from cain import db
from cain.config import settings

CORRECTIONS_PER_HOUR = 5
_WINDOW_S = 3600


def client_ip(request: Any) -> str:
    """The real client IP, for the purpose of counting corrections per client.

    chinese-ai.news is served behind Cloudflare, so the socket peer is a shared Cloudflare edge IP
    and the *authoritative* client address is the single ``CF-Connecting-IP`` header Cloudflare sets
    (it overwrites any client-supplied value). We deliberately do NOT read ``X-Forwarded-For``: that
    header is a client-appendable chain (Cloudflare appends to it, so the leftmost hop stays
    attacker-controlled), so trusting it would let a spammer mint an unlimited number of fresh rate
    buckets by spoofing it. With no ``CF-Connecting-IP`` present (local dev / a direct connection)
    we fall back to the socket peer. Trusting ``CF-Connecting-IP`` is only sound while the origin is
    firewalled to Cloudflare's ranges; that firewalling is an infrastructure concern (report to owner).
    """
    cf = request.headers.get("cf-connecting-ip")
    if cf and "," not in cf:
        ip = cf.strip()
        if ip:
            return ip
    client = getattr(request, "client", None)
    return client.host if client else ""


def correction_client_hash(ip: str | None, user_agent: str | None = None) -> str:
    """sha256(session_secret + ip)[:32]. A salted pseudonym, never the raw IP (never stored).

    The identity is the client IP *only*. The old code mixed the User-Agent into the digest, which
    made the limit trivially bypassable: behind a shared proxy the IP component was constant and the
    UA was attacker-controlled, so rotating ``User-Agent`` minted a fresh 5/hour bucket per request
    (see ``user_agent`` — still accepted for signature compatibility, now ignored). ``user_agent`` is
    unused by design; do not fold it back in.
    """
    secret = settings().session_secret
    raw = f"{secret}|{ip or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def correction_identity(request: Any) -> str:
    """Resolve the request's client and hash it — the correction bucket key (never the raw IP)."""
    return correction_client_hash(client_ip(request))


def corrections_in_window(client_hash: str) -> int:
    """Count corrections from this client hash within the last hour."""
    with db.conn() as c:
        row = c.execute(
            "SELECT count(*) AS n FROM corrections "
            "WHERE client_hash = %s AND created_at > now() - make_interval(secs => %s)",
            (client_hash, _WINDOW_S),
        ).fetchone()
    return int(row["n"]) if row else 0


def correction_allowed(client_hash: str, limit: int = CORRECTIONS_PER_HOUR) -> bool:
    return corrections_in_window(client_hash) < limit


def remaining_for(client_hash: str, limit: int = CORRECTIONS_PER_HOUR) -> int:
    return max(0, limit - corrections_in_window(client_hash))
