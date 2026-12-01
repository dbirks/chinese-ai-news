"""``annotate``: validated glossary occurrences + entity mentions (ANN-01..08, ENT-01..04, VOC-05/06).

Runs after summary review (and after translation when one exists), because what we may annotate is
exactly *what will be displayed* — the publish gate's decision names the summary and translation
version this article will ship, and an annotation anchored to any other text is dropped by the
publisher (ANN-02, §7.4). So the stage asks the gate first, then annotates those artifacts.

Flow:

1. ``[stages].annotate = false`` or no passing summary → nothing to annotate; the article is handed
   straight to ``publish`` (a link-only item is a normal outcome, PIPE-04).
2. Scan the Chinese segments for approved glossary forms (:mod:`cain.glossary.annotator`) and ask
   the *annotate* role's model to choose a few high-value terms/names and the sense that fits
   (AC-16). The model never supplies offsets — it picks entry ids; offsets come from our own scan.
3. Validate every pick: unknown entry, surface absent from the text, or a sense from another entry
   is dropped (ANN-07). Density follows ANN-08 (a small base, scaled by length, capped).
4. Anchor what survived in the English translation of the same segment (dictionary gloss search, no
   word-for-word guessing) and anchor people/organizations inside the TL;DR claims.
5. One transaction: invalidate this revision's previous occurrences (``valid = false``), insert the
   new set, record ``article_entities`` mentions (unresolved names included, with the article's own
   context note — AC-15). Re-running the stage is idempotent: the old set stays as history, the new
   set is the only valid one, and no duplicate valid rows appear.

Person context is never a biography: the note is whatever the article said about them, stored with
reduced confidence and flagged uncertain when the model was not sure (ENT-04, ANN-05). D-034 then
throws that hedge away: an uncertain pick, or a name with no note, anchors nothing at all — a word
the reader can tap must open a card with something in it (and the publish projection drops such
rows from documents that were stored before the rule).
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any

from cain import db, ids, log
from cain.config import pipeline_config, settings
from cain.entities import resolve as entity_resolve
from cain.glossary import annotator
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline import article_text
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import AnnotateOutput
from cain.prompts import load, render, wrap_untrusted
from cain.providers import router
from cain.publish import gate

logger = log.get("pipeline.annotate")

__all__ = ["handle"]

#: how many names a single article may get context cards for (ANN-01: a few, not every name)
MAX_NAME_CARDS = 6
NAME_KINDS = ("person", "organization")
# Names the profile stage looks up (D-031): podcasts/products arrive as "project"/"model" summary entities.
PROFILE_KINDS = ("person", "organization", "model", "project")


def _stage_cfg() -> dict[str, Any]:
    return pipeline_config().get("stages") or {}


def _enqueue_publish(article_id: str, revision_id: str, summary_id: str | None = None,
                     translation_id: str | None = None, tag: str | None = None) -> str:
    """Publish with whatever the article has; the gate decides the mode (PIPE-04/06). A `tag` (backfills)
    makes a fresh key so already-published articles are republished with the new annotations."""
    key = f"publish:{article_id}:{revision_id}:{summary_id or ''}:{translation_id or ''}"
    if tag:
        key += f":{tag}"
    queue.enqueue("publish", {"article_id": article_id}, key=key, priority=60)
    return key


def _translation_row(conn: Any, translation_id: str | None) -> dict[str, Any] | None:
    if not translation_id:
        return None
    row = conn.execute(
        "SELECT id, version, segments FROM translation_versions WHERE id = %s", (translation_id,)
    ).fetchone()
    return dict(row) if row else None


def _name_targets(mentions: list[dict[str, Any]], picks_by_surface: dict[str, dict[str, Any]],
                  revision_id: str) -> list[dict[str, Any]]:
    """Summary-layer targets: the names we recorded, with the English spelling the summary may use."""
    targets: list[dict[str, Any]] = []
    for mention in mentions:
        kind = str(mention.get("kind") or "")
        if kind not in NAME_KINDS or len(targets) >= MAX_NAME_CARDS:
            continue
        surface = str(mention.get("surface") or "")
        pick = picks_by_surface.get(surface) or {}
        # A resolved profile may legitimately use another spelling (English name, alias); the
        # model's own surface for that same name is the last resort. Both are exact-match only.
        surfaces = [surface, mention.get("name_en"),
                    *[s for s in (mention.get("extra_surfaces") or []) if s != surface]]
        pick_surface = pick.get("surface")
        if isinstance(pick_surface, str) and pick_surface.strip() and pick_surface.strip() != surface:
            surfaces.append(pick_surface.strip())
        targets.append({
            "revision_id": revision_id,
            "surfaces": surfaces,
            "kind": kind,
            "entity_id": mention.get("entity_id"),
            "contextual_note": mention.get("context_note"),
            "uncertain": bool(mention.get("uncertain") or pick.get("uncertain")),
        })
    return targets


_HAN_NAME = re.compile(r"^[\u4e00-\u9fff]{2,4}$")


def pinyin_person_name(mention: dict[str, Any]) -> str | None:
    """English spelling guess for a Chinese person's name when the summary gave none (older summaries):
    surname + given name in toneless pinyin, e.g. 林發立 → "Lin Fali". Used only for exact matching in the
    English text, so a wrong guess simply matches nothing."""
    surface = str(mention.get("surface") or "")
    if mention.get("kind") != "person" or not _HAN_NAME.match(surface):
        return None
    from pypinyin import Style, lazy_pinyin

    syllables = lazy_pinyin(surface, style=Style.NORMAL)
    if len(syllables) != len(surface):
        return None
    return f"{syllables[0].capitalize()} {''.join(syllables[1:]).capitalize()}"


def _reading_names(revision_id: str, mentions: list[dict[str, Any]], texts: dict[str, str],
                   translation: dict[str, Any] | None,
                   existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    targets = [m for m in mentions if m.get("kind") in NAME_KINDS][:MAX_NAME_CARDS]
    layers = [("source_segment", revision_id, texts)]
    if translation:
        layers.append(("translation", str(translation["id"]), {
            stored_id: text for stored_id, text in annotator._source_index(translation).values() if text
        }))
    for artifact_type, artifact_id, segments in layers:
        for mention in targets:
            name = (mention.get("surface") if artifact_type == "source_segment"
                    else mention.get("name_en") or pinyin_person_name(mention))
            if not isinstance(name, str) or not name:
                continue
            pattern = re.escape(name)
            if artifact_type == "translation":
                pattern = rf"(?<!\w){pattern}(?!\w)"
            for segment_id, text in segments.items():
                match = re.search(pattern, text)
                if not match:
                    continue
                if any(r["artifact_type"] == artifact_type and r["segment_id"] == segment_id
                       and match.start() < r["end_cp"] and match.end() > r["start_cp"]
                       for r in [*existing, *rows]):
                    continue
                row = annotator.occurrence(
                    revision_id=revision_id, artifact_type=artifact_type, artifact_id=artifact_id,
                    segment_id=segment_id, text=text, start=match.start(), end=match.end(),
                    surface=name, kind=mention["kind"], entity_id=mention.get("entity_id"),
                    contextual_note=mention.get("context_note"),
                    uncertain=bool(mention.get("uncertain")),
                )
                if row:
                    rows.append(row)
    return rows


def _useful_picks(picks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """D-034: a pick must offer the reader something, or it is dropped before anything is stored.

    The annotate prompt asks for certainty and a note; the code does not trust that (ANN-07): a
    hedged pick (``uncertain``) or a person/organization without a contextual note would open a card
    that says "no context is available", which is worse than no underline at all. A glossary pick
    may go without a note when it carries a sense — the dictionary card is the content there.
    """
    out: list[dict[str, Any]] = []
    for pick in picks:
        if pick.get("uncertain"):
            continue
        note = pick.get("contextual_note")
        has_note = isinstance(note, str) and note.strip()
        if not has_note and not (pick.get("glossary_entry_id") and pick.get("sense_id")):
            continue
        out.append(pick)
    return out


def _picks_by_surface(picks: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for pick in picks or []:
        data = pick if isinstance(pick, dict) else pick.model_dump()
        surface = data.get("surface")
        if isinstance(surface, str) and surface.strip():
            out.setdefault(surface.strip(), data)
    return out


def _insert_occurrences(conn: Any, rows: list[dict[str, Any]], run_id: str | None) -> int:
    for row in rows:
        conn.execute(
            """
            INSERT INTO annotation_occurrences (id, revision_id, artifact_type, artifact_id, segment_id,
                                                start_cp, end_cp, surface, surface_hash, kind,
                                                glossary_entry_id, sense_id, entity_id, contextual_note,
                                                uncertain, learning_only, run_id, valid)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
            """,
            (ids.new_id("ann"), row["revision_id"], row["artifact_type"], row["artifact_id"],
             row["segment_id"], row["start_cp"], row["end_cp"], row["surface"], row["surface_hash"],
             row["kind"], row.get("glossary_entry_id"), row.get("sense_id"), row.get("entity_id"),
             row.get("contextual_note"), row.get("uncertain", False), row.get("learning_only", False),
             run_id),
        )
    return len(rows)


@register("annotate")
def handle(job: queue.Job) -> dict[str, Any]:
    payload = job.payload or {}
    revision_id = payload.get("revision_id")
    if not revision_id:
        raise PermanentError("annotate payload needs revision_id")

    ctx = article_text.load_revision(str(revision_id))
    article_id = str(payload.get("article_id") or ctx["article"]["id"])

    cfg = _stage_cfg()
    if not cfg.get("annotate", True):
        _enqueue_publish(article_id, str(revision_id))
        logger.info("annotate disabled", extra={"article_id": article_id, "revision_id": revision_id})
        return {"skipped": "annotate_disabled", "publish_enqueued": True}

    # Annotate exactly the artifacts the gate would display (ANN-02/§7.4); no passing summary means
    # there is no reader-facing text of ours to annotate — publish as-is.
    decision = gate.evaluate(None, article_id)
    summary_id = decision.summary_id
    if not summary_id:
        _enqueue_publish(article_id, str(revision_id))
        return {"skipped": decision.reason or "no passing summary", "publish_enqueued": True}
    if not decision.publishable and decision.code == gate.REASON_SPAM:
        # Cost hygiene (PIPE-07): a screened-out item is never enriched, editors still see it.
        _enqueue_publish(article_id, str(revision_id))
        return {"skipped": gate.REASON_SPAM, "publish_enqueued": True}

    with db.conn() as c:
        summary = c.execute("SELECT data FROM summary_versions WHERE id = %s", (summary_id,)).fetchone()
        cands = annotator.candidates(str(revision_id), conn=c)
        info = annotator.entry_info([x["entry_id"] for x in cands], conn=c)
        texts = annotator.segment_texts(str(revision_id), conn=c)
        translation = _translation_row(c, decision.translation_id)
    data = dict((summary or {}).get("data") or {})
    claims = [cl for cl in (data.get("tldr") or []) if isinstance(cl, dict)]

    chars = sum(len(t) for t in texts.values())
    # ANN-08 density: length-scaled by default, with an optional hard override in [stages].
    base = int(cfg.get("annotate_max_base", annotator.DEFAULT_MAX_NORMAL))
    max_normal = int(cfg.get("annotate_max", annotator.density_cap(chars, base=base)))
    max_learning = int(cfg.get("annotate_learning_max", annotator.DEFAULT_MAX_LEARNING))

    prompt = load("annotate")
    tldr_block = "\n".join(
        f"- {cl.get('text')}"
        + (f" ({cl['speaker']})" if isinstance(cl.get("speaker"), str) and cl.get("speaker") else "")
        for cl in claims
    ) or "(no TL;DR bullets)"
    entities_block = "\n".join(
        f"- {e.get('surface')} [{e.get('kind')}] — {e.get('role')}"
        for e in (data.get("entities") or []) if isinstance(e, dict) and e.get("surface")
    ) or "(none)"
    user = render(
        prompt,
        tldr=wrap_untrusted(article_id, tldr_block),
        terms=annotator.terms_prompt(cands, info) or "(no candidate terms found in the text)",
        entities=wrap_untrusted(article_id, entities_block),
        max_annotations=max_normal,
        max_learning=max_learning,
    )
    # The system prompt carries the same two tunables; fill them without touching the file's hash
    # (PROV-01 must keep recording the prompt version that actually ran).
    system = (prompt.system.replace("{max_annotations}", str(max_normal))
              .replace("{max_learning}", str(max_learning)))
    prompt = dataclasses.replace(prompt, system=system)

    artifacts = [summary_id] + ([translation["id"]] if translation else [])
    model_id = router.model_id_for("annotate")
    if not cands and not claims:
        out = AnnotateOutput()
        run_id = None
    else:
        run_id, out, _result = run_model(
            stage="annotate", role="annotate", schema=AnnotateOutput, prompt=prompt, user=user,
            article_id=article_id, revision_id=str(revision_id), input_artifact_ids=artifacts,
        )
    picks = [p.model_dump() for p in out.picks]
    # D-034: an uncertain or empty-note pick would open an empty card, so nothing is anchored from it
    # (the mention itself still records what the article said — AC-15 is about the data, not the underline).
    useful_picks = _useful_picks(picks)
    learning_ids = [str(i) for i in out.learning_term_ids if i]

    glossary_rows = annotator.select(
        cands, useful_picks, max_normal, info=info, texts=texts, learning_ids=learning_ids,
        max_learning=max_learning,
    )
    translation_rows = annotator.translation_layer(
        [r for r in glossary_rows if not r["learning_only"]], translation, info
    )
    picks_by_surface = _picks_by_surface(useful_picks)

    with db.conn() as c:
        mentions = entity_resolve.record_mentions(
            c, str(revision_id), data.get("entities") or [], picks
        )
        # D-034: a name the model hedged about is never underlined, only stored.
        name_mentions = [m for m in mentions if not m.get("uncertain")]
        summary_rows = annotator.summary_layer(
            str(summary_id), claims, _name_targets(name_mentions, picks_by_surface, str(revision_id))
        )
        reading_rows = _reading_names(str(revision_id), name_mentions, texts, translation,
                                      [*glossary_rows, *translation_rows])
        # Idempotent re-run: yesterday's spans become history, never a second valid set.
        invalidated = c.execute(
            "UPDATE annotation_occurrences SET valid = FALSE WHERE revision_id = %s AND valid",
            (str(revision_id),),
        ).rowcount
        inserted = _insert_occurrences(c, [*glossary_rows, *translation_rows, *summary_rows, *reading_rows], run_id)

    if settings().entity_profiles and any(m.get("kind") in PROFILE_KINDS and not m.get("entity_id") for m in mentions):
        tag = payload.get("republish_tag")
        queue.enqueue("profile_entities", {"article_id": article_id, "revision_id": str(revision_id),
                                           **({"republish_tag": tag} if tag else {})},
                      key=f"profile_entities:{revision_id}" + (f":{tag}" if tag else ""),
                      resource=router.resource_for("entity_profile"), priority=40)

    publish_key = _enqueue_publish(article_id, str(revision_id), summary_id,
                                   decision.translation_id if translation else None,
                                   tag=payload.get("republish_tag"))
    normal = [r for r in glossary_rows if not r["learning_only"]]
    logger.info("annotations stored", extra={
        "article_id": article_id, "revision_id": revision_id, "summary_id": summary_id,
        "model": model_id, "candidates": len(cands), "normal": len(normal),
        "learning": len(glossary_rows) - len(normal), "translation": len(translation_rows),
        "summary": len(summary_rows), "mentions": len(mentions), "invalidated": invalidated,
    })
    return {
        "summary_id": summary_id,
        "translation_id": (translation or {}).get("id"),
        "annotations": inserted,
        "annotations_normal": len(normal),
        "annotations_learning": len(glossary_rows) - len(normal),
        "annotations_translation": len(translation_rows),
        "annotations_summary": len(summary_rows),
        "mentions": len(mentions),
        "invalidated": int(invalidated or 0),
        "run_id": run_id,
        "publish_key": publish_key,
    }
