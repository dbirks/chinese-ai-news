"""Rollback to a previously eligible published version (PROV-04, AC-03).

Publication is append-only: every snapshot of an article stays in the table and the article points
at one of them (``articles.current_snapshot_id``). When the newest version turns out to be the wrong
one — a summary an editor later disliked, a translation that drifted, a classification that
misplaced the story — the editor's move is not to edit history but to *point back* at an earlier
snapshot, with a recorded reason.

The word that does the work is **eligible**. Rights can be reduced after a version was published
(D-038: a source is either `full` or `link_only`, and a revocation lowers the ceiling to the point
where the story may not be shown at all), and a version that was lawful to publish then may be
unlawful now. So a rollback re-runs the same rules the publication gate applies — the snapshot's mode
must still fit under the *current* ceiling of its own revision's rights decision and the source's
live rights mode, and the summary / translation
it displays must still be approved and not superseded — rather than trusting the snapshot's own
historical ``mode``. A withdrawn article is never brought back by a rollback: that is the restore
path's job, with its own audit.

Nothing here re-renders or mutates a snapshot: the pointer moves, an ``editorial_actions`` row
records who did it and why.
"""
from __future__ import annotations

from typing import Any

from cain import db, ids, log
from cain.admin.service import AdminError
from cain.publish import gate

logger = log.get("admin.rollback")

__all__ = ["eligible_snapshot", "rollback"]

#: article states a rollback must not publish out of
BLOCKED_STATES = ("withdrawn", "blocked")


def _mode_index(mode: str) -> int:
    """Rank of a display mode; anything unknown is the most restrictive (the gate's convention)."""
    return gate.MODE_ORDER.index(mode) if mode in gate.MODE_ORDER else -1


def _min_mode(a: str, b: str) -> str:
    """The more permissive-restricted of two rights modes (same rule as :mod:`cain.publish.gate`)."""
    return a if _mode_index(a) <= _mode_index(b) else b


def _latest_review(c: Any, target_type: str, target_id: str) -> str | None:
    row = c.execute(
        "SELECT result FROM review_versions WHERE target_type = %s AND target_id = %s "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (target_type, target_id),
    ).fetchone()
    return row["result"] if row else None


def _summary_still_shows(c: Any, snapshot: dict[str, Any]) -> bool:
    """The summary this snapshot displays still approved (the gate's own rule, VER-06)."""
    if not snapshot["summary_id"]:
        return False
    summary = c.execute(
        "SELECT status FROM summary_versions WHERE id = %s AND revision_id = %s",
        (snapshot["summary_id"], snapshot["revision_id"]),
    ).fetchone()
    if summary is None or summary["status"] not in gate.SUMMARY_STATUSES:
        return False
    result = _latest_review(c, "summary", snapshot["summary_id"])
    return result is None or result in gate.review_pass_results()


def _translation_still_shows(c: Any, snapshot: dict[str, Any]) -> bool:
    if not snapshot["translation_id"]:
        return False
    trn = c.execute(
        "SELECT status, complete, scope FROM translation_versions WHERE id = %s AND revision_id = %s",
        (snapshot["translation_id"], snapshot["revision_id"]),
    ).fetchone()
    if trn is None or trn["status"] not in gate.TRANSLATION_STATUSES:
        return False
    result = _latest_review(c, "translation", snapshot["translation_id"])
    if result is None or result not in gate.review_pass_results():
        return False
    # D-038: the only mode that shows text is `full`, and that needs the whole article translated.
    return bool(trn["complete"])


def eligible_snapshot(c: Any, article: dict[str, Any], snapshot: dict[str, Any]) -> tuple[bool, str]:
    """Is ``snapshot`` still publishable for ``article`` under today's rights and reviews?"""
    if snapshot["withdrawn_at"] is not None:
        return False, "that version was withdrawn"
    if snapshot["article_id"] != article["id"]:
        return False, "that snapshot does not belong to this article"
    if snapshot["mode"] not in gate.MODE_ORDER:
        # A card from before D-038 (summary_only / excerpt): the site publishes no such mode now.
        return False, "that version was a card, and the site publishes full translations only"

    rights = _min_mode(snapshot["revision_rights_mode"], article["source_rights_mode"])
    if _mode_index(snapshot["mode"]) > _mode_index(rights):
        return False, (
            f"rights were reduced to {rights} since this version was published; "
            f"showing {snapshot['mode']} is no longer permitted"
        )

    if snapshot["mode"] == gate.LINK_ONLY:
        return True, ""
    if not _summary_still_shows(c, snapshot):
        return False, "the summary in that version is no longer approved"
    if snapshot["mode"] == gate.FULL and not _translation_still_shows(c, snapshot):
        return False, "the translation in that version is no longer approved"
    return True, ""


