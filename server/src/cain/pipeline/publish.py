"""``publish`` job handler (ARCHITECTURE §4): gate → atomic snapshot.

Payload ``{article_id}``. The handler is deliberately thin — all decisions live in
:mod:`cain.publish.gate` / :mod:`cain.publish.snapshot` so the admin CLI and the editor routes can
call the same code path (one path to public visibility, PIPE-06). A missing article is a permanent
error (dead job, no retry storm); everything else the gate refuses is a *successful* no-op, because
"not publishable yet" is a normal pipeline outcome, not a failure.
"""
from __future__ import annotations

from typing import Any

from cain import db
from cain.jobs.queue import Job
from cain.jobs.runner import PermanentError, register
from cain.publish import snapshot

__all__ = ["handle"]


def _enqueue_extras(article_id: str) -> list[str]:
    """D-033 extras for the revision that just went out (ARCHITECTURE §8.1).

    Called after the snapshot is written, so the reader-facing page is never held up by these two
    calls. Each stage declines when its `article_extras` row already exists — which is also what
    keeps the republish they trigger from starting them again.
    """
    with db.conn() as c:
        row = c.execute("SELECT current_revision_id FROM articles WHERE id = %s", (article_id,)).fetchone()
    revision_id = (row or {}).get("current_revision_id")
    if not revision_id:
        return []
    from cain.pipeline import title_gloss, voice_quote  # local import: both stages enqueue through us

    return [stage.STAGE for stage in (title_gloss, voice_quote)
            if stage.enqueue_if_missing(article_id, str(revision_id)) is not None]


@register("publish")
def handle(job: Job) -> dict[str, Any]:
    payload = job.payload or {}
    article_id = payload.get("article_id")
    if not article_id:
        raise PermanentError("publish job is missing payload.article_id")
    result = snapshot.publish(str(article_id), actor="scheduler")
    if result.get("code") == "missing":
        raise PermanentError(f"article {article_id} no longer exists")
    if result.get("published"):
        result["extras"] = _enqueue_extras(str(article_id))
    return result
