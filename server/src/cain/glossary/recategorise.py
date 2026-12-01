"""Move the glossary onto the four reader shelves — once (D-033; ARCHITECTURE §8.1).

The seed dictionary shelves words the way a linguist would (``technical``/``vocab``/``cultural``/``idiom``);
the design asks for the four shelves a reader actually browses: **technical** (how models and computing
work), **industry** (companies, markets, business), **policy** (government, regulation, geopolitics) and
**culture** (work life, society, slang). One model call per entry does the move, and the old value is
kept in ``category_legacy`` so the pass can be undone by an operator.

This is an *operator command*, not a queue stage: ``cain glossary recategorise`` runs synchronously
through :func:`cain.pipeline.runs.run_model` (so every call is recorded with its model and prompt,
PROV-01, and the token budget still applies), prints a before/after table, and writes nothing under
``--dry-run``. Entries already on one of the four shelves are left alone, which makes the command
resumable after a budget pause or an outage; old category values stay readable everywhere else
(``cain.glossary.annotator`` still maps them, and ``category_legacy`` keeps the original for the admin UI).
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from cain import db, log
from cain.jobs.runner import BudgetPaused, PermanentError, Throttled, TransientError
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import GlossaryCategoryOutput
from cain.prompts import load, render, wrap_untrusted
from cain.providers import router

logger = log.get("glossary.recategorise")

STAGE = "glossary_recategorise"
ROLE = "glossary_category"
#: the four reader-facing shelves (design D-033); anything else is still to be placed
TARGET_CATEGORIES = ("technical", "industry", "policy", "culture")
INITIATOR = "cli"

_STOP_REASONS = (BudgetPaused, Throttled, TransientError)


def needs_category(category: str | None) -> bool:
    """Is this entry still on an old shelf? (Values outside the four are pending.)"""
    return (category or "").strip() not in TARGET_CATEGORIES


def pending(*, limit: int | None = None) -> list[dict[str, Any]]:
    """Approved entries whose category is not one of the four, in a stable order (shortest form first)."""
    with db.conn() as c:
        rows = c.execute(
            """
            SELECT e.id, e.simplified, e.traditional, e.pinyin, e.category, e.category_legacy
              FROM glossary_entries e
             WHERE e.status = 'approved'
             ORDER BY char_length(e.simplified) ASC, e.simplified ASC, e.id ASC
            """
        ).fetchall()
    out = [dict(r) for r in rows if needs_category(r["category"])]
    return out[:limit] if limit is not None else out


def _entry_block(row: dict[str, Any]) -> str:
    """What the model may read: the word and its senses, nothing invented."""
    with db.conn() as c:
        senses = c.execute("SELECT english, note FROM glossary_senses WHERE entry_id = %s ORDER BY ordinal ASC",
                           (row["id"],)).fetchall()
    return json.dumps({"simplified": row["simplified"], "traditional": row["traditional"],
                       "pinyin": row["pinyin"],
                       "senses": [{"english": s["english"], "note": s["note"]} for s in senses]},
                      ensure_ascii=False)


def classify(row: dict[str, Any]) -> tuple[str, str, str]:
    """Ask `glossary_category` for one entry: ``(category, run_id, model)``."""
    prompt = load(ROLE)
    run_id, output, result = run_model(
        stage=STAGE, role=ROLE, schema=GlossaryCategoryOutput, prompt=prompt,
        user=render(prompt, entry=wrap_untrusted(row["id"], _entry_block(row))),
        input_artifact_ids=[row["id"]], initiator=INITIATOR)
    return output.category, run_id, result.resolved_model or result.requested_model


def apply_category(entry_id: str, category: str) -> None:
    """Set the new shelf and keep the old one — but only the first time it is moved."""
    with db.conn() as c:
        c.execute("UPDATE glossary_entries SET category = %s, category_legacy = COALESCE(category_legacy, category), "
                  "version = version + 1, updated_at = now() WHERE id = %s", (category, entry_id))


def recategorise(*, dry_run: bool = False, limit: int | None = None,
                 progress: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Shelve every pending approved entry; ``--dry-run`` asks the model but writes nothing.

    Returns ``{dry_run, checked, changed, items, failures, stopped}`` — ``items`` are the before/after
    rows for the table, ``stopped`` says why a pass ended early (budget or provider) so the operator can
    rerun it later instead of believing the glossary is finished.
    """
    todo = pending(limit=limit)
    items: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    stopped: str | None = None
    changed = 0
    for row in todo:
        try:
            category, run_id, model = classify(row)
        except PermanentError as exc:  # one entry that will not classify cannot stop the rest
            failures.append({"entry_id": row["id"], "simplified": row["simplified"],
                             "before": row["category"], "error": str(exc)})
            logger.warning("recategorise_failed", extra={"entry_id": row["id"], "error": str(exc)})
            continue
        except _STOP_REASONS as exc:
            stopped = type(exc).__name__
            logger.warning("recategorise_stopped", extra={"entry_id": row["id"], "reason": stopped,
                                                          "error": str(exc)})
            break
        item = {"entry_id": row["id"], "simplified": row["simplified"], "before": row["category"],
                "after": category, "run_id": run_id, "made_by": model,
                "legacy": row["category_legacy"] or row["category"]}
        if not dry_run:
            apply_category(row["id"], category)
            changed += 1
        items.append(item)
        if progress:
            progress(item)
    result: dict[str, Any] = {"dry_run": dry_run, "checked": len(items), "changed": changed,
                              "items": items, "failures": failures}
    if stopped:
        result["stopped"] = stopped
        result["remaining"] = len(pending())  # resumable: rerun the command once the reason is gone
    logger.info("glossary recategorised", extra={"checked": len(items), "changed": changed,
                                                 "dry_run": dry_run, "stopped": stopped,
                                                 "model": router.model_id_for(ROLE)})
    return result
