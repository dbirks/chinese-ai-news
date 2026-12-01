"""The Chinese headline, word by word (D-033; ARCHITECTURE §8.1).

A reader who knows the alphabet but not the characters should be able to point at any word of a
Chinese title and get its toneful pinyin plus a gloss that fits *this* headline. That costs one
model call per published revision, and the answer is only trusted when the tokens, written one
after another, spell the title exactly — :func:`cain.publish.extras.title_gloss` re-checks that on
every projection, so a later title edit drops the gloss instead of showing a mismatched one.

Payload ``{article_id, revision_id}``. A split that does not reproduce the title is a normal
outcome, not a failure: it is logged as ``title_gloss_mismatch`` and nothing is stored (the
idempotency key means the stage is not asked again for the same prompt version).
"""
from __future__ import annotations

import re
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, log
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import TitleGlossOutput
from cain.prompts import load, render, wrap_untrusted
from cain.providers import router

logger = log.get("pipeline.title_gloss")

STAGE = "title_gloss"
KIND = "title_words"
#: a reader nicety after the story is on the page, so it waits behind the pipeline's own stages
PRIORITY = 30

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def has_chinese(text: str | None) -> bool:
    """True when there is anything here a reader might need help sounding out."""
    return bool(_CJK.search(text or ""))


def _plain(text: str) -> str:
    """The characters a split has to reproduce, spaces aside."""
    return re.sub(r"\s+", "", text or "")


def stored(c: Any, revision_id: str) -> bool:
    """Does this revision already have a gloss? (Also what stops a republish from re-asking.)"""
    return c.execute("SELECT 1 FROM article_extras WHERE revision_id = %s AND kind = %s",
                     (revision_id, KIND)).fetchone() is not None


def enqueue_if_missing(article_id: str, revision_id: str) -> int | None:
    """Queue the gloss for one published revision (§8.1): Chinese title, nothing stored yet."""
    with db.conn() as c:
        row = c.execute("SELECT original_title FROM articles WHERE id = %s", (article_id,)).fetchone()
        if row is None or not has_chinese(row["original_title"]) or stored(c, revision_id):
            return None
        prompt = load(STAGE)
    return queue.enqueue(STAGE, {"article_id": article_id, "revision_id": revision_id},
                         key=f"{STAGE}:{article_id}:{revision_id}:{router.config_hash(STAGE, prompt.id)}",
                         resource=router.resource_for(STAGE), priority=PRIORITY)


@register(STAGE)
def handle(job: queue.Job) -> dict[str, Any]:
    payload = job.payload or {}
    article_id, revision_id = payload.get("article_id"), payload.get("revision_id")
    if not article_id or not revision_id:
        raise PermanentError("title_gloss needs article_id and revision_id")
    revision_id = str(revision_id)
    with db.conn() as c:
        row = c.execute("SELECT original_title FROM articles WHERE id = %s", (article_id,)).fetchone()
        if row is None:
            raise PermanentError(f"article {article_id} no longer exists")
        if stored(c, revision_id):
            return {"skipped": "already", "article_id": article_id}
    title = row["original_title"] or ""
    if not has_chinese(title):
        return {"skipped": "no_chinese_title", "article_id": article_id}

    prompt = load(STAGE)
    user = render(prompt, title=wrap_untrusted(str(article_id), title))
    run_id, output, result = run_model(
        stage=STAGE, role=STAGE, schema=TitleGlossOutput, prompt=prompt, user=user,
        article_id=str(article_id), revision_id=revision_id)
    words = [w.model_dump(mode="json") for w in output.words]
    if _plain("".join(str(w.get("zh") or "") for w in words)) != _plain(title):
        logger.info("title_gloss_mismatch", extra={"article_id": article_id, "revision_id": revision_id,
                                                   "run_id": run_id,
                                                   "model": result.resolved_model or result.requested_model})
        return {"stored": False, "reason": "title_gloss_mismatch", "run_id": run_id}

    with db.conn() as c:
        c.execute("INSERT INTO article_extras (revision_id, kind, data, run_id) "
                  "VALUES (%s, %s, %s, %s) ON CONFLICT (revision_id, kind) DO NOTHING",
                  (revision_id, KIND, Jsonb({"words": words}), run_id))
    queue.enqueue("publish", {"article_id": article_id},
                  key=f"publish:{article_id}:{revision_id}:{STAGE}", priority=60)
    logger.info("title gloss stored", extra={"article_id": article_id, "revision_id": revision_id,
                                             "words": len(words),
                                             "model": result.resolved_model or result.requested_model})
    return {"stored": True, "words": len(words), "run_id": run_id}
