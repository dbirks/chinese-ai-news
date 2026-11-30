"""`cain worker` with CAIN_LLM_PROVIDER=fake installs the content-aware fake generators (README offline demo).

Without them the fake provider auto-fills ScreenOutput with null scores and every real item is skipped.
"""
from __future__ import annotations

from typer.testing import CliRunner

from cain import cli, config
from cain.jobs import runner
from cain.pipeline.schemas import ScreenOutput
from cain.providers import fake_generators, router


def test_worker_installs_fake_generators(clean_db, monkeypatch):
    monkeypatch.setenv("CAIN_LLM_PROVIDER", "fake")
    config.settings.cache_clear()
    fake_generators.uninstall()
    monkeypatch.setattr(runner, "run_forever", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_wait_for_schema", lambda: None)
    monkeypatch.setattr(cli, "_dispatcher_loop", lambda stop: None)  # no background thread leaking into later tests
    try:
        result = CliRunner().invoke(cli.app, ["worker", "--threads", "1"])
        assert result.exit_code == 0, result.output
        assert ScreenOutput.__name__ in router.fake_provider().generators
    finally:
        fake_generators.uninstall()
        config.settings.cache_clear()
