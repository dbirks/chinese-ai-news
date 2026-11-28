"""Article status machine (PIPE-04, ARCHITECTURE §3).

    discovered → extracted → screened → enriching → eligible → published
                      ↘ skipped (irrelevant/spam/over cap)   ↘ review_required (gate held)
    any → failed | blocked | withdrawn ; published → superseded ; withdrawn → eligible (restore)

``TERMINAL`` states are reachable from *every* state, so the table below only lists the forward and
editorial moves; :func:`transition` adds the terminal ones when it builds ``ALLOWED``. Stages call
it inside their own transaction, so an illegal jump aborts the whole unit of work rather than
leaving half-processed state behind.
"""
from __future__ import annotations

import psycopg

from cain import db

__all__ = ["ALLOWED", "STATES", "TERMINAL", "get_status", "transition"]

#: states every state may reach (the `any →` row of the diagram in §3)
TERMINAL = frozenset({"failed", "blocked", "withdrawn"})

#: forward flow plus the explicitly documented editorial/recovery moves
FORWARD: dict[str, set[str]] = {
    "discovered": {"extracted", "skipped"},
    "extracted": {"screened", "skipped"},
    "screened": {"enriching", "skipped", "review_required"},
    "enriching": {"eligible", "review_required", "skipped"},
    "review_required": {"eligible", "skipped"},
    "eligible": {"published"},
    "published": {"superseded"},
    "superseded": set(),
    "withdrawn": {"eligible"},  # editor restore, never straight to published (AC-21)
    "failed": {"discovered", "extracted"},  # operator re-runs a stage after fixing the cause
    "blocked": {"discovered", "extracted"},  # rights cleared or fixture re-verified
    "skipped": {"discovered", "extracted", "screened", "enriching", "eligible"},
}

#: the contract used by every stage: legal targets from a given status
ALLOWED: dict[str, set[str]] = {
    status: targets | (TERMINAL - {status}) for status, targets in FORWARD.items()
}

STATES = frozenset(ALLOWED)


def transition(conn: psycopg.Connection, article_id: str, to: str, reason: str | None = None) -> str:
    """Move an article to ``to``; raises ValueError on an illegal transition (PIPE-04).

    ``conn`` is used as given, so the caller owns the transaction boundary. Re-entering the current
    status is a no-op (idempotent stage re-runs must not fail).
    """
    if to not in STATES:
        raise ValueError(f"unknown article status {to!r}")
    row = conn.execute(
        "SELECT status FROM articles WHERE id = %s FOR UPDATE", (article_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"article {article_id} not found")
    current = row["status"]
    if current == to:
        return to
    if to not in ALLOWED.get(current, set()):
        raise ValueError(f"illegal article transition {current} → {to} (article {article_id})")
    conn.execute(
        "UPDATE articles SET status = %s, status_reason = %s, updated_at = now() WHERE id = %s",
        (to, reason, article_id),
    )
    return to


def get_status(article_id: str) -> str | None:
    """Current status for the ops CLI / admin views (None when the article is gone)."""
    with db.conn() as c:
        row = c.execute("SELECT status FROM articles WHERE id = %s", (article_id,)).fetchone()
    return row["status"] if row else None
