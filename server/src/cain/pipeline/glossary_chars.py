"""One word, character by character (D-033; ARCHITECTURE §8.1).

A reader who can sound out pinyin but not the characters wants more than a dictionary gloss: what does
each *character* of 大模型 mean, and where else will they meet 模? That is one model call per glossary
entry, cached in ``glossary_extras`` (kind ``characters``) with its run, and served by
``GET /api/glossary/{id}`` as ``characters`` (``made_by`` included, PROV-01).

The answer is only trusted when it is really about this word: the characters, written in the order the
model gave them, must spell the entry's simplified form, and the per-character pinyin must be the
entry's own pinyin read syllable by syllable, tone-insensitive (:func:`pinyin_matches`). A breakdown
that fails either test is a normal outcome, not a failure: nothing is stored, ``glossary_chars_mismatch``
is logged, and the idempotency key means the same prompt version is not asked again.

Payload ``{entry_id}``. Only approved entries of 2–8 characters are worth a breakdown (a single
character has nothing to combine, Latin/digits inside the form have no pinyin to check).
"""
from __future__ import annotations

import itertools
import json
import re
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, log
from cain.glossary import lookup
from cain.glossary import pinyin as pinyin_utils
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import GlossaryCharsOutput
from cain.prompts import load, render, wrap_untrusted
from cain.providers import router

logger = log.get("pipeline.glossary_chars")

STAGE = "glossary_chars"
KIND = "characters"
#: a reader nicety on a page that already works, so it waits behind the pipeline's own stages
PRIORITY = 30
MIN_CHARS = 2
#: schemas.py caps the list at 8 items; longer forms are a phrase, not a word to take apart
MAX_CHARS = 8
#: the schema allows 3 example words; the design shows two
MAX_WORDS = 2

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_SYLLABLE_SPLIT = re.compile(r"[\s'ʼ]+")


def breakdown_candidate(simplified: str | None) -> bool:
    """Is this form worth asking about? Every character has to be a hanzi we can sound out."""
    text = (simplified or "").strip()
    return MIN_CHARS <= len(text) <= MAX_CHARS and all(_CJK.match(ch) for ch in text)


def stored(c: Any, entry_id: str) -> bool:
    """Does this entry already have a breakdown? (Also what stops a second enqueue.)"""
    return c.execute("SELECT 1 FROM glossary_extras WHERE entry_id = %s AND kind = %s",
                     (entry_id, KIND)).fetchone() is not None


def missing_entry_ids(c: Any, *, limit: int | None = None) -> list[dict[str, Any]]:
    """Approved entries with no breakdown yet and a form we can take apart, oldest first."""
    rows = c.execute(
        """
        SELECT e.id, e.simplified, e.traditional, e.pinyin
          FROM glossary_entries e
          LEFT JOIN glossary_extras x ON x.entry_id = e.id AND x.kind = %s
         WHERE e.status = 'approved' AND x.entry_id IS NULL
           AND char_length(e.simplified) BETWEEN %s AND %s
         ORDER BY char_length(e.simplified) ASC, e.simplified ASC, e.id ASC
        """,
        (KIND, MIN_CHARS, MAX_CHARS),
    ).fetchall()
    out = [dict(r) for r in rows if breakdown_candidate(r["simplified"])]
    return out[:limit] if limit is not None else out


def _key(entry_id: str, prompt_id: str) -> str:
    return f"{STAGE}:{entry_id}:{router.config_hash(STAGE, prompt_id)}"


def enqueue_if_missing(entry_id: str) -> int | None:
    """Queue the breakdown for one entry (§8.1): approved, breakable, nothing stored yet."""
    with db.conn() as c:
        row = c.execute("SELECT simplified, status FROM glossary_entries WHERE id = %s", (entry_id,)).fetchone()
        if row is None or row["status"] != "approved" or not breakdown_candidate(row["simplified"]):
            return None
        if stored(c, entry_id):
            return None
        prompt = load(STAGE)
    return queue.enqueue(STAGE, {"entry_id": entry_id}, key=_key(entry_id, prompt.id),
                         resource=router.resource_for(STAGE), priority=PRIORITY)


def enqueue_missing(*, limit: int | None = None) -> list[dict[str, Any]]:
    """Queue the breakdown for every entry that lacks one (`cain glossary chars --missing`)."""
    with db.conn() as c:
        prompt = load(STAGE)
        wanted = missing_entry_ids(c, limit=limit)
    enqueued: list[dict[str, Any]] = []
    for row in wanted:
        job_id = queue.enqueue(STAGE, {"entry_id": row["id"]}, key=_key(row["id"], prompt.id),
                               resource=router.resource_for(STAGE), priority=PRIORITY)
        enqueued.append({"entry_id": row["id"], "simplified": row["simplified"], "job_id": job_id})
    return enqueued


def _entry_block(c: Any, entry_id: str) -> dict[str, Any]:
    """What the model may read about the entry: the word, its pinyin, its senses."""
    row = c.execute(
        "SELECT simplified, traditional, pinyin, category, status FROM glossary_entries WHERE id = %s",
        (entry_id,)).fetchone()
    if row is None:
        raise PermanentError(f"glossary entry {entry_id} no longer exists")
    senses = c.execute("SELECT english, note FROM glossary_senses WHERE entry_id = %s ORDER BY ordinal ASC",
                       (entry_id,)).fetchall()
    return {
        "simplified": row["simplified"],
        "traditional": row["traditional"],
        "pinyin": row["pinyin"],
        "senses": [{"english": s["english"], "note": s["note"]} for s in senses],
    }


