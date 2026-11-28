"""Rate limiting for public write endpoints (corrections).

Postgres-backed: corrections rows salted-hashed per client, counted within a sliding hour.
"""
from __future__ import annotations

import hashlib

from cain import db
from cain.config import settings

CORRECTIONS_PER_HOUR = 5
_WINDOW_S = 3600


def correction_client_hash(ip: str | None, user_agent: str | None) -> str:
    """sha256(session_secret + ip + UA)[:32]. A salted pseudonym, never the raw IP (never stored)."""
    secret = settings().session_secret
    raw = f"{secret}|{ip or ''}|{user_agent or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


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
