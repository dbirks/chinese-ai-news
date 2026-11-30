"""Attach sourced Wikipedia backgrounds only after a positive identity judgment."""
from __future__ import annotations

import json
from datetime import UTC, datetime

from psycopg.types.json import Jsonb

from cain import db, ids
from cain.config import pipeline_config
from cain.entities import wikipedia
from cain.jobs import queue
from cain.jobs.runner import PermanentError, register
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import EntityProfileOutput
from cain.prompts import load, render, wrap_untrusted
from cain.providers import router


@register("profile_entities")
def handle(job: queue.Job) -> dict:
    article_id = (job.payload or {}).get("article_id")
    revision_id = (job.payload or {}).get("revision_id")
    if not article_id or not revision_id:
        raise PermanentError("profile_entities needs article_id and revision_id")
    limit = int(pipeline_config().get("entities", {}).get("max_per_article", 6))
    with db.conn() as c:
        mentions = c.execute("""
            SELECT ae.id, ae.surface, ae.name_en, ae.context_note, a.kind
            FROM article_entities ae
            JOIN LATERAL (SELECT kind FROM (
                SELECT item->>'kind' AS kind, 0 AS priority
                FROM summary_versions sv, jsonb_array_elements(COALESCE(sv.data->'entities', '[]'::jsonb)) item
                WHERE sv.revision_id=ae.revision_id AND item->>'surface'=ae.surface
                UNION ALL
                SELECT kind, 1 AS priority FROM annotation_occurrences
                WHERE revision_id=ae.revision_id AND surface IN (ae.surface, ae.name_en) AND valid
                ) candidates WHERE kind IN ('person','organization') ORDER BY priority LIMIT 1) a ON true
            WHERE ae.revision_id=%s AND ae.entity_id IS NULL ORDER BY ae.id LIMIT %s
        """, (revision_id, limit)).fetchall()
    attached = 0
    for mention in mentions:
        page = wikipedia.lookup(mention["surface"], mention["name_en"])
        if not page:
            continue
        prompt = load("entity_profile")
        user = render(prompt, mention=wrap_untrusted(str(article_id), json.dumps(dict(mention), ensure_ascii=False)),
                      page=wrap_untrusted(page.title, page.extract))
        run_id, output, _ = run_model(stage="profile_entities", role="entity_profile", schema=EntityProfileOutput,
                                      prompt=prompt, user=user, article_id=article_id, revision_id=revision_id)
        if output.same_entity != "yes" or not output.summary_en.strip():
            continue
        background = {"text_en": output.summary_en, "source_title": page.title, "source_url": page.url,
                      "source_lang": page.lang, "retrieved_at": datetime.now(UTC).isoformat(),
                      "summarized_by": router.model_id_for("entity_profile"), "run_id": run_id}
        with db.conn() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (page.url,))
            entity = c.execute("SELECT id FROM entities WHERE profile->'background'->>'source_url'=%s",
                               (page.url,)).fetchone()
            entity_id = entity["id"] if entity else ids.new_id("ent")
            if not entity:
                c.execute("INSERT INTO entities(id,kind,name_zh,name_en,profile,status) VALUES (%s,%s,%s,%s,%s,'auto')",
                          (entity_id, mention["kind"], mention["surface"], output.name_en or mention["name_en"],
                           Jsonb({"background": background})))
            c.execute("UPDATE article_entities SET entity_id=%s WHERE id=%s AND entity_id IS NULL",
                      (entity_id, mention["id"]))
            c.execute("UPDATE annotation_occurrences SET entity_id=%s WHERE revision_id=%s AND entity_id IS NULL "
                      "AND kind=%s AND surface IN (%s,%s)",
                      (entity_id, revision_id, mention["kind"], mention["surface"], mention["name_en"]))
        attached += 1
    if attached:
        queue.enqueue("publish", {"article_id": article_id}, key=f"publish:{article_id}:{revision_id}:profile_entities", priority=60)
    return {"attached": attached}
