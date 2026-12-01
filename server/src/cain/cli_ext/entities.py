"""`cain entities backfill` / `cain entities photos` — name underlines, intros and Commons photos (D-030..D-033).

``backfill`` re-runs annotate for each article's current revision (a fresh idempotency key, so it runs once per
backfill tag); annotate then enqueues profile_entities and a republish. Costs one annotate call per article plus one
entity_profile call per name that has a Wikipedia page.

``photos --missing`` walks the people we have sourced from Wikipedia but hold no picture of, and stores a
photo for each one whose Commons file page states a reusable licence (D-033). No model calls; network reads only.
"""
import json

import typer

from cain import db
from cain.cli_ext.ops import _entities_app
from cain.jobs import queue
from cain.providers.router import resource_for


def backfill(days: int = typer.Option(..., min=1), tag: str = typer.Option("d030", help="idempotency tag"),
             reprofile: bool = typer.Option(False, help="D-031: drop these articles' automatic name profiles "
                                                        "and well-known marks first, so every name is looked "
                                                        "up again with the current prompt"),
             as_json: bool = typer.Option(False, "--json")) -> None:
    with db.conn() as c:
        rows = c.execute(
            """SELECT a.id AS article_id, s.revision_id
                 FROM articles a JOIN publication_snapshots s ON s.id = a.current_snapshot_id
                WHERE a.status = 'published' AND s.withdrawn_at IS NULL
                  AND s.published_at >= now() - (%s * interval '1 day')""", (days,)).fetchall()
        if reprofile and rows:
            revisions = [r["revision_id"] for r in rows]
            auto = "SELECT id FROM entities WHERE status = 'auto'"
            c.execute(f"UPDATE article_entities SET entity_id = NULL WHERE revision_id = ANY(%s) AND entity_id IN ({auto})",
                      (revisions,))
            c.execute("UPDATE article_entities SET well_known = false WHERE revision_id = ANY(%s)", (revisions,))
            c.execute(f"UPDATE annotation_occurrences SET entity_id = NULL WHERE revision_id = ANY(%s) "
                      f"AND entity_id IN ({auto})", (revisions,))
            c.execute("DELETE FROM entities e WHERE status = 'auto' "
                      "AND NOT EXISTS (SELECT 1 FROM article_entities ae WHERE ae.entity_id = e.id) "
                      "AND NOT EXISTS (SELECT 1 FROM annotation_occurrences o WHERE o.entity_id = e.id) "
                      # D-034: a stored Commons photo keeps its profile (the next lookup can link it again)
                      "AND NOT EXISTS (SELECT 1 FROM entity_photos p WHERE p.entity_id = e.id)")
    count = 0
    for row in rows:
        job = queue.enqueue("annotate", {"article_id": row["article_id"], "revision_id": row["revision_id"],
                                        "republish_tag": f"backfill-{tag}"},
                            key=f"annotate:{row['article_id']}:{row['revision_id']}:backfill-{tag}",
                            resource=resource_for("annotate"), priority=40)
        count += job is not None
    typer.echo(json.dumps({"enqueued": count, "articles": len(rows)}) if as_json
               else f"Enqueued {count} annotate jobs for {len(rows)} articles.")


def photos(entity_id: str = typer.Argument(None, help="One person; leave empty with --missing"),
           missing: bool = typer.Option(False, help="Every eligible person we have no photo for yet"),
           limit: int = typer.Option(20, min=1, max=500, help="How many to try with --missing"),
           as_json: bool = typer.Option(False, "--json")) -> None:
    """D-033: look for a reusable Commons photo for a person, or for everyone missing one."""
    from cain.entities import photos as photo_fetch

    if not missing and not entity_id:
        raise typer.BadParameter("give an entity id, or --missing to walk the people without a photo")
    ids = [entity_id] if entity_id else photo_fetch.missing_ids(limit)
    results = [photo_fetch.fetch_photo(eid) for eid in ids]
    stored = [r for r in results if r.get("decision") == "stored"]
    if as_json:
        typer.echo(json.dumps({"tried": len(results), "stored": len(stored), "results": results},
                              ensure_ascii=False, default=str))
        return
    for result in results:
        extra = f" ({result.get('license')})" if result.get("license") else \
            f" [{result.get('decision')}]" if result.get("decision") != "stored" else ""
        typer.echo(f"{result['entity_id']}: {result['decision']}{extra}")
    typer.echo(f"Stored {len(stored)} of {len(results)} looked up.")


def register(app: typer.Typer) -> None:
    _entities_app.command("backfill")(backfill)
    _entities_app.command("photos")(photos)
