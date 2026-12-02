"""Atomic publication snapshots (PIPE-06, AC-21; ARCHITECTURE §7).

One transaction per article: lock the row, ask the gate, project the document, and either leave the
current snapshot untouched or insert a new one and flip ``articles.current_snapshot_id`` in the same
commit. Readers (``cain.api.feeds``) join on that pointer only, so an insert can never expose a mix
of old summary and new translation — the snapshot is the unit of visibility, and a crash rolls the
whole thing back.

Publishing is idempotent: the document digest (canonical JSON, minus the volatile
``provenance.last_updated_at``) is compared against the current snapshot, so a re-run with unchanged
inputs creates no new row and no duplicate index entries.
"""
from __future__ import annotations

import hashlib
import json
from collections import deque
from typing import Any

import psycopg

from cain import db, log
from cain.ids import new_id
from cain.pipeline import state
from cain.publish import gate, projection, withdraw

logger = log.get("publish.snapshot")

__all__ = ["publish", "publish_in_tx"]

#: provenance fields that change on every rebuild and must not defeat idempotency
VOLATILE_DOC_FIELDS = ("provenance", "last_updated_at")
#: gate codes that mean "this must stop being visible", as opposed to "not ready yet"
WITHDRAWAL_CODES = frozenset({"withdrawn", "blocked", "rights_revoked"})
#: ADR 0005: an unfinished article is put back the way it came, quietly, with no editorial hold
INCOMPLETE_STATUS_REASON = f"{gate.INCOMPLETE}: {gate.INCOMPLETE_REASON}"
#: where a quietly withdrawn article goes: still being worked on, not withdrawn by an editor
INCOMPLETE_HOLD_STATUS = "enriching"
#: the two statuses a story the pipeline itself published can be in; anything else (withdrawn,
#: skipped, review_required, superseded, …) is an editorial state the publisher must not overwrite
PUBLISHABLE_STATUSES = frozenset({"published", "eligible"})


def doc_digest(doc: dict[str, Any]) -> str:
    """Stable content digest of a public_doc, ignoring ``provenance.last_updated_at``."""
    body = json.loads(json.dumps(doc, ensure_ascii=False))
    provenance = body.get("provenance")
    if isinstance(provenance, dict):
        provenance.pop("last_updated_at", None)
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _status_path(source: str, target: str) -> list[str] | None:
    """Shortest legal route through :data:`cain.pipeline.state.ALLOWED` (PIPE-04)."""
    if source == target:
        return []
    seen: set[str] = {source}
    queue: deque[list[str]] = deque([[source]])
    while queue:
        path = queue.popleft()
        for nxt in sorted(state.ALLOWED.get(path[-1], ())):
            if nxt in seen:
                continue
            if nxt == target:
                return [*path[1:], nxt]
            seen.add(nxt)
            queue.append([*path, nxt])
    return None


def _move_status(c: psycopg.Connection, article_id: str, target: str, reason: str) -> str:
    """Move an article to ``target`` through legal transitions, walking intermediate states."""
    row = c.execute("SELECT status FROM articles WHERE id = %s", (article_id,)).fetchone()
    if row is None:
        raise ValueError(f"article {article_id} not found")
    path = _status_path(row["status"], target)
    if path is None:
        # Only reachable for hand-set states outside the diagram (e.g. a DBA set 'superseded').
        # Republishing must not strand the article, so move it and say so loudly in the log.
        logger.warning("no legal status path to %s from %s for %s; setting directly",
                       target, row["status"], article_id)
        c.execute("UPDATE articles SET status = %s, status_reason = %s, updated_at = now() WHERE id = %s",
                  (target, reason, article_id))
        return target
    for step in path:
        state.transition(c, article_id, step, reason)
    return target


def _jieba_text(text: str) -> str:
    """jieba search tokens joined by spaces, for ``to_tsvector('simple', …)`` (Chinese has no spaces)."""
    if not text.strip():
        return ""
    try:
        import jieba
    except ImportError:  # pragma: no cover - jieba is a declared dependency
        return text
    return " ".join(tok for tok in (t.strip() for t in jieba.lcut_for_search(text)) if tok)


def _current_snapshot(c: psycopg.Connection, article_id: str) -> dict[str, Any] | None:
    return c.execute(
        """
        SELECT s.id, s.public_doc, s.mode
          FROM publication_snapshots s
          JOIN articles a ON a.current_snapshot_id = s.id
         WHERE a.id = %s AND s.withdrawn_at IS NULL
        """,
        (article_id,),
    ).fetchone()


