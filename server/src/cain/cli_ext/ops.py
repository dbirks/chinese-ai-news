"""Ops CLI groups (ADM-02..06 for agents): thin ``typer`` wrappers over :mod:`cain.admin.service`.

These reach the database directly (no HTTP, no login): a trusted operator shell is already the
privilege boundary. Every command takes ``--json`` (default human) and records actions under the
``cli`` actor, so the audit trail distinguishes a hand-run command from an admin-UI click.

Existing top-level groups from ``cain/cli.py`` (``sources``, ``jobs``, ``glossary``) are extended in
place — ``_load_cli_ext`` runs after those sub-Typers are created and registered, and Typer only
materialises its click tree at invocation time, so ``.command()`` here still lands under them.
"""
from __future__ import annotations

import json
from typing import Any

import typer

from cain.admin import service
from cain.admin.service import AdminError

ACTOR = "cli"

_articles_app = typer.Typer(no_args_is_help=True, help="Inspect articles (admin view).")
_article_app = typer.Typer(no_args_is_help=True, help="Editorial actions on one article.")
_trends_app = typer.Typer(no_args_is_help=True, help="Trends.")


def _emit(data: Any, as_json: bool, human_lines: list[str]) -> None:
    if as_json:
        typer.echo(json.dumps(data, indent=2, default=str, sort_keys=True))
    else:
        for line in human_lines:
            typer.echo(line)


def _fail(message: str) -> None:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


def _human_source(src: dict[str, Any]) -> str:
    health = "ok"
    if (src.get("consecutive_errors") or 0) > 0:
        health = f"error×{src['consecutive_errors']}"
    return (f"{src['id']:28} {src['adapter']:9} {'on ' if src['enabled'] else 'off'} "
            f"rights={src['rights_mode']:12} {health}  {src['name']}")


def register(app: typer.Typer) -> None:
    """Attach ops subcommands to the root ``cain`` app and its existing source/job/glossary groups."""
    from cain import cli as cain_cli

    _extend_sources(cain_cli.sources_app)
    _extend_jobs(cain_cli.jobs_app)
    _extend_glossary(cain_cli.glossary_app)

    app.add_typer(_articles_app, name="articles")
    app.add_typer(_article_app, name="article")
    app.add_typer(_trends_app, name="trends")

    _register_articles(_articles_app)
    _register_article(_article_app)
    _register_trends(_trends_app)
    _register_budget(app)


# ─────────────── sources ───────────────

