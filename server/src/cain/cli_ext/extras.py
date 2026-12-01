"""`cain extras backfill`: the D-033 extras for stories that went out before their stages existed.

`title_words` (the glossed Chinese headline, stage `title_gloss`) and `voice_quote` (the Voices pull
quote) are normally produced one revision at a time by the publisher; this queues the same jobs for
everything published in a window that has no stored extra yet. Each stage skips on its own if the row
appeared in the meantime, so running it twice costs nothing. Costs one model call per headline, plus
one per Voices story with a full translation.
"""
from __future__ import annotations

import json

import typer

from cain import db

#: extras kind → the stage that fills it (see cain.pipeline.title_gloss / voice_quote)
KINDS = {"title_words": "title_gloss", "voice_quote": "voice_quote"}


def backfill(days: int = typer.Option(..., min=1, help="look back over publications this many days"),
             kind: str = typer.Option("", "--kind", help=f"one of {'|'.join(KINDS)} (default: both)"),
             as_json: bool = typer.Option(False, "--json")) -> None:
    """Queue title glosses / pull quotes for published articles that lack them."""
    if kind and kind not in KINDS:
        typer.secho(f"error: unknown kind {kind!r} (choose {'|'.join(KINDS)})",
                    fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)

    from cain.pipeline import title_gloss, voice_quote  # local import: keeps CLI start-up cheap

    stages = {"title_words": title_gloss, "voice_quote": voice_quote}
    wanted = [kind] if kind else list(KINDS)

    with db.conn() as c:
        rows = c.execute("""
            SELECT a.id AS article_id, s.revision_id
              FROM articles a JOIN publication_snapshots s ON s.id = a.current_snapshot_id
             WHERE a.status = 'published' AND s.withdrawn_at IS NULL
               AND s.published_at >= now() - (%s * interval '1 day')
             ORDER BY s.published_at DESC""", (days,)).fetchall()

    counts = {k: 0 for k in wanted}
    for row in rows:
        for key in wanted:
            if stages[key].enqueue_if_missing(str(row["article_id"]), str(row["revision_id"])) is not None:
                counts[key] += 1

    total = sum(counts.values())
    detail = ", ".join(f"{counts[k]} {KINDS[k]}" for k in wanted)
    typer.echo(json.dumps({"enqueued": total, "by_kind": counts, "articles": len(rows)}) if as_json
               else f"Enqueued {total} job(s) ({detail}) for {len(rows)} published articles.")


def register(app: typer.Typer) -> None:
    from cain.cli_ext.ops import _extras_app  # the group ops.py registers next to `cain entities`

    _extras_app.command("backfill")(backfill)
