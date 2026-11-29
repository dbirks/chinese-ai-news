"""Retention pruning (RIGHTS-04): stored page text and run diagnostics expire.

Withdrawal is *unpublishing*, not deletion, so the raw text a source never allowed us to
republish would otherwise sit in ``source_segments`` forever. This module is the deletion half of
RIGHTS-04:

* ``[retention].raw_text_days`` — for revisions whose own rights decision was
  ``summary_only``/``link_only`` (the ones whose text we may never show anyway), older than the
  window and whose article is **not** sitting in ``review_required`` (an editor may still need the
  text to decide), clear ``source_segments.text`` and set ``article_revisions.stored_text = false``.
  Ids, ``text_hash`` and ``content_hash`` survive on purpose: provenance stays checkable
  ("this summary ran on that text") without the text being kept.
* ``[retention].failed_artifact_days`` — ``processing_runs.diagnostics`` (raw model output,
  error text) older than the window is set to NULL. The run row keeps its outcome, model, prompt
  hash and token counts, so the provenance record does not change shape.

A window of ``0`` disables that part (an operator kill-switch, not "delete everything").
Revisions whose rights decision was ``excerpt``/``full`` are never touched here.

Called by the daily ``reconcile`` sweep and by ``cain retention prune``; nothing on the write path
deletes, so a pruning run is always an explicit, inspectable step.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from cain import db, log
from cain.config import pipeline_config

logger = log.get("admin.retention")

__all__ = ["DEFAULTS", "prune", "retention_windows"]

DEFAULTS = {"raw_text_days": 90, "failed_artifact_days": 30}

#: the rights decisions whose stored text may be dropped after the window
PRUNABLE_RIGHTS = ("summary_only", "link_only")

_TARGET_SELECT = """
    SELECT r.id AS revision_id
    FROM article_revisions r
    JOIN articles a ON a.id = r.article_id
    WHERE r.rights_mode = ANY(%s)
      AND r.stored_text
      AND r.created_at < %s
      AND a.status <> 'review_required'
    ORDER BY r.id
"""

#: the real sweep locks the revisions it is about to clear; a dry run only looks
_TARGET_SQL = _TARGET_SELECT + "    FOR UPDATE OF r\n"
_TARGET_PREVIEW_SQL = _TARGET_SELECT


def _days(section: str, key: str) -> int:
    cfg = pipeline_config().get(section) or {}
    try:
        return max(0, int(cfg.get(key, DEFAULTS[key])))
    except (TypeError, ValueError):
        return DEFAULTS[key]


def retention_windows() -> dict[str, int]:
    """The effective ``[retention]`` windows in days (0 = that part is disabled)."""
    return {key: _days("retention", key) for key in DEFAULTS}


def _cutoff(moment: datetime, days: int) -> datetime:
    return moment - timedelta(days=days)


def prune(now: datetime | None = None, *, dry_run: bool = False) -> dict[str, Any]:
    """Apply the retention windows; returns what was (or would be) cleared. Idempotent."""
    windows = retention_windows()
    moment = now or datetime.now(UTC)
    text_cutoff = _cutoff(moment, windows["raw_text_days"])
    diag_cutoff = _cutoff(moment, windows["failed_artifact_days"])

    with db.conn() as c:
        revisions: list[str] = []
        segments_cleared = 0
        diagnostics_cleared = 0
        if windows["raw_text_days"]:
            selection = _TARGET_PREVIEW_SQL if dry_run else _TARGET_SQL
            revisions = [r["revision_id"] for r in c.execute(selection, (list(PRUNABLE_RIGHTS), text_cutoff))]
            if revisions:
                if dry_run:
                    segments_cleared = int(c.execute(
                        "SELECT count(*) AS n FROM source_segments "
                        "WHERE revision_id = ANY(%s) AND text <> ''",
                        (revisions,),
                    ).fetchone()["n"])
                else:
                    segments_cleared = c.execute(
                        "UPDATE source_segments SET text = '' "
                        "WHERE revision_id = ANY(%s) AND text <> ''",
                        (revisions,),
                    ).rowcount
                    c.execute("UPDATE article_revisions SET stored_text = false "
                              "WHERE id = ANY(%s) AND stored_text", (revisions,))

        if dry_run:
            diagnostics_cleared = 0
            if windows["failed_artifact_days"]:
                diagnostics_cleared = int(c.execute(
                    "SELECT count(*) AS n FROM processing_runs "
                    "WHERE started_at < %s AND diagnostics IS NOT NULL",
                    (diag_cutoff,),
                ).fetchone()["n"])
        elif windows["failed_artifact_days"]:
            diagnostics_cleared = c.execute(
                "UPDATE processing_runs SET diagnostics = NULL "
                "WHERE started_at < %s AND diagnostics IS NOT NULL",
                (diag_cutoff,),
            ).rowcount

    result = {
        "dry_run": dry_run,
        "checked_at": moment.astimezone(UTC).isoformat(),
        "raw_text_days": windows["raw_text_days"],
        "failed_artifact_days": windows["failed_artifact_days"],
        "text_cutoff": text_cutoff.astimezone(UTC).isoformat(),
        "diagnostics_cutoff": diag_cutoff.astimezone(UTC).isoformat(),
        "revisions_cleared": len(revisions),
        "segments_cleared": int(segments_cleared),
        "diagnostics_cleared": int(diagnostics_cleared),
    }
    logger.info("retention check" if dry_run else "retention pruned",
                extra={k: v for k, v in result.items()})
    return result
