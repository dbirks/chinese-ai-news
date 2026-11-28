"""Withdrawal and rights revocation (RIGHTS-03/04, AC-21, PIPE-06).

Withdrawal is *removal from public visibility*, not deletion: every snapshot of the article gets
``withdrawn_at``/``withdrawn_reason`` and ``articles.current_snapshot_id`` goes NULL, so the feeds,
search index and article endpoints (which all read the current, non-withdrawn snapshot) stop serving
it in one commit, while editors keep the row for audit. The audit trail is an ``editorial_actions``
row — required by AC-21, which also wants trend evidence recomputed (see
:func:`revoke_source_rights`, the caller that enqueues the ``trends`` job).
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import psycopg

from cain import db, log
from cain.ids import new_id
from cain.jobs import queue
from cain.pipeline import state
from cain.publish.gate import MODE_ORDER

logger = log.get("publish.withdraw")

__all__ = ["revoke_source_rights", "withdraw", "withdraw_in_tx"]

DEFAULT_REASON = "Withdrawn by editorial decision."
#: how many articles one rights change re-publishes in one call (bounded, AC-21)
MAX_REPUBLISH = 5000


def _audit(c: psycopg.Connection, actor: str, action: str, target_type: str, target_id: str,
           reason: str, before: dict[str, Any] | None, after: dict[str, Any] | None) -> str:
    action_id = new_id("act")
    c.execute(
        """
        INSERT INTO editorial_actions (id, actor, action, target_type, target_id, reason, before, after)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (action_id, actor, action, target_type, target_id, reason,
         db.Jsonb(before) if before is not None else None,
         db.Jsonb(after) if after is not None else None),
    )
    return action_id


def withdraw_in_tx(c: psycopg.Connection, article_id: str, actor: str = "editor",
                   reason: str = DEFAULT_REASON) -> dict[str, Any]:
    """Withdraw inside the caller's transaction (used by the publisher and by admin actions)."""
    article = c.execute(
        "SELECT id, status, current_snapshot_id FROM articles WHERE id = %s FOR UPDATE", (article_id,)
    ).fetchone()
    if article is None:
        raise ValueError(f"article {article_id} not found")

    rows = c.execute(
        "UPDATE publication_snapshots SET withdrawn_at = now(), withdrawn_reason = %s "
        "WHERE article_id = %s AND withdrawn_at IS NULL RETURNING id",
        (reason, article_id),
    ).fetchall()
    c.execute("UPDATE articles SET current_snapshot_id = NULL, updated_at = now() WHERE id = %s",
              (article_id,))
    state.transition(c, article_id, "withdrawn", reason)
    _audit(c, actor, "withdraw", "article", article_id, reason,
           {"current_snapshot_id": article["current_snapshot_id"], "status": article["status"]},
           {"current_snapshot_id": None, "status": "withdrawn", "snapshots": len(rows)})
    logger.info("article withdrawn", extra={"article_id": article_id, "actor": actor,
                                            "snapshots": len(rows)})
    return {"article_id": article_id, "snapshots": len(rows), "reason": reason, "actor": actor}


def withdraw(article_id: str, actor: str = "editor", reason: str = DEFAULT_REASON,
             *, conn: psycopg.Connection | None = None) -> dict[str, Any]:
    """Withdraw an article and all of its snapshots; pass ``conn`` to join a caller's transaction."""
    if conn is not None:
        return withdraw_in_tx(conn, article_id, actor, reason)
    with db.conn() as c:
        return withdraw_in_tx(c, article_id, actor, reason)


def revoke_source_rights(source_id: str, new_mode: str, actor: str = "editor",
                        reason: str = DEFAULT_REASON) -> dict[str, Any]:
    """Lower a source's rights mode and re-publish every affected article (AC-21).

    Each article goes back through :func:`cain.publish.snapshot.publish`, which recomputes the mode
    against the new ceiling: texts the source no longer permits disappear from the new snapshot, and
    an article that may not be shown at all is withdrawn rather than left stale. Trends are asked to
    recompute once, because a downgrade can change cluster evidence.
    """
    if new_mode not in MODE_ORDER:
        raise ValueError(f"unknown rights mode {new_mode!r}")
    from cain.publish import snapshot  # deferred: snapshot imports this module

    with db.conn() as c:
        source = c.execute("SELECT id, name, rights_mode FROM sources WHERE id = %s FOR UPDATE",
                           (source_id,)).fetchone()
        if source is None:
            raise ValueError(f"source {source_id} not found")
        before_mode = source["rights_mode"]
        c.execute("UPDATE sources SET rights_mode = %s, updated_at = now() WHERE id = %s",
                  (new_mode, source_id))
        _audit(c, actor, "rights_change", "source", source_id, reason,
               {"rights_mode": before_mode}, {"rights_mode": new_mode})
        article_ids = [r["id"] for r in c.execute(
            "SELECT id FROM articles WHERE source_id = %s ORDER BY discovered_at DESC LIMIT %s",
            (source_id, MAX_REPUBLISH),
        ).fetchall()]

    results = [snapshot.publish(article_id, actor=actor) for article_id in article_ids]

    now_ts = int(datetime.now(UTC).timestamp())
    trends_job = queue.enqueue("trends", {}, key=f"trends:rights:{now_ts}", priority=30)

    return {"source_id": source_id, "from": before_mode, "to": new_mode, "articles": len(results),
            "withdrawn": sum(1 for r in results if r.get("withdrawn")),
            "modes": [r.get("mode") for r in results if r.get("published")],
            "trends_job_id": trends_job, "results": results}