def publish_in_tx(c: psycopg.Connection, article_id: str, actor: str = "scheduler") -> dict[str, Any]:
    """Publish inside the caller's transaction (the row lock and commit are the caller's)."""
    article = c.execute(
        "SELECT id, status, current_snapshot_id FROM articles WHERE id = %s FOR UPDATE", (article_id,)
    ).fetchone()
    if article is None:
        return {"published": False, "article_id": article_id, "reason": "Article not found",
                "code": "missing", "snapshot_id": None}

    decision = gate.evaluate(c, article_id)
    if not decision.publishable:
        return _blocked(c, article, decision, actor)

    built = projection.build_public_doc(c, article_id, decision)
    doc: dict[str, Any] = built["doc"]
    search_text: str = built["search_text"]
    digest = doc_digest(doc)

    current = _current_snapshot(c, article_id)
    if current is not None and doc_digest(current["public_doc"]) == digest:
        # Nothing changed: keep the snapshot, make sure the article still reads as published.
        _move_status(c, article_id, "published", decision.reason)
        return {"published": True, "changed": False, "article_id": article_id,
                "mode": doc["mode"], "snapshot_id": current["id"], "reason": decision.reason}

    snapshot_id = new_id("pub")
    c.execute(
        """
        INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason, summary_id,
                                           translation_id, classification_id, score_id, public_doc,
                                           search_text, search_tsv, supersedes)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, to_tsvector('simple', %s), %s)
        """,
        (
            snapshot_id, article_id, decision.revision_id, doc["mode"], decision.reason,
            decision.summary_id if decision.shows_summary else None, decision.translation_id,
            decision.classification_id, decision.score_id,
            db.Jsonb(doc), search_text, _jieba_text(search_text),
            current["id"] if current else None,
        ),
    )
    c.execute("UPDATE articles SET current_snapshot_id = %s, updated_at = now() WHERE id = %s",
              (snapshot_id, article_id))
    _move_status(c, article_id, "published", decision.reason)
    logger.info("published snapshot", extra={"article_id": article_id, "snapshot_id": snapshot_id,
                                             "mode": doc["mode"], "actor": actor})
    return {"published": True, "changed": True, "article_id": article_id, "mode": doc["mode"],
            "snapshot_id": snapshot_id, "supersedes": current["id"] if current else None,
            "reason": decision.reason}


def _note_once_per_article(c: psycopg.Connection, article_id: str, decision: gate.GateDecision) -> None:
    """Log the first time we notice this article is held back; stay quiet on every re-run.

    ``status_reason`` is the marker: it is set to the same constant whenever the article is held
    incomplete, so a repeated publish does not spam the log (one busy source cannot fill it).
    """
    row = c.execute("SELECT status_reason FROM articles WHERE id = %s", (article_id,)).fetchone()
    if row is not None and row["status_reason"] == _hold_reason(decision):
        return
    logger.info("publication held: article not complete", extra={
        "article_id": article_id, "code": decision.code, "cause": decision.incomplete_cause,
        "rights_mode": decision.rights_mode})


def _hold_reason(decision: gate.GateDecision) -> str:
    if decision.final_code:
        return f"{decision.final_code}: {decision.reason}"
    return INCOMPLETE_STATUS_REASON


