"""``cain backup dump|restore`` (NFR-09, AC-28): portable, ``pg_dump``-free database backups.

Thin wrapper over :mod:`cain.admin.backup`, which documents the format. Both commands read the
database from ``CAIN_DATABASE_URL`` (or ``--database-url``) and print a summary with ``--json``.
A dump contains fetched source text and model output: keep the file private. ``restore`` refuses a
target that already holds data unless ``--force`` (which truncates and reloads), and never restores
``admin_sessions``, so nobody stays logged in across a restore.
"""
from __future__ import annotations

import json
from typing import Any

import typer

from cain.admin import backup
from cain.admin.backup import BackupError

ACTOR_NOTE = "actor: cli"


def _fail(message: str) -> None:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


def _emit(data: Any, as_json: bool, human_lines: list[str]) -> None:
    if as_json:
        typer.echo(json.dumps(data, indent=2, default=str, sort_keys=True))
    else:
        for line in human_lines:
            typer.echo(line)


def _summary_lines(data: dict, *, verb: str) -> list[str]:
    tables = data.get("tables") or {}
    rows = sum(int(n) for n in tables.values())
    lines = [(f"{verb} {data.get('path')}: {len(tables)} tables, {rows} rows,"
              f" {data.get('bytes')} bytes")]
    lines += [f"  {name}: {n}" for name, n in sorted(tables.items()) if n]
    if data.get("sequences_reset"):
        lines.append(f"  sequences reset: {len(data['sequences_reset'])}")
    lines.append(f"  {ACTOR_NOTE}")
    return lines


def register(app: typer.Typer) -> None:
    backup_app = typer.Typer(no_args_is_help=True,
                             help="Portable database backups (gzip'd COPY; no pg_dump needed).")

    @backup_app.command("dump")
    def dump_cmd(
        path: str = typer.Argument(..., help="Backup file to write (.gz)."),
        database_url: str = typer.Option("", "--database-url",
                                        help="Override CAIN_DATABASE_URL for this command."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Write a consistent snapshot of the whole database to one gzip'd file."""
        try:
            data = backup.dump(path, database_url=database_url or None)
        except BackupError as exc:
            _fail(str(exc))
            return
        _emit(data, as_json, _summary_lines(data, verb="backup"))

    @backup_app.command("restore")
    def restore_cmd(
        path: str = typer.Argument(..., help="Backup file written by 'cain backup dump'."),
        database_url: str = typer.Option("", "--database-url",
                                        help="Override CAIN_DATABASE_URL for this command."),
        force: bool = typer.Option(False, "--force",
                                  help="Target may already hold data: truncate the dumped tables first."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Load a backup into an empty database (migrates it first, then COPY in FK order)."""
        try:
            data = backup.restore(path, database_url=database_url or None, force=force)
        except BackupError as exc:
            _fail(str(exc))
            return
        _emit(data, as_json, _summary_lines(data, verb="restore"))

    app.add_typer(backup_app, name="backup")
