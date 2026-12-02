"""Who is this? Short sourced intros for names in an article (D-030, revised by D-031, authors by D-033).

For each person, organization, podcast or product the summary named -- the bylined author first, since
D-033 wants an intro under every byline (up to ``[entities] max_per_article`` in total):

1. Names on ``[entities] well_known`` are marked well-known: never looked up, never underlined.
2. Otherwise we gather sources — the Wikipedia lead paragraph when a page exists (robots-allowed ``/wiki/`` pages)
   and the top results of a web search (the app's SearXNG instance) for the name, and for the name plus what the
   article says about it — and the ``entity_profile`` model judges, in the article's context, whether the sources
   are about the same entity (two different people can share a name), whether a reader gains anything from knowing
   this name at all (D-034 step 0: a pseudonymous interviewee or a name without a surname gets no card), whether US
   readers already know it ("household" → no underline), and writes a 1–3 sentence intro citing the sources it used.
   For a ``author``
   mention the context also says this person *wrote* the article for which source, so a namesake journalist or a
   researcher with the same name does not attach (D-033: never attach an intro to a byline by name alone).
3. A "yes" attaches the intro to an auto entity identified by its primary source URL, and underlines the name in
   the Chinese text and the English translation if annotate had not already. A person whose intro came from a
   Wikipedia page also gets a Commons photo when one is reusable (``cain.entities.photos``, D-033). Then the
   article is republished. Each answered name stores its ``profile_status``, so a refused lookup is not retried.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

from psycopg.types.json import Jsonb

from cain import db, ids
from cain.config import pipeline_config
from cain.entities import photos, websearch, wikipedia
from cain.glossary import annotator
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import EntityProfileOutput
from cain.prompts import load, render, wrap_untrusted
from cain.providers import router
from cain.publish import gate

logger = logging.getLogger(__name__)

PROFILE_KINDS = ("person", "organization", "model", "project")
# D-033: the byline is profiled before anybody the article only quotes, so an author intro survives the cap.
_ROLE_ORDER = {"author": 0, "quoted": 1, "subject": 2, "interviewer": 3, "mentioned": 4}


def _cfg() -> dict[str, Any]:
    return pipeline_config().get("entities", {}) or {}


def is_well_known(*names: str | None) -> bool:
    listed = {str(n).strip().casefold() for n in _cfg().get("well_known", []) or []}
    return any(n and n.strip().casefold() in listed for n in names)


def _mentions(revision_id: str, limit: int) -> list[dict[str, Any]]:
    with db.conn() as c:
        rows = c.execute("""
            SELECT ae.id, ae.surface, ae.name_en, ae.role, ae.context_note,
                   COALESCE(k.kind, CASE WHEN ae.role = 'author' THEN 'person' END) AS kind
            FROM article_entities ae
            LEFT JOIN LATERAL (SELECT kind FROM (
                SELECT item->>'kind' AS kind, 0 AS priority
                FROM summary_versions sv, jsonb_array_elements(COALESCE(sv.data->'entities', '[]'::jsonb)) item
                WHERE sv.revision_id = ae.revision_id AND item->>'surface' = ae.surface
                UNION ALL
                SELECT kind, 1 AS priority FROM annotation_occurrences
                WHERE revision_id = ae.revision_id AND surface IN (ae.surface, ae.name_en) AND valid
                ) candidates WHERE kind = ANY(%s) ORDER BY priority LIMIT 1) k ON true
            WHERE ae.revision_id = %s AND ae.entity_id IS NULL AND NOT ae.well_known
              AND ae.profile_status IS NULL  -- D-034: an answered name is not asked again
              AND COALESCE(k.kind, CASE WHEN ae.role = 'author' THEN 'person' END) = ANY(%s)
        """, (list(PROFILE_KINDS), revision_id, list(PROFILE_KINDS))).fetchall()
    mentions = [dict(r) for r in rows]
    # Listed household names are marked on every mention (cheap, no lookup), before the per-article cap.
    listed = [m for m in mentions if is_well_known(m["surface"], m.get("name_en"))]
    if listed:
        with db.conn() as c:
            c.execute("UPDATE article_entities SET well_known = true WHERE id = ANY(%s)", ([m["id"] for m in listed],))
    rest = [m for m in mentions if m not in listed]
    rest.sort(key=lambda m: (m["role"] != "author", m["kind"] != "person", _ROLE_ORDER.get(m["role"], 9), m["id"]))
    return listed + rest[:limit]


_SENTENCE_SPLIT = re.compile(r"(?<=[。！？；…\n])")


def _surrounding(revision_id: str, surface: str) -> str | None:
    """The article's own sentence around the name (D-034 step 0).

    What a name *is* rarely shows in the name itself: it shows in the words beside it — "化名",
    "speaks under a pseudonym", a bare given name with no surname. The profile model needs that
    sentence to decide whether a reader gains anything from a card, and annotate stored it as the
    mention's context note when the model gave one.
    """
    if not surface:
        return None
    with db.conn() as c:
        rows = c.execute(
            "SELECT text FROM source_segments WHERE revision_id = %s ORDER BY ordinal ASC",
            (revision_id,),
        ).fetchall()
    for row in rows:
        text = row["text"] or ""
        if surface not in text:
            continue
        for sentence in _SENTENCE_SPLIT.split(text):
            if surface in sentence.strip():
                return sentence.strip()[:400]
        return text.strip()[:400]
    return None


def _sources(mention: dict[str, Any], title: str) -> tuple[wikipedia.Page | None, list[websearch.Result]]:
    page = wikipedia.lookup(mention["surface"], mention.get("name_en"))
    name = f"{mention['surface']} {mention['name_en']}" if mention.get("name_en") and \
        mention["name_en"] != mention["surface"] else mention["surface"]
    # The name alone finds the famous namesake; the name with the article's own context finds the right one.
    context = (mention.get("context_note") or title or "")[:80]
    results: list[websearch.Result] = []
    for query in (name, f"{mention['surface']} {context}"):
        for r in websearch.search(query):
            if r.url not in {x.url for x in results} and (not page or r.url != page.url):
                results.append(r)
    limit = int(_cfg().get("search_results", 6))
    return page, results[:limit + 2]


def _sources_block(page: wikipedia.Page | None, results: list[websearch.Result]) -> str:
    lines = []
    if page:
        lines.append(f"[w] Wikipedia: {page.title} — {page.url}\n{page.extract}")
    for i, r in enumerate(results, start=1):
        lines.append(f"[r{i}] {r.title} — {r.url}\n{r.snippet}")
    return "\n\n".join(lines)


def _cited(output: EntityProfileOutput, page: wikipedia.Page | None,
           results: list[websearch.Result]) -> list[dict[str, str]]:
    by_id: dict[str, dict[str, str]] = {}
    if page:
        by_id["w"] = {"title": f"Wikipedia: {page.title}", "url": page.url}
    for i, r in enumerate(results, start=1):
        by_id[f"r{i}"] = {"title": r.title, "url": r.url}
    cited: list[dict[str, str]] = []
    for sid in output.source_ids:
        src = by_id.get(str(sid).strip().strip("[]").lower())
        if src and src not in cited:
            cited.append(src)
    if not cited:  # the model did not say: credit Wikipedia, else the top result
        cited = [by_id["w"]] if "w" in by_id else ([by_id["r1"]] if "r1" in by_id else [])
    return cited[:3]


def _underline(revision_id: str, article_id: str, mention: dict[str, Any], entity_id: str,
               name_en: str | None) -> int:
    """Underline the name in the Chinese text and the English translation where annotate did not."""
    from cain.pipeline import annotate  # local import: keeps the stage modules' import order free

    kind = mention["kind"] if mention["kind"] in ("person", "organization") else "organization"
    decision = gate.evaluate(None, article_id)
    with db.conn() as c:
        texts = annotator.segment_texts(revision_id, conn=c)
        translation = annotate._translation_row(c, decision.translation_id)
        existing = [dict(r) for r in c.execute(
            "SELECT artifact_type, segment_id, start_cp, end_cp FROM annotation_occurrences "
            "WHERE revision_id = %s AND valid", (revision_id,)).fetchall()]
        # The translation may spell the name differently from the model ("Lin Fali" vs "Fa-Li Lin"): try every
        # spelling; _reading_names skips any span already underlined.
        base = {"surface": mention["surface"], "kind": kind, "entity_id": entity_id,
                "context_note": mention.get("context_note")}
        spellings = list(dict.fromkeys(x for x in (name_en, mention.get("name_en"),
                                                   annotate.pinyin_person_name(base)) if x))
        rows = annotate._reading_names(
            revision_id, [{**base, "name_en": s} for s in spellings] or [base], texts, translation, existing)
        return annotate._insert_occurrences(c, rows, None)


@register("profile_entities")
def handle(job: queue.Job) -> dict:
    payload = job.payload or {}
    article_id, revision_id = payload.get("article_id"), payload.get("revision_id")
    if not article_id or not revision_id:
        raise PermanentError("profile_entities needs article_id and revision_id")
    with db.conn() as c:
        art = c.execute("SELECT a.original_title, s.name AS source_name FROM articles a "
                        "JOIN sources s ON s.id = a.source_id WHERE a.id = %s", (article_id,)).fetchone()
    title = (art or {}).get("original_title") or ""
    source_name = (art or {}).get("source_name") or ""
    attached = well_known = photos_fetched = skipped_notable = 0
    for mention in _mentions(str(revision_id), int(_cfg().get("max_per_article", 8))):
        if is_well_known(mention["surface"], mention.get("name_en")):
            well_known += 1  # already marked in _mentions
            continue
        page, results = _sources(mention, title)
        if not page and not results:
            continue
        prompt = load("entity_profile")
        about = {k: mention.get(k) for k in ("surface", "name_en", "kind", "role", "context_note")}
        about["article_title"] = title
        # D-034: the words around the name are what expose a pseudonym or a surname-less mention.
        about["context_sentence"] = mention.get("context_note") or _surrounding(str(revision_id), mention["surface"])
        if mention["role"] == "author":
            # D-033: the byline is the writer, not a person the article quotes — said out loud, because the
            # name alone would just as happily find a namesake.
            about["relationship"] = (f"this person WROTE this article for {source_name}"
                                     if source_name else "this person WROTE this article")
        user = render(prompt, mention=wrap_untrusted(str(article_id), json.dumps(about, ensure_ascii=False)),
                      sources=wrap_untrusted(str(article_id), _sources_block(page, results)))
        run_id, output, result = run_model(
            stage="profile_entities", role="entity_profile", schema=EntityProfileOutput, prompt=prompt, user=user,
            article_id=article_id, revision_id=revision_id)
        if output.familiarity == "household":
            with db.conn() as c:
                c.execute("UPDATE article_entities SET well_known = true, profile_status = 'well_known' "
                          "WHERE id = %s", (mention["id"],))
            well_known += 1
            continue
        if output.notable != "yes":
            # D-034 (owner): a pseudonymous interviewee or a name without a surname gets no bio and no
            # underline. The answer is stored, so the next run does not ask about them again.
            with db.conn() as c:
                c.execute("UPDATE article_entities SET profile_status = 'not_notable' WHERE id = %s",
                          (mention["id"],))
            skipped_notable += 1
            continue
        if output.same_entity != "yes" or not output.summary_en.strip():
            continue
        cited = _cited(output, page, results)
        if not cited:
            continue
        primary = cited[0]
        name_en = output.name_en or mention.get("name_en")
        background = {
            "text_en": output.summary_en.strip(), "source_title": primary["title"], "source_url": primary["url"],
            "source_lang": page.lang if page and primary["url"] == page.url else "web", "sources": cited,
            "retrieved_at": datetime.now(UTC).isoformat(),
            "summarized_by": result.resolved_model or result.requested_model, "run_id": run_id,
        }
        kind = mention["kind"] if mention["kind"] in ("person", "organization") else "organization"
        with db.conn() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (primary["url"],))
            entity = c.execute("SELECT id FROM entities WHERE profile->'background'->>'source_url' = %s",
                               (primary["url"],)).fetchone()
            entity_id = entity["id"] if entity else ids.new_id("ent")
            if entity:
                c.execute("UPDATE entities SET profile = jsonb_set(profile, '{background}', %s), updated_at = now() "
                          "WHERE id = %s AND status = 'auto'", (Jsonb(background), entity_id))
            else:
                c.execute("INSERT INTO entities (id, kind, name_zh, name_en, profile, status) "
                          "VALUES (%s, %s, %s, %s, %s, 'auto')",
                          (entity_id, kind, mention["surface"], name_en, Jsonb({"background": background})))
            c.execute("UPDATE article_entities SET entity_id = %s, name_en = COALESCE(name_en, %s) "
                      "WHERE id = %s AND entity_id IS NULL", (entity_id, name_en, mention["id"]))
            # Every spelling the article layers may use: as written, the summary's English, the model's English,
            # and annotate's pinyin guess for Chinese person names ("Lin Fali" vs the model's "Fa-Li Lin").
            from cain.pipeline.annotate import pinyin_person_name

            spellings = sorted({x for x in (mention["surface"], mention.get("name_en"), name_en,
                                            pinyin_person_name(mention)) if x})
            c.execute("UPDATE annotation_occurrences SET entity_id = %s WHERE revision_id = %s AND entity_id IS NULL "
                      "AND kind IN ('person', 'organization') AND surface = ANY(%s)",
                      (entity_id, revision_id, spellings))
        _underline(str(revision_id), str(article_id), mention, entity_id, name_en)
        attached += 1
        if kind == "person" and background["source_lang"] in ("zh", "en"):
            # D-033: a person we just sourced from Wikipedia may have a reusable Commons photo. Best effort:
            # a refused licence, a robots change or a dead image host must never fail or delay this job.
            try:
                photo = photos.fetch_photo(entity_id)
            except Exception as exc:  # noqa: BLE001 - photos is an extra, not a requirement of this job
                logger.warning("photo fetch failed", extra={"entity_id": entity_id, "error": str(exc)})
            else:
                photos_fetched += photo.get("decision") == "stored"
    if attached or well_known:
        tag = payload.get("republish_tag") or "profile_entities"
        queue.enqueue("publish", {"article_id": article_id},
                      key=f"publish:{article_id}:{revision_id}:{tag}", priority=60)
    logger.info("entities profiled", extra={"article_id": article_id, "attached": attached,
                                            "well_known": well_known, "photos": photos_fetched,
                                            "not_notable": skipped_notable,
                                            "model": router.model_id_for("entity_profile")})
    return {"attached": attached, "well_known": well_known, "photos": photos_fetched,
            "not_notable": skipped_notable}