def _extend_sources(sources_app: typer.Typer) -> None:
    @sources_app.command("list")
    def sources_list(as_json: bool = typer.Option(False, "--json")) -> None:
        """List every source with health and its last 5 polls."""
        data = service.list_sources()
        lines = [_human_source(s) for s in data["sources"]] or ["(no sources)"]
        _emit(data, as_json, lines)

    @sources_app.command("show")
    def sources_show(source_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
        """Show one source with its recent polls."""
        try:
            matches = [s for s in service.list_sources()["sources"] if s["id"] == source_id]
        except AdminError as exc:
            _fail(exc.message)
            return
        if not matches:
            _fail(f"source {source_id} not found")
        src = matches[0]
        lines = [_human_source(src)]
        for p in src.get("recent_polls", []):
            lines.append(f"  poll {p['started_at']} {p['outcome']} "
                         f"disc={p['discovered']} new={p['new_items']}")
        _emit(src, as_json, lines)

    @sources_app.command("enable")
    def sources_enable(source_id: str, reason: str = typer.Option(..., "--reason"),
                       as_json: bool = typer.Option(False, "--json")) -> None:
        try:
            data = service.enable_source(source_id, actor=ACTOR, reason=reason)
        except AdminError as exc:
            _fail(exc.message)
            return
        _emit(data, as_json, [f"enabled {source_id}"])

    @sources_app.command("disable")
    def sources_disable(source_id: str, reason: str = typer.Option(..., "--reason"),
                        as_json: bool = typer.Option(False, "--json")) -> None:
        try:
            data = service.disable_source(source_id, actor=ACTOR, reason=reason)
        except AdminError as exc:
            _fail(exc.message)
            return
        _emit(data, as_json, [f"disabled {source_id}"])

    @sources_app.command("poll")
    def sources_poll(source_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
        """Enqueue a high-priority poll for this source now."""
        try:
            data = service.poll_source_now(source_id, actor=ACTOR)
        except AdminError as exc:
            _fail(exc.message)
            return
        _emit(data, as_json, [f"queued poll_source job {data['job_id']} for {source_id}"])

    @sources_app.command("add")
    def sources_add(file: str = typer.Option(..., "--file", help="sources.yaml to sync"),
                    as_json: bool = typer.Option(False, "--json")) -> None:
        """Upsert the registry from a sources.yaml file."""
        from cain.sources.registry import sync_from_yaml

        try:
            result = sync_from_yaml(file)
        except Exception as exc:  # noqa: BLE001 - surface a config error to the operator
            _fail(f"{type(exc).__name__}: {exc}")
            return
        data = result if isinstance(result, dict) else {"result": result}
        _emit(data, as_json, [f"{k}: {v}" for k, v in sorted(data.items())])

    @sources_app.command("check")
    def sources_check(source_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
        """Run a source's connector ONCE without writing articles — item count, newest, samples."""
        from cain.config import settings

        try:
            data = service.check_source(source_id, allow_private=bool(settings().fetch_allow_private))
        except AdminError as exc:
            _fail(exc.message)
            return
        lines = [
            (f"{source_id}: {'ok' if data['ok'] else 'FAILED'} "
            f"({data.get('adapter')}) items={data['item_count']} newest={data['newest']}"),
        ]
        if data.get("error"):
            lines.append(f"  error: {data['error']}")
        for title in data["titles"]:
            lines.append(f"  - {title}")
        _emit(data, as_json, lines)


# ─────────────── jobs ───────────────

def _extend_jobs(jobs_app: typer.Typer) -> None:
    @jobs_app.command("list")
    def jobs_list(state: str | None = typer.Option(None, "--state"),
                  kind: str | None = typer.Option(None, "--kind"),
                  as_json: bool = typer.Option(False, "--json")) -> None:
        data = service.jobs_overview(state=state, kind=kind)
        lines = [f"{j['id']:>6} {j['state']:9} {j['kind']:20} {j['idempotency_key']}"
                 for j in data["jobs"]] or ["(no jobs)"]
        _emit(data, as_json, lines)

    @jobs_app.command("retry")
    def jobs_retry(job_id: int, reason: str = typer.Option(..., "--reason"),
                   as_json: bool = typer.Option(False, "--json")) -> None:
        data = service.retry_job(job_id, reason=reason, actor=ACTOR)
        _emit(data, as_json, [f"retried job {job_id}: {data['retried']}"])

    @jobs_app.command("cancel")
    def jobs_cancel(job_id: int, reason: str = typer.Option(..., "--reason"),
                    as_json: bool = typer.Option(False, "--json")) -> None:
        data = service.cancel_job(job_id, reason=reason, actor=ACTOR)
        _emit(data, as_json, [f"cancelled job {job_id}: {data['cancelled']}"])


# ─────────────── glossary ───────────────

def _extend_glossary(glossary_app: typer.Typer) -> None:
    @glossary_app.command("feature")
    def glossary_feature(day: str, entry: str,
                         reason: str = typer.Option("manual CLI feature", "--reason"),
                         as_json: bool = typer.Option(False, "--json")) -> None:
        """Pin a day's featured word to a specific glossary entry."""
        try:
            data = service.feature_word(day, entry, reason=reason, actor=ACTOR)
        except AdminError as exc:
            _fail(exc.message)
            return
        entry_doc = data.get("entry") or {}
        _emit(data, as_json,
              [f"featured {entry_doc.get('simplified', entry)} on {data.get('day')}"])


# ─────────────── articles (plural: read) ───────────────

def _register_articles(articles_app: typer.Typer) -> None:
    @articles_app.command("list")
    def articles_list(status: str | None = typer.Option(None, "--status"),
                      source: str | None = typer.Option(None, "--source"),
                      cursor: str | None = typer.Option(None, "--cursor"),
                      limit: int = typer.Option(25, "--limit"),
                      as_json: bool = typer.Option(False, "--json")) -> None:
        """List articles with their pipeline status."""
        try:
            data = service.list_articles(status=status, source=source, cursor=cursor, limit=limit)
        except AdminError as exc:
            _fail(exc.message)
            return
        lines = [f"{a['id']:26} {a['status']:16} {a['source_id']:20} {a['original_title'][:50]}"
                 for a in data["items"]] or ["(no articles)"]
        if data["next_cursor"]:
            lines.append(f"next --cursor {data['next_cursor']}")
        _emit(data, as_json, lines)

    @articles_app.command("show")
    def articles_show(article_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
        """Full admin detail for one article (revisions, runs, reviews, snapshots…)."""
        try:
            data = service.get_article_detail(article_id)
        except AdminError as exc:
            _fail(exc.message)
            return
        art = data["article"]
        lines = [
            f"{art['id']} [{art['status']}] {art.get('original_title')}",
            f"  source={art.get('source_id')} url={art.get('canonical_url')}",
            (f"  revisions={len(data['revisions'])} summaries={len(data['summaries'])} "
            f"translations={len(data['translations'])} runs={len(data['runs'])} "
            f"snapshots={len(data['snapshots'])}"),
        ]
        _emit(data, as_json, lines)


# ─────────────── article (singular: write) ───────────────

def _register_article(article_app: typer.Typer) -> None:
    @article_app.command("withdraw")
    def article_withdraw(article_id: str, reason: str = typer.Option(..., "--reason"),
                         as_json: bool = typer.Option(False, "--json")) -> None:
        try:
            data = service.withdraw_article(article_id, reason=reason, actor=ACTOR)
        except AdminError as exc:
            _fail(exc.message)
            return
        _emit(data, as_json, [f"withdrew {article_id}"])

    @article_app.command("reprocess")
    def article_reprocess(article_id: str, stage: str = typer.Option(..., "--stage"),
                          reason: str = typer.Option("manual CLI reprocess", "--reason"),
                          as_json: bool = typer.Option(False, "--json")) -> None:
        try:
            data = service.reprocess_article(article_id, stage=stage, reason=reason, actor=ACTOR)
        except AdminError as exc:
            _fail(exc.message)
            return
        _emit(data, as_json, [f"requeued {stage} for {article_id} (job {data['job_id']})"])

    @article_app.command("publish")
    def article_publish(article_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
        """Run the publication gate now (still enforces rights and review)."""
        data = service.publish_article(article_id, actor=ACTOR)
        _emit(data, as_json, [(f"publish: {data.get('published')} mode={data.get('mode')} "
                              f"reason={data.get('reason')}")])


# ─────────────── trends ───────────────

def _register_trends(trends_app: typer.Typer) -> None:
    @trends_app.command("recompute")
    def trends_recompute(as_json: bool = typer.Option(False, "--json")) -> None:
        """Recompute a trend snapshot now."""
        data = service.recompute_trends()
        _emit(data, as_json,
              [f"snapshot {data['snapshot_id']} status={data['status']} items={data['items']}"])


# ─────────────── budget ───────────────

def _register_budget(app: typer.Typer) -> None:
    @app.command("budget")
    def budget(days: int = typer.Option(14, "--days"),
               as_json: bool = typer.Option(False, "--json")) -> None:
        """Token budget usage by day/stage/model from the ledger."""
        data = service.budget_usage(days=days)
        lines = [f"daily_limit={data['daily_limit']}"]
        for day in data["by_day"]:
            lines.append(f"{day['day']}: used={day['tokens_used']}")
        _emit(data, as_json, lines or [f"daily_limit={data['daily_limit']} (no usage)"])
