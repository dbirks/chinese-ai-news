"""What happens when a stage job dies (retries exhausted or permanent error).

The article must not be stranded: the publication gate decides what is honest to show with whatever passed.
- translate / review_translation dead → continue to annotate (the reviewed summary can still be published; the
  unreviewed translation stays hidden because the gate only shows translations with a matching passing review).
- screen / summarize / review_summary / annotate dead → publish (gate falls back to a link-only card when no summary passed).
"""
from __future__ import annotations

from cain import db
from cain.jobs import queue
from cain.jobs.queue import Job
from cain.jobs.runner import on_dead


def _article_and_revision(job: Job) -> tuple[str | None, str | None]:
    p = job.payload or {}
    article_id, revision_id = p.get("article_id"), p.get("revision_id")
    with db.conn() as c:
        if not revision_id and p.get("summary_id"):
            row = c.execute("SELECT revision_id FROM summary_versions WHERE id = %s", (p["summary_id"],)).fetchone()
            revision_id = row and row["revision_id"]
        if not revision_id and p.get("translation_id"):
            row = c.execute("SELECT revision_id FROM translation_versions WHERE id = %s",
                            (p["translation_id"],)).fetchone()
            revision_id = row and row["revision_id"]
        if not article_id and revision_id:
            row = c.execute("SELECT article_id FROM article_revisions WHERE id = %s", (revision_id,)).fetchone()
            article_id = row and row["article_id"]
    return article_id, revision_id


def _publish(job: Job) -> None:
    article_id, _ = _article_and_revision(job)
    if article_id:
        queue.enqueue("publish", {"article_id": article_id}, key=f"publish:{article_id}:after-dead:{job.id}")


def _annotate(job: Job) -> None:
    article_id, revision_id = _article_and_revision(job)
    if article_id and revision_id:
        from cain.pipeline.review_translation import _enqueue_annotate

        _enqueue_annotate(article_id, revision_id)


for _kind in ("screen", "summarize", "review_summary", "annotate"):
    on_dead(_kind)(_publish)
for _kind in ("translate", "review_translation"):
    on_dead(_kind)(_annotate)
