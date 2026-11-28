"""``publish`` job handler (ARCHITECTURE §4): gate → atomic snapshot.

Payload ``{article_id}``. The handler is deliberately thin — all decisions live in
:mod:`cain.publish.gate` / :mod:`cain.publish.snapshot` so the admin CLI and the editor routes can
call the same code path (one path to public visibility, PIPE-06). A missing article is a permanent
error (dead job, no retry storm); everything else the gate refuses is a *successful* no-op, because
"not publishable yet" is a normal pipeline outcome, not a failure.
"""
from __future__ import annotations

from typing import Any

from cain.jobs.queue import Job
from cain.jobs.runner import PermanentError, register
from cain.publish import snapshot

__all__ = ["handle"]


@register("publish")
def handle(job: Job) -> dict[str, Any]:
    payload = job.payload or {}
    article_id = payload.get("article_id")
    if not article_id:
        raise PermanentError("publish job is missing payload.article_id")
    result = snapshot.publish(str(article_id), actor="scheduler")
    if result.get("code") == "missing":
        raise PermanentError(f"article {article_id} no longer exists")
    return result