def _syllables(pinyin: str | None) -> list[str]:
    """The entry's pinyin as toneless syllables: 'qiǎ bózi' → ['qia', 'bozi'] (word-grouped, as stored)."""
    return [s for s in (pinyin_utils.plain(t) for t in _SYLLABLE_SPLIT.split((pinyin or "").strip())) if s]


def pinyin_matches(entry_pinyin: str | None, char_pinyins: list[str]) -> bool:
    """Do the answer's per-character readings add up to the entry's own pinyin?

    Tone-insensitive, because the question is whether the model read *this* word, not whether it
    remembered every tone mark. Two checks, since the entry stores pinyin word-grouped ('dà móxíng')
    while the answer is one syllable per character:

    1. the syllables, concatenated without tones, spell the entry's pinyin — so a wrong or swapped
       reading anywhere fails;
    2. every syllable boundary of the entry's pinyin is also a boundary in the answer — so 'pí'+'nglùn'
       (letters right, split wrong) fails too.
    """
    expected = _syllables(entry_pinyin)
    given: list[str] = []
    for reading in char_pinyins:
        parts = _syllables(reading)
        given.append(parts[0] if len(parts) == 1 else "")  # one character, one syllable
    if not expected or any(not g for g in given):
        return False
    if "".join(given) != "".join(expected):
        return False
    return set(itertools.accumulate(len(e) for e in expected)) <= set(itertools.accumulate(len(g) for g in given))


def _clean_words(words: list[Any]) -> list[dict[str, str]]:
    """At most MAX_WORDS example words, each as the schema stores it ({zh, en})."""
    out: list[dict[str, str]] = []
    for word in words[:MAX_WORDS]:
        zh = str(word.zh or "").strip()
        en = str(word.en or "").strip()
        if zh and en:
            out.append({"zh": zh, "en": en})
    return out


def _data(output: GlossaryCharsOutput, simplified: str) -> dict[str, Any]:
    """The stored shape `cain.glossary.lookup.characters` reads (migration 0004)."""
    return {
        "characters": [
            {"char": item.char, "pinyin": item.pinyin.strip(), "english": item.english.strip(),
             "words": _clean_words(item.words)}
            for item in output.characters
        ],
        "note": (output.note or "").strip() or None,
        "simplified": simplified,  # what the breakdown was checked against, for the honest reader below
    }


@register(STAGE)
def handle(job: queue.Job) -> dict[str, Any]:
    payload = job.payload or {}
    entry_id = payload.get("entry_id")
    if not entry_id:
        raise PermanentError("glossary_chars needs entry_id")
    entry_id = str(entry_id)
    with db.conn() as c:
        row = c.execute("SELECT simplified, status FROM glossary_entries WHERE id = %s", (entry_id,)).fetchone()
        if row is None:
            raise PermanentError(f"glossary entry {entry_id} no longer exists")
        if row["status"] != "approved":
            return {"skipped": f"status is {row['status']}", "entry_id": entry_id}
        if not breakdown_candidate(row["simplified"]):
            # Nothing to take apart (one character, or letters/digits with no pinyin to check against).
            logger.info("glossary_chars_skipped", extra={"entry_id": entry_id, "reason": "not_a_candidate",
                                                        "simplified": row["simplified"]})
            return {"skipped": "not_a_candidate", "entry_id": entry_id}
        if stored(c, entry_id):
            return {"skipped": "already", "entry_id": entry_id}
        entry = _entry_block(c, entry_id)

    simplified = entry["simplified"]
    prompt = load(STAGE)
    user = render(prompt, entry=wrap_untrusted(entry_id, json.dumps(entry, ensure_ascii=False)))
    run_id, output, result = run_model(
        stage=STAGE, role=STAGE, schema=GlossaryCharsOutput, prompt=prompt, user=user,
        input_artifact_ids=[entry_id], initiator="scheduler")

    chars = [item.char for item in output.characters]
    reason = None
    if "".join(chars) != simplified:
        reason = "chars_mismatch"
    elif not pinyin_matches(entry["pinyin"], [item.pinyin for item in output.characters]):
        reason = "pinyin_mismatch"
    if reason:
        # Not this word, or not these readings: the entry shows no breakdown rather than a wrong one.
        logger.warning("glossary_chars_mismatch", extra={"entry_id": entry_id, "reason": reason, "run_id": run_id,
                                                         "chars": chars,
                                                         "model": result.resolved_model or result.requested_model})
        return {"stored": False, "reason": reason, "run_id": run_id}

    with db.conn() as c:
        c.execute("INSERT INTO glossary_extras (entry_id, kind, data, run_id) "
                  "VALUES (%s, %s, %s, %s) ON CONFLICT (entry_id, kind) DO NOTHING",
                  (entry_id, KIND, Jsonb(_data(output, simplified)), run_id))
    lookup.invalidate_cache()
    logger.info("glossary chars stored", extra={"entry_id": entry_id, "characters": len(chars), "run_id": run_id,
                                                "model": result.resolved_model or result.requested_model})
    return {"stored": True, "characters": len(chars), "run_id": run_id}
