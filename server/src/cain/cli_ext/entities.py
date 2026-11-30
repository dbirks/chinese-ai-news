"""`cain entities backfill`: give recently published articles name underlines and Wikipedia backgrounds (D-030).

Re-runs annotate for each article's current revision (a fresh idempotency key, so it runs once per backfill tag);
annotate then enqueues profile_entities and a republish. Costs one annotate call per article plus one
entity_profile call per name that has a Wikipedia page.
"""
import json

import typer

from cain import db
from cain.cli_ext.ops import _entities_app
from cain.jobs import queue
from cain.providers.router import resource_for


def backfill(days: int = typer.Option(..., min=1), tag: str = typer.Option("d030", help="idempotency tag"),
             as_json: bool = typer.Option(False, "--json")) -> None:
    with db.conn() as c:
        rows = c.execute(
            """SELECT a.id AS article_id, s.revision_id
                 FROM articles a JOIN publication_snapshots s ON s.id = a.current_snapshot_id
                WHERE a.status = 'published' AND s.withdrawn_at IS NULL
                  AND s.published_at >= now() - (%s * interval '1 day')""", (days,)).fetchall()
    count = 0
    for row in rows:
        job = queue.enqueue("annotate", {"article_id": row["article_id"], "revision_id": row["revision_id"],
                                        "republish_tag": f"backfill-{tag}"},
                            key=f"annotate:{row['article_id']}:{row['revision_id']}:backfill-{tag}",
                            resource=resource_for("annotate"), priority=40)
        count += job is not None
    typer.echo(json.dumps({"enqueued": count, "articles": len(rows)}) if as_json
               else f"Enqueued {count} annotate jobs for {len(rows)} articles.")


def register(app: typer.Typer) -> None:
    _entities_app.command("backfill")(backfill)