_SNAPSHOT_SQL = """
    SELECT ps.id, ps.article_id, ps.revision_id, ps.mode, ps.summary_id, ps.translation_id,
           ps.published_at, ps.withdrawn_at, r.rights_mode AS revision_rights_mode
      FROM publication_snapshots ps
      JOIN article_revisions r ON r.id = ps.revision_id
     WHERE ps.id = %s AND ps.article_id = %s
"""


def rollback(article_id: str, snapshot_id: str, *, actor: str, reason: str) -> dict[str, Any]:
    """Point ``article_id`` back at an earlier, still-eligible snapshot and record why (PROV-04)."""
    if not reason or not reason.strip():
        raise AdminError("reason is required", status=400)
    reason = reason.strip()

    with db.conn() as c:
        article = c.execute(
            """
            SELECT a.id, a.status, a.current_snapshot_id, s.rights_mode AS source_rights_mode,
                   s.enabled AS source_enabled
            FROM articles a JOIN sources s ON s.id = a.source_id
            WHERE a.id = %s FOR UPDATE OF a
            """,
            (article_id,),
        ).fetchone()
        if article is None:
            raise AdminError(f"article {article_id} not found", status=404)
        if article["status"] in BLOCKED_STATES:
            raise AdminError(f"cannot roll back a {article['status']} article", status=409)
        if not article["source_enabled"] and article["source_rights_mode"] == gate.LINK_ONLY:
            # The same hard stop the gate applies (RIGHTS-03): the permission behind the item is gone.
            raise AdminError("the source is disabled and metadata-only: nothing may be published "
                             "under it", status=409)

        snapshot = c.execute(_SNAPSHOT_SQL, (snapshot_id, article_id)).fetchone()
        if snapshot is None:
            raise AdminError(f"snapshot {snapshot_id} is not a version of {article_id}", status=404)
        if snapshot["withdrawn_at"] is not None:
            raise AdminError("that version was withdrawn; restore the article instead", status=409)
        if snapshot["id"] == article["current_snapshot_id"]:
            raise AdminError("that version is already the published one", status=409)
        newer = c.execute(
            "SELECT count(*) AS n FROM publication_snapshots "
            "WHERE article_id = %s AND id <> %s AND published_at >= %s",
            (article_id, snapshot_id, snapshot["published_at"]),
        ).fetchone()["n"]
        if not int(newer):
            raise AdminError("only a previously published version can be rolled back to", status=409)

        ok, why = eligible_snapshot(c, article, snapshot)
        if not ok:
            raise AdminError(f"version {snapshot_id} is no longer eligible: {why}", status=409)

        c.execute("UPDATE articles SET current_snapshot_id = %s, updated_at = now() WHERE id = %s",
                  (snapshot_id, article_id))
        action_id = ids.new_id("act")
        c.execute(
            """
            INSERT INTO editorial_actions (id, actor, action, target_type, target_id, reason, before, after)
            VALUES (%s, %s, 'rollback', 'article', %s, %s, %s, %s)
            """,
            (action_id, actor, article_id, reason,
             db.Jsonb({"current_snapshot_id": article["current_snapshot_id"]}),
             db.Jsonb({"current_snapshot_id": snapshot_id, "mode": snapshot["mode"],
                       "revision_id": snapshot["revision_id"],
                       "snapshot_published_at": snapshot["published_at"].isoformat()})),
        )

    logger.info("rolled back to a previous version", extra={
        "article_id": article_id, "snapshot_id": snapshot_id, "mode": snapshot["mode"],
        "actor": actor})
    return {"article_id": article_id, "snapshot_id": snapshot_id, "mode": snapshot["mode"],
            "previous_snapshot_id": article["current_snapshot_id"], "action_id": action_id,
            "actor": actor, "rolled_back": True}