def _hold_incomplete(c: psycopg.Connection, article: dict[str, Any], decision: gate.GateDecision,
                     actor: str) -> dict[str, Any]:
    """ADR 0005: an article that is still being processed must not sit on the site.

    A live snapshot is withdrawn with reason ``incomplete`` and a story the pipeline published itself
    returns to ``enriching`` — this is deliberately not
    :func:`cain.publish.withdraw.withdraw_in_tx`, which records an editorial withdrawal and lands the
    article in ``withdrawn``. §3's diagram has no ``published → enriching`` edge (the state machine
    never anticipated an automatic unpublish), so the status is written directly here, from the row
    the publisher already holds locked; editorial statuses are left alone.
    """
    article_id = article["id"]
    _note_once_per_article(c, article_id, decision)
    live = c.execute(
        "SELECT id FROM publication_snapshots WHERE article_id = %s AND withdrawn_at IS NULL",
        (article_id,),
    ).fetchall()
    new_status = (INCOMPLETE_HOLD_STATUS
                  if live and article["status"] in PUBLISHABLE_STATUSES else None)
    if decision.final_code and (new_status or article["status"]) == INCOMPLETE_HOLD_STATUS:
        # Review attempts are used up, or only an excerpt could be read: nothing more will make it
        # publishable, so say so rather than leave the story "enriching" for ever. Reprocessing moves it out of `skipped` again (§3).
        new_status = "skipped"
    if live:
        c.execute(
            "UPDATE publication_snapshots SET withdrawn_at = now(), withdrawn_reason = %s "
            "WHERE article_id = %s AND withdrawn_at IS NULL",
            (gate.INCOMPLETE, article_id),
        )
        c.execute(
            """
            INSERT INTO editorial_actions (id, actor, action, target_type, target_id, reason,
                                           before, after)
            VALUES (%s, %s, 'withdraw', 'article', %s, %s, %s, %s)
            """,
            (new_id("act"), actor, article_id, decision.reason,
             db.Jsonb({"current_snapshot_id": article["current_snapshot_id"],
                       "status": article["status"]}),
             db.Jsonb({"current_snapshot_id": None, "status": new_status or article["status"],
                       "snapshots": len(live), "code": gate.INCOMPLETE})),
        )
    # The pointer and the reason are written on every pass (idempotent); the status only moves when
    # something was actually taken down. A story already `skipped` keeps the reason it was skipped for
    # (daily_cap, too_old, below_threshold …): "still being translated" would be false there (D-036).
    # Only a used-up review, which is itself a reason to skip, replaces it.
    keep_reason = (new_status or article["status"]) == "skipped" and not decision.final_code
    c.execute("UPDATE articles SET current_snapshot_id = NULL, status = COALESCE(%s, status), "
              "status_reason = CASE WHEN %s THEN status_reason ELSE %s END, updated_at = now() "
              "WHERE id = %s",
              (new_status, keep_reason, _hold_reason(decision), article_id))
    if live:
        logger.info("publication withdrawn pending completion", extra={
            "article_id": article_id, "snapshots": len(live), "cause": decision.incomplete_cause,
            "actor": actor})
        return {"published": False, "withdrawn": True, "quietly": True, "article_id": article_id,
                "reason": decision.reason, "code": decision.code,
                "incomplete_cause": decision.incomplete_cause, "snapshot_id": None,
                "withdrawn_snapshots": len(live)}
    return {"published": False, "withdrawn": False, "held": True, "article_id": article_id,
            "reason": decision.reason, "code": decision.code,
            "incomplete_cause": decision.incomplete_cause, "snapshot_id": None}


def _blocked(c: psycopg.Connection, article: dict[str, Any], decision: gate.GateDecision,
             actor: str) -> dict[str, Any]:
    """Not publishable: withdraw live snapshots when the cause is rights/state, otherwise hold."""
    live = article["current_snapshot_id"] is not None or c.execute(
        "SELECT 1 FROM publication_snapshots WHERE article_id = %s AND withdrawn_at IS NULL LIMIT 1",
        (article["id"],),
    ).fetchone() is not None

    if decision.code == gate.INCOMPLETE:
        # Checked before the withdrawal codes: 'incomplete' never means 'rights revoked', and an
        # article whose rights are too narrow for the policy is unpublished the same quiet way.
        return _hold_incomplete(c, article, decision, actor)

    if decision.code in WITHDRAWAL_CODES and live:
        result = withdraw.withdraw_in_tx(c, article["id"], actor, decision.reason)
        return {"published": False, "withdrawn": True, "article_id": article["id"],
                "reason": decision.reason, "code": decision.code,
                "snapshot_id": None, "withdrawn_snapshots": result["snapshots"]}

    # Gate held (PIPE-04 `review_required`). An already-published story is never demoted here: that
    # move belongs to an editor action, not to a re-run of the gate.
    if decision.hold and not live:
        _move_status(c, article["id"], "review_required", decision.reason)
    return {"published": False, "withdrawn": False, "hold": bool(decision.hold),
            "article_id": article["id"], "reason": decision.reason, "code": decision.code,
            "snapshot_id": None}


def publish(article_id: str, actor: str = "scheduler") -> dict[str, Any]:
    """The only path to public visibility for ``article_id``. Returns what happened."""
    with db.conn() as c:
        return publish_in_tx(c, article_id, actor)
