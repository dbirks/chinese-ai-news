"""`featured_word` job handler (ARCHITECTURE §4, VOC-04): the daily glossary word.

Payload ``{"day": "YYYY-MM-DD"}`` (the dispatcher sends the local day in
``[schedule].featured_word_tz``); missing means "today in that timezone". Selection itself is
idempotent — a day that already has a featured word keeps it — so retries and manual re-runs are
free. With no approved glossary entry to choose we raise ``PermanentError``: retrying cannot fix
an empty dictionary, and the queue should park the job in `dead` where the operator sees it.
After the word is chosen, D-033's character breakdown (``glossary_chars``) is queued for it if the
entry does not have one yet — the word of the day is the one word worth taking apart.
"""
from __future__ import annotations

from typing import Any

from cain import log
from cain.glossary import featured
from cain.jobs.queue import Job
from cain.jobs.runner import PermanentError, register
from cain.pipeline import glossary_chars

logger = log.get("pipeline.featured_job")

__all__ = ["handle"]


@register("featured_word")
def handle(job: Job) -> dict[str, Any]:
    day = (job.payload or {}).get("day")
    try:
        result = featured.pick_for_day(day)
    except LookupError as exc:
        raise PermanentError(f"featured_word: {exc}") from exc
    logger.info("featured word", extra={"day": result["day"], "reason": result["reason"]})
    glossary_chars.enqueue_if_missing(result["entry"]["id"])  # D-033: the word of the day explains itself, char by char
    return {"day": result["day"], "entry_id": result["entry"]["id"], "reason": result["reason"]}
