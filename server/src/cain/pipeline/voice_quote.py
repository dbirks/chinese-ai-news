"""Voices: the author's own argument, quoted verbatim (D-033; ARCHITECTURE §8.1).

The Voices column leads with someone's argument, so its pull quote is never a rewrite: one model call
picks a sentence out of *the English we published* and :mod:`cain.publish.extras` only ships it while
that text still contains it. The stage reads the live snapshot's own document — the same segments, in
the same order, that the reader sees — so a quote it accepts cannot be dropped at projection time for
reasons of rights or alignment. The author's role is stored only when the text states it; a job title
is never guessed from a name or an outlet.

Payload ``{article_id, revision_id}``; runs on a published revision that is Voices (section `voices`,
or a form of opinion/interview/essay) and carries a full English translation, once per revision. A
quote that is not character-for-character in the translation is asked for once more with the failure
stated; if it still does not match, an empty quote is stored — no pull quote rather than an invented
one.
"""
from __future__ import annotations

import json
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, log
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import VoiceQuoteOutput
from cain.prompts import load, render, wrap_untrusted
from cain.providers import router
from cain.providers.base import truncate
from cain.publish import extras, gate

logger = log.get("pipeline.voice_quote")

STAGE = "voice_quote"
KIND = "voice_quote"
#: what counts as a voice: the home column, or a form that is someone arguing
VOICE_FORMS = ("opinion", "interview", "essay")
#: a reader nicety on a page that is already live, so it waits behind the pipeline's own stages
PRIORITY = 30
MAX_QUOTE_CHARS = 200
#: what the model may read; a longer translation is cut rather than summarised into a quote
MAX_TRANSLATION_CHARS = 6000
RETRY_NOTE = (
    "Your previous answer was rejected: the quote was not found in the translation character for "
    "character, or it was longer than 200 characters. Copy one sentence (or one clause) exactly as it "
    "appears above, within 200 characters, or return an empty quote."
)


def is_voice(section: str | None, forms: list[str] | None) -> bool:
    """The Voices column: the editor's/classifier's section call, or an opinion-type form."""
    return section == "voices" or bool(set(forms or []) & set(VOICE_FORMS))


def english_text(doc: dict[str, Any] | None) -> str:
    """The published English, exactly as the projection joins the shipped segments."""
    segments = ((doc or {}).get("reading") or {}).get("segments") or []
    return " ".join(str(seg.get("en") or "") for seg in segments if isinstance(seg, dict)).strip()


def _live_doc(c: Any, article_id: str, revision_id: str) -> dict[str, Any] | None:
    """The public document currently shown for this revision, or None (stale job, taken down)."""
    row = c.execute(
        """
        SELECT s.public_doc AS doc
          FROM publication_snapshots s JOIN articles a ON a.current_snapshot_id = s.id
         WHERE a.id = %s AND s.revision_id = %s AND s.withdrawn_at IS NULL
        """,
        (article_id, revision_id),
    ).fetchone()
    return row["doc"] if row else None


def _context(c: Any, article_id: str, revision_id: str) -> dict[str, Any] | None:
    """Everything the prompt needs, or None when this revision has nothing to quote from."""
    doc = _live_doc(c, article_id, revision_id)
    if doc is None or doc.get("mode") != gate.FULL:
        return None  # no complete English translation on the page
    if not is_voice(doc.get("section"), doc.get("forms")):
        return None
    english = english_text(doc)
    if not english:
        return None
    return {"author_name": (doc.get("author") or "").strip() or None,
            "source_name": ((doc.get("source") or {}).get("name") or "").strip() or None,
            "english": english}


def stored(c: Any, revision_id: str) -> bool:
    """Does this revision already have a quote row? (Also what stops a republish from re-asking.)"""
    return c.execute("SELECT 1 FROM article_extras WHERE revision_id = %s AND kind = %s",
                     (revision_id, KIND)).fetchone() is not None


def _accepted(quote: str, english: str) -> bool:
    """A quote we may ship: short, and character for character inside the published translation."""
    text = quote.strip()
    if not text or len(text) > MAX_QUOTE_CHARS:
        return False
    return extras.normalize_for_match(text) in extras.normalize_for_match(english)


def enqueue_if_missing(article_id: str, revision_id: str) -> int | None:
    """Queue the quote for one published revision: Voices, fully translated, nothing stored yet."""
    with db.conn() as c:
        if stored(c, revision_id) or _context(c, article_id, revision_id) is None:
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
        raise PermanentError("voice_quote needs article_id and revision_id")
    revision_id = str(revision_id)
    with db.conn() as c:
        if stored(c, revision_id):
            return {"skipped": "already", "article_id": article_id}
        ctx = _context(c, str(article_id), revision_id)
    if ctx is None:
        # Out of date (withdrawn, superseded, reclassified, rights narrowed): no model call.
        logger.info("voice_quote_skipped", extra={"article_id": article_id, "revision_id": revision_id})
        return {"skipped": "not quotable", "article_id": article_id, "revision_id": revision_id}

    prompt = load(STAGE)
    meta = wrap_untrusted(str(article_id), json.dumps(
        {"author": ctx["author_name"], "source": ctx["source_name"]}, ensure_ascii=False))
    translation = wrap_untrusted(str(article_id), truncate(ctx["english"], MAX_TRANSLATION_CHARS))

    def ask(note: str) -> tuple[str, VoiceQuoteOutput]:
        run_id, output, _result = run_model(
            stage=STAGE, role=STAGE, schema=VoiceQuoteOutput, prompt=prompt,
            user=render(prompt, meta=meta, translation=translation, note=note),
            article_id=str(article_id), revision_id=revision_id)
        return run_id, output

    run_id, output = ask("")
    retried = False
    if output.quote.strip() and not _accepted(output.quote, ctx["english"]):
        logger.info("voice_quote_retried", extra={"article_id": article_id, "revision_id": revision_id,
                                                  "run_id": run_id})
        retried = True
        rejected = output.quote.strip()
        run_id, output = ask(f"NOTE: {RETRY_NOTE} Rejected: {rejected!r}")

    quote = output.quote.strip()
    if quote and not _accepted(quote, ctx["english"]):
        # Not our sentence after one more try: the card shows no pull quote instead of a made-up one.
        logger.warning("voice_quote_dropped", extra={"article_id": article_id, "revision_id": revision_id,
                                                     "run_id": run_id, "retried": retried})
        quote = ""
    role = (output.author_role or "").strip() or None

    with db.conn() as c:
        c.execute("INSERT INTO article_extras (revision_id, kind, data, run_id) "
                  "VALUES (%s, %s, %s, %s) ON CONFLICT (revision_id, kind) DO NOTHING",
                  (revision_id, KIND, Jsonb({"quote": quote, "author_role": role}), run_id))
    if quote or role:
        queue.enqueue("publish", {"article_id": article_id},
                      key=f"publish:{article_id}:{revision_id}:{STAGE}", priority=60)
    logger.info("voice quote stored", extra={"article_id": article_id, "revision_id": revision_id,
                                             "quote": bool(quote), "role": bool(role), "retried": retried})
    return {"stored": True, "quote": bool(quote), "author_role": bool(role), "retried": retried,
            "run_id": run_id}
