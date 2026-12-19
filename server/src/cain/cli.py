"""`cain` ops CLI (docs/ARCHITECTURE.md §1). Every command supports --json.

Subcommand groups added by later tasks: put a module in `cain/cli_ext/` exposing
`register(app: typer.Typer)`; it is imported and called automatically at the bottom of this file.
"""
from __future__ import annotations

import json
import os
import signal
import socket
import sys
import threading
from typing import Any

import typer

app = typer.Typer(no_args_is_help=True, help="Chinese AI News operations CLI.")
db_app = typer.Typer(no_args_is_help=True, help="Database maintenance.")
sources_app = typer.Typer(no_args_is_help=True, help="Source registry.")
glossary_app = typer.Typer(no_args_is_help=True, help="Glossary.")
jobs_app = typer.Typer(no_args_is_help=True, help="Job queue.")
config_app = typer.Typer(no_args_is_help=True, help="Configuration.")
app.add_typer(db_app, name="db")
app.add_typer(sources_app, name="sources")
app.add_typer(glossary_app, name="glossary")
app.add_typer(jobs_app, name="jobs")
app.add_typer(config_app, name="config")

# Owner decisions: flash + inkling (2026-11-28); the 27B added as the reviewer (2026-12-01, D-035).
ALLOWED_MODEL_IDS = frozenset({
    "david-birks/qwen3-8-flash-next",
    "david-birks/inkling-2-mini",
    "david-birks/qwen3-8-27b",
    # 2026-12-19 (owner): the live replacements once the three above went offline.
    "david-birks/qwen4-35b-a3b",
    "david-birks/nemochonk-nano",
    "david-birks/mistral-5-nano-95b-a7b",  # same model renamed on the Collective 2026-12-19
})


def _emit(data: Any, as_json: bool, human_lines: list[str]) -> None:
    if as_json:
        typer.echo(json.dumps(data, indent=2, default=str, sort_keys=True))
    else:
        for line in human_lines:
            typer.echo(line)


def _kv_lines(data: dict) -> list[str]:
    return [f"{k}: {v}" for k, v in sorted(data.items())]


# ─────────────── api / worker ───────────────

@app.command()
def api(host: str = typer.Option("0.0.0.0", "--host"),
        port: int = typer.Option(8000, "--port"),
        as_json: bool = typer.Option(False, "--json")) -> None:
    """Run the public API (uvicorn)."""
    import uvicorn

    from cain.config import apply_api_db_defaults
    apply_api_db_defaults()  # fail-fast DB limits for the public process only (worker keeps patient ones)

    from cain.api.app import create_app

    _emit({"command": "api", "host": host, "port": port}, as_json,
          [f"serving API on http://{host}:{port}"])
    uvicorn.run(create_app(), host=host, port=port)


def _worker_limits() -> dict[str, int]:
    """Concurrency buckets built from currently queued/running resources + pipeline.toml."""
    from cain import db
    from cain.config import pipeline_config

    conc = pipeline_config().get("concurrency", {}) or {}
    per_host = int(conc.get("per_host", 1))
    fetch_total = int(conc.get("fetch_total", 4))
    limits: dict[str, int] = {}
    with db.conn() as c:
        rows = c.execute(
            "SELECT DISTINCT resource FROM jobs WHERE state IN ('queued','running')"
        ).fetchall()
    for r in rows:
        res = r["resource"]
        if not res:
            continue
        if res.startswith("host:"):
            limits[res] = per_host
        elif res == "fetch":
            limits[res] = fetch_total
        elif res.startswith("model:"):
            limits[res] = int(conc.get(res, 1))
    return limits


def _dispatcher_loop(stop: threading.Event) -> None:
    import inspect

    try:
        from cain.jobs.scheduler import run_dispatcher  # parallel task
    except ImportError:
        sys.stderr.write("cain worker: cain.jobs.scheduler unavailable; dispatcher disabled\n")
        while not stop.is_set():
            stop.wait(5)
        return
    params = inspect.signature(run_dispatcher).parameters
    if "stop_event" in params:
        run_dispatcher(stop_event=stop)
    else:
        run_dispatcher()


def _wait_for_schema(timeout_s: float = 600) -> None:
    """Block until the database is reachable and `cain bootstrap` has applied the schema.

    In Kubernetes the API pod's init container migrates; the worker may start first.
    """
    import time

    import psycopg

    from cain.config import settings

    deadline = time.monotonic() + timeout_s
    while True:
        try:
            with psycopg.connect(settings().database_url, connect_timeout=5) as c:
                if c.execute("SELECT to_regclass('public.jobs')").fetchone()[0] is not None:
                    return
        except psycopg.Error:
            pass
        if time.monotonic() > deadline:
            raise SystemExit("cain worker: database schema not ready (run `cain bootstrap`)")
        sys.stderr.write("cain worker: waiting for database schema...\n")
        time.sleep(5)


@app.command()
def worker(threads: int = typer.Option(0, "--threads", help="0 = pipeline.toml worker_threads"),
           as_json: bool = typer.Option(False, "--json")) -> None:
    """Run the job worker (dispatcher thread + N runner threads)."""
    from cain.config import pipeline_config, settings
    from cain.jobs.runner import run_forever

    try:
        from cain.pipeline.registry import load_all  # parallel task registers stage handlers
        load_all()
    except ImportError:
        sys.stderr.write("cain worker: cain.pipeline.registry unavailable; no stage handlers loaded\n")

    _wait_for_schema()
    if settings().llm_provider == "fake":
        # Offline demo (README quick start): content-aware fake outputs, so real feeds flow end to end.
        from cain.providers import fake_generators
        fake_generators.install()
    if threads <= 0:
        threads = int((pipeline_config().get("concurrency", {}) or {}).get("worker_threads", 4))
    worker_id = settings().worker_id or f"{socket.gethostname()}-{os.getpid()}"

    stop = threading.Event()

    def _handle_signal(signum, frame):
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):  # not main thread / unsupported
            pass

    threading.Thread(target=_dispatcher_loop, args=(stop,), daemon=True,
                     name="cain-dispatcher").start()
    _emit({"command": "worker", "worker_id": worker_id, "threads": threads}, as_json,
          [f"worker {worker_id} starting with {threads} thread(s)"])
    run_forever(worker_id, threads=threads, limits_fn=_worker_limits, stop_event=stop)


# ─────────────── db / sources / glossary / jobs ───────────────

@db_app.command("migrate")
def db_migrate(as_json: bool = typer.Option(False, "--json")) -> None:
    """Apply pending SQL migrations."""
    from cain import db

    applied = db.migrate()
    _emit({"applied": applied}, as_json,
          [f"applied {len(applied)} migration(s)" if applied else "database already up to date"]
          + [f"  + {name}" for name in applied])


@sources_app.command("sync")
def sources_sync(as_json: bool = typer.Option(False, "--json")) -> None:
    """Upsert the sources table from config/sources.yaml."""
    from cain.sources.registry import sync_from_yaml  # parallel task

    result = sync_from_yaml()
    data = result if isinstance(result, dict) else {"result": result}
    _emit(data, as_json, _kv_lines(data))


@glossary_app.command("seed")
def glossary_seed(as_json: bool = typer.Option(False, "--json")) -> None:
    """Load config/glossary.yaml seed terms."""
    from cain.glossary.seed import load_seed

    result = load_seed()
    data = result if isinstance(result, dict) else {"result": result}
    _emit(data, as_json, _kv_lines(data))


@jobs_app.command("stats")
def jobs_stats(as_json: bool = typer.Option(False, "--json")) -> None:
    """Queue counters (counts by kind/state, oldest queued age) plus the enrichment backlog alarm."""
    from cain.jobs.queue import stats

    data = stats()
    backlog: dict[str, Any] = {}
    try:
        from cain.pipeline import freshness

        fresh = freshness.check()
        backlog = {k: fresh[k] for k in ("backlogged", "backlog_jobs", "backlog_oldest_h",
                                        "backlog_by_kind", "backlog_alert_hours")}
    except Exception as exc:  # noqa: BLE001 - stats must still print queue counters
        backlog = {"error": str(exc)}
    data["backlog"] = backlog
    human = {k: json.dumps(v, default=str) for k, v in data.items()}
    human["backlogged"] = "YES - stories are waiting" if backlog.get("backlogged") else "no"
    _emit(data, as_json, _kv_lines(human))


# ─────────────── config / bootstrap ───────────────

@config_app.command("check")
def config_check(as_json: bool = typer.Option(False, "--json")) -> None:
    """Validate config/pipeline.toml roles/models and print the effective config."""
    from cain.config import pipeline_config

    cfg = pipeline_config()
    models: dict[str, str] = cfg.get("models", {}) or {}
    roles: dict[str, str] = cfg.get("roles", {}) or {}
    errors: list[str] = []
    for role, alias in sorted(roles.items()):
        if alias not in models:
            errors.append(f"role '{role}' references unknown model alias '{alias}'")
    for alias, model_id in sorted(models.items()):
        if model_id not in ALLOWED_MODEL_IDS:
            errors.append(f"model alias '{alias}' = '{model_id}' is not an allowed model id")
    effective = {
        "models": models,
        "roles": roles,
        "concurrency": cfg.get("concurrency", {}),
        "schedule": cfg.get("schedule", {}),
        "sections": cfg.get("sections", {}),
        "errors": errors,
        "ok": not errors,
    }
    human = ["models:"] + _kv_lines(models) + ["roles:"] + _kv_lines(roles)
    if errors:
        human += ["errors:"] + [f"  ! {e}" for e in errors]
    else:
        human.append("config ok")
    _emit(effective, as_json, human)
    if errors:
        raise typer.Exit(code=1)


@app.command()
def bootstrap(as_json: bool = typer.Option(False, "--json")) -> None:
    """First-run setup: db migrate + sources sync + glossary seed."""
    from cain import db

    results: dict[str, Any] = {}
    results["migrations"] = db.migrate()
    try:
        from cain.sources.registry import sync_from_yaml
        results["sources"] = sync_from_yaml()
    except ImportError:
        results["sources"] = "skipped (cain.sources.registry unavailable)"
    try:
        from cain.glossary.seed import load_seed
        results["glossary"] = load_seed()
    except ImportError:
        results["glossary"] = "skipped (cain.glossary.seed unavailable)"
    _emit(results, as_json, _kv_lines({k: json.dumps(v, default=str) for k, v in results.items()}))


# ─────────────── extension hook ───────────────

def _load_cli_ext() -> None:
    """Import every module in cain.cli_ext and call its register(app), if present."""
    import importlib
    import pkgutil

    try:
        import cain.cli_ext as ext_pkg
    except ImportError:
        return
    for mod_info in pkgutil.iter_modules(list(ext_pkg.__path__)):
        try:
            mod = importlib.import_module(f"cain.cli_ext.{mod_info.name}")
        except Exception as exc:  # noqa: BLE001 - a broken extension must not brick the CLI
            sys.stderr.write(f"cain cli_ext: failed to import {mod_info.name}: {exc}\n")
            continue
        register = getattr(mod, "register", None)
        if callable(register):
            try:
                register(app)
            except Exception as exc:  # noqa: BLE001 - keep the CLI usable
                sys.stderr.write(f"cain cli_ext: register({mod_info.name}) failed: {exc}\n")


_load_cli_ext()


if __name__ == "__main__":
    app()
