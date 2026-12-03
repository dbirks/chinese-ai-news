"""P0 gap closures (RIGHTS-04, PIPE-07 monthly, PROV-04 rollback, ENT-01/ADM-05, NFR-04, SEC-02).

Each block tests behaviour docs/REQUIREMENTS.md previously listed under "Known gaps". Database,
fake model provider and a local ``http.server`` on ports 9700-9799 only (``fetch_allow_private`` is
a test-only switch) — nothing here reaches the internet. All served content is obviously synthetic
("Example Lab", sample text, dates in 2026).
"""
from __future__ import annotations

import copy
import http.server
import ipaddress
import json
import pathlib
import random
import socket
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from typer.testing import CliRunner

from cain import config, db
from cain.admin import entities, retention, rollback
from cain.admin.service import AdminError
from cain.config import pipeline_config
from cain.db import Jsonb
from cain.entities import resolve
from cain.ids import new_id
from cain.jobs import queue
from cain.pipeline import runs
from cain.prompts import load
from cain.providers import router

FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures"
ADMIN_TOKEN = "s3cr3t-admin-token"
ROBOTS_BODY = b"User-agent: *\nAllow: /\n"

pytestmark = pytest.mark.timeout(90)


# ───────────────────────────── shared fixtures ─────────────────────────────
@pytest.fixture(autouse=True)
def _clean(clean_db):
    from cain.admin import auth

    auth._FAILED.clear()
    yield
    auth._FAILED.clear()


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config.settings(), "admin_token", ADMIN_TOKEN)


@pytest.fixture
def client() -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app())


def login(client: TestClient) -> None:
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF"] = "1"  # writes need the CSRF header; set it once for convenience


# ───────────────────────────── seeding helpers ─────────────────────────────
def add_source(sid: str | None = None, *, rights_mode: str = "full") -> str:
    sid = sid or f"src_{new_id('x')[:8]}"
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, adapter_config, enabled, "
            "rights_mode, rights_basis) VALUES (%s, 'Example Lab', 'https://example.test', "
            "'independent_blog', 'rss', '{}'::jsonb, true, %s, 'owned_fixture')",
            (sid, rights_mode),
        )
    return sid


def add_article(source_id: str, *, url: str | None = None, feed_summary: str | None = None,
                status: str = "extracted", rev_rights: str | None = None,
                discovered_at: datetime | None = None, published_at: datetime | None = None,
                rev_age_days: int = 0,
                segments: tuple[str, ...] = ("Sample body text.",)) -> dict[str, str]:
    """An article plus its first revision (and the stored segments of that revision)."""
    art_id, rev_id = new_id("art"), new_id("rev")
    with db.conn() as c:
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, "
            "feed_summary, status, discovered_at, published_at, current_revision_id) "
            "VALUES (%s, %s, %s, %s, 'Sample story', %s, %s, %s, %s, %s)",
            (art_id, source_id, url or f"https://example.test/{art_id}", new_id("fp"), feed_summary,
             status, discovered_at or datetime.now(UTC), published_at, rev_id),
        )
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, "
            "extraction_scope, parser_version, rights_mode, stored_text, created_at) "
            "VALUES (%s, %s, 1, %s, 'Sample story', 'full_text', 'test', %s, %s, "
            "now() - make_interval(days => %s))",
            (rev_id, art_id, new_id("h"), rev_rights or "full", bool(segments), rev_age_days),
        )
        for ordinal, text in enumerate(segments, start=1):
            c.execute(
                "INSERT INTO source_segments (id, revision_id, ordinal, kind, text, text_hash) "
                "VALUES (%s, %s, %s, 'p', %s, %s)",
                (f"{rev_id}:s{ordinal}", rev_id, ordinal, text, f"hash-{ordinal}"),
            )
    return {"article_id": art_id, "revision_id": rev_id}


def add_summary(revision_id: str, *, status: str = "passed", review: str | None = None,
                version: int | None = None) -> str:
    sum_id = new_id("sum")
    with db.conn() as c:
        run_id = c.execute(
            "INSERT INTO processing_runs (id, stage, revision_id, provider, requested_model, started_at, "
            "completed_at, outcome) VALUES (%s, 'summarize', %s, 'fake', 'm', now(), now(), 'ok') "
            "RETURNING id", (new_id("run"), revision_id),
        ).fetchone()["id"]
        ordinal = version if version is not None else int(c.execute(
            "SELECT COALESCE(max(version), 0) + 1 AS n FROM summary_versions WHERE revision_id = %s",
            (revision_id,)).fetchone()["n"])
        c.execute(
            "INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en, "
            "data, status) VALUES (%s, %s, %s, %s, 'full_text', 'Sample story', %s, %s)",
            (sum_id, revision_id, run_id, ordinal,
             Jsonb({"title_en": "Sample story", "input_scope": "full_text", "tldr": [], "caveats": []}),
             status),
        )
        if review:
            add_review(c, "summary", sum_id, review)
    return sum_id


def add_translation(revision_id: str, *, status: str = "passed", review: str | None = None,
                    complete: bool = True, scope: str = "full", version: int | None = None) -> str:
    trn_id = new_id("trn")
    with db.conn() as c:
        run_id = c.execute(
            "INSERT INTO processing_runs (id, stage, revision_id, provider, requested_model, started_at, "
            "completed_at, outcome) VALUES (%s, 'translate', %s, 'fake', 'm', now(), now(), 'ok') "
            "RETURNING id", (new_id("run"), revision_id),
        ).fetchone()["id"]
        ordinal = version if version is not None else int(c.execute(
            "SELECT COALESCE(max(version), 0) + 1 AS n FROM translation_versions WHERE revision_id = %s",
            (revision_id,)).fetchone()["n"])
        c.execute(
            "INSERT INTO translation_versions (id, revision_id, run_id, version, scope, complete, "
            "source_lang, segments, status) VALUES (%s, %s, %s, %s, %s, %s, 'zh-Hans', '[]'::jsonb, %s)",
            (trn_id, revision_id, run_id, ordinal, scope, complete, status),
        )
        if review:
            add_review(c, "translation", trn_id, review)
    return trn_id


def add_review(c: Any, target_type: str, target_id: str, result: str) -> str:
    return c.execute(
        "INSERT INTO review_versions (id, target_type, target_id, reviewer_kind, reviewer, "
        "independent, scope, result, findings) VALUES (%s, %s, %s, 'model', 'fixture-reviewer', "
        "true, 'full', %s, '[]'::jsonb) RETURNING id",
        (new_id("rvw"), target_type, target_id, result),
    ).fetchone()["id"]


def add_snapshot(article_id: str, revision_id: str, mode: str, *, age_hours: float = 0,
                 with_summary: bool | None = None, with_translation: bool = False,
                 withdrawn: bool = False) -> dict[str, Any]:
    """A snapshot of this revision, made ``age_hours`` ago; the live one unless withdrawn."""
    snap_id = new_id("pub")
    shows_text = mode == "full"  # D-038: full is the only mode that displays text
    needs_summary = mode != "link_only" and (with_summary is None or with_summary)
    with db.conn() as c:
        summary_id = add_summary(revision_id) if needs_summary else None
        # the gate re-checks the review of the exact displayed version, so the fixture carries one
        translation_id = (add_translation(revision_id, review="passed")
                          if (shows_text and with_translation) else None)
        c.execute(
            "INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason, "
            "summary_id, translation_id, public_doc, search_text, search_tsv, published_at, "
            "withdrawn_at, withdrawn_reason) "
            "VALUES (%s, %s, %s, %s, 'fixture', %s, %s, %s, 'sample', to_tsvector('simple', 'sample'), "
            "%s, %s, %s)",
            (snap_id, article_id, revision_id, mode, summary_id, translation_id,
             Jsonb({"id": article_id, "mode": mode}),
             datetime.now(UTC) - timedelta(hours=age_hours),
             datetime.now(UTC) if withdrawn else None, "editorial" if withdrawn else None),
        )
        if not withdrawn:
            c.execute("UPDATE articles SET current_snapshot_id = %s, status = 'published', "
                      "updated_at = now() WHERE id = %s", (snap_id, article_id))
    return {"snapshot_id": snap_id, "summary_id": summary_id, "translation_id": translation_id}


def row(table: str, **where: Any) -> dict[str, Any] | None:
    with db.conn() as c:
        clause = " AND ".join(f"{k} = %s" for k in where)
        return c.execute(f"SELECT * FROM {table} WHERE {clause}", tuple(where.values())).fetchone()


def rows(sql: str, *params: Any) -> list[dict[str, Any]]:
    with db.conn() as c:
        return c.execute(sql, params).fetchall()


def texts(revision_id: str) -> list[str]:
    return [r["text"] for r in rows(
        "SELECT text FROM source_segments WHERE revision_id = %s ORDER BY ordinal", revision_id)]


def current_snapshot(article_id: str) -> str | None:
    with db.conn() as c:
        r = c.execute("SELECT current_snapshot_id FROM articles WHERE id = %s", (article_id,)).fetchone()
    return r["current_snapshot_id"] if r else None


def cli(args: list[str], *, expect_exit: int = 0) -> Any:
    """Run ``cain`` and return its ``--json`` payload.

    ``CliRunner`` merges the JSON log lines with stdout, so the payload is located by scanning for
    the first line that starts a JSON document and decoding from there.
    """
    from cain.cli import app as cli_app

    result = CliRunner().invoke(cli_app, args, catch_exceptions=expect_exit == 0)
    assert result.exit_code == expect_exit, result.output
    if expect_exit != 0:
        return result
    lines = result.output.splitlines(keepends=True)
    decoder = json.JSONDecoder()
    for idx, line in enumerate(lines):
        if not line.lstrip().startswith("{"):
            continue
        try:
            return decoder.raw_decode("".join(lines[idx:]))[0]
        except json.JSONDecodeError:
            continue
    raise AssertionError(f"no JSON payload in CLI output:\n{result.output}")


# ───────────────────────────── 1. RIGHTS-04 retention ─────────────────────────────
def seed_retention_corpus() -> dict[str, str]:
    """Old ``link_only`` text (prunable), old full-rights text (never), old-but-in-review (kept),
    recent restricted text (kept), and run diagnostics on both sides of the failure window.

    D-038: ``link_only`` is the only rights decision whose stored text may go — anything below
    ``full`` publishes nothing, so keeping its page text serves no reader."""
    src = add_source("src_retention", rights_mode="link_only")
    src_full = add_source("src_retention_full", rights_mode="full")
    aged = add_article(src, rev_rights="link_only", rev_age_days=120)
    aged_link = add_article(src, rev_rights="link_only", rev_age_days=200,
                            segments=("Old link-only text.",))
    recent = add_article(src, rev_rights="link_only", rev_age_days=10)
    full = add_article(src_full, rev_rights="full", rev_age_days=400)
    review = add_article(src, rev_rights="link_only", rev_age_days=120, status="review_required")
    with db.conn() as c:
        for days, diag in ((45, "old raw model output"), (2, "recent raw model output")):
            c.execute(
                "INSERT INTO processing_runs (id, stage, provider, requested_model, started_at, "
                "completed_at, outcome, diagnostics) VALUES (%s, 'summarize', 'fake', 'm', "
                "now() - make_interval(days => %s), now(), 'ok', %s)",
                (new_id("run"), days, diag),
            )
    return {"aged": aged["revision_id"], "aged_link": aged_link["revision_id"],
            "recent": recent["revision_id"], "full": full["revision_id"],
            "review": review["revision_id"], "article": aged["article_id"]}


def test_retention_windows_live_in_the_config_file() -> None:
    assert retention.retention_windows() == {"raw_text_days": 90, "failed_artifact_days": 30}


def test_retention_prune_clears_restricted_text_only(clean_db):
    ids = seed_retention_corpus()
    summary = retention.prune()
    assert summary["revisions_cleared"] == 2 and summary["segments_cleared"] == 2
    assert summary["diagnostics_cleared"] == 1

    # Pruned: text gone and stored_text false, but ids + hashes survive so provenance stays checkable.
    assert texts(ids["aged"]) == [""] and texts(ids["aged_link"]) == [""]
    assert row("article_revisions", id=ids["aged"])["stored_text"] is False
    kept = row("source_segments", id=f"{ids['aged']}:s1")
    assert kept["text_hash"] == "hash-1" and kept["kind"] == "p"
    assert row("article_revisions", id=ids["aged"])["content_hash"]

    # Untouched: rights allowed the text, or it is too recent, or an editor still needs it.
    assert texts(ids["full"]) == ["Sample body text."]
    assert texts(ids["recent"]) == ["Sample body text."]
    assert texts(ids["review"]) == ["Sample body text."]
    assert row("article_revisions", id=ids["full"])["stored_text"] is True

    # Diagnostics follow the failure window, not the text window.
    old_run = rows("SELECT diagnostics FROM processing_runs WHERE started_at < now() - interval '30 days'")
    assert [r["diagnostics"] for r in old_run] == [None]
    assert rows("SELECT id FROM processing_runs WHERE diagnostics IS NOT NULL")

    again = retention.prune()  # idempotent: a second sweep finds nothing to delete
    assert (again["revisions_cleared"], again["segments_cleared"], again["diagnostics_cleared"]) == (0, 0, 0)


def test_retention_dry_run_changes_nothing(clean_db):
    ids = seed_retention_corpus()
    dry = retention.prune(dry_run=True)
    assert dry["dry_run"] is True
    assert dry["revisions_cleared"] == 2 and dry["segments_cleared"] == 2
    assert dry["diagnostics_cleared"] == 1
    assert texts(ids["aged"]) == ["Sample body text."]
    assert row("article_revisions", id=ids["aged"])["stored_text"] is True


def test_retention_window_zero_disables_that_part(clean_db, monkeypatch):
    ids = seed_retention_corpus()
    monkeypatch.setattr(retention, "pipeline_config",
                        lambda: {"retention": {"raw_text_days": 0, "failed_artifact_days": 0}})
    assert retention.retention_windows() == {"raw_text_days": 0, "failed_artifact_days": 0}
    summary = retention.prune()
    assert (summary["revisions_cleared"], summary["segments_cleared"],
            summary["diagnostics_cleared"]) == (0, 0, 0)
    assert texts(ids["aged"]) == ["Sample body text."]


def test_reconcile_runs_the_retention_sweep(clean_db):
    from cain.pipeline import reconcile

    ids = seed_retention_corpus()
    queue.enqueue("reconcile", {}, key="reconcile:retention-test")
    job = queue.claim("test-worker", kinds=["reconcile"], limits={}, lease_s=600)
    assert job is not None
    summary = reconcile.handle(job)
    queue.complete(job.id, "test-worker", summary)

    assert summary["retention"]["revisions_cleared"] == 2
    assert row("article_revisions", id=ids["aged"])["stored_text"] is False
    assert row("kv_state", key="reconcile")["value"]["retention"]["segments_cleared"] == 2


def test_retention_cli_prune_and_dry_run(clean_db):
    ids = seed_retention_corpus()
    dry = cli(["retention", "prune", "--dry-run", "--json"])
    assert dry["dry_run"] is True and dry["revisions_cleared"] == 2
    assert texts(ids["aged"]) == ["Sample body text."]

    ran = cli(["retention", "prune", "--json"])
    assert ran["dry_run"] is False and ran["revisions_cleared"] == 2
    assert texts(ids["aged"]) == [""]


def test_retention_route_deletes_only_for_admin(client):
    ids = seed_retention_corpus()
    assert client.post("/api/admin/retention/prune").status_code == 401  # stored text is not public

    login(client)
    r = client.post("/api/admin/retention/prune")
    assert r.status_code == 200, r.text
    assert r.json()["revisions_cleared"] == 2
    assert texts(ids["aged"]) == [""]

    del client.headers["X-CSRF"]
    assert client.post("/api/admin/retention/prune").status_code == 403


# ───────────────────────────── 2. PIPE-07 monthly budget ─────────────────────────────
class Echo(BaseModel):
    echo: str


@pytest.fixture
def _fresh_fake():
    fake = router.fake_provider()
    fake.reset()
    yield fake
    fake.reset()


def _patch_budget(monkeypatch, **budget: Any):
    cfg = copy.deepcopy(pipeline_config())
    cfg.setdefault("budget", {}).update(budget)
    monkeypatch.setattr(runs, "pipeline_config", lambda: cfg)


def _echo() -> Any:
    return runs.run_model(stage="echo", role="summarize", schema=Echo, prompt=load("echo"),
                          user="示例文章 sample article text")


def test_monthly_budget_pauses_although_today_is_fresh(clean_db, _fresh_fake, monkeypatch):
    _patch_budget(monkeypatch, daily_tokens=1_000_000, monthly_tokens=10_000,
                  reserve_per_call_tokens=6_000)
    with db.conn() as c:
        # Spent earlier in the calendar month: today's ledger is empty, the month's is not.
        c.execute("INSERT INTO budget_ledger (day, stage, model, tokens) VALUES ("
                  "(date_trunc('month', now() AT TIME ZONE 'utc')::date)::date, 'summarize', "
                  "'other', 9000)")
    with pytest.raises(runs.BudgetPaused):
        _echo()

    paused = row("processing_runs", stage="echo")
    assert paused["outcome"] == "budget_paused" and paused["error_class"] == "budget"
    assert "monthly token budget" in paused["diagnostics"]
    assert row("budget_ledger", stage="echo") is None  # a pause reserves nothing


def test_last_months_usage_does_not_pause_this_month(clean_db, _fresh_fake, monkeypatch):
    _patch_budget(monkeypatch, daily_tokens=1_000_000, monthly_tokens=10_000,
                  reserve_per_call_tokens=6_000)
    with db.conn() as c:
        last_month = datetime.now(UTC).replace(day=1).date() - timedelta(days=1)
        c.execute("INSERT INTO budget_ledger (day, stage, model, tokens) VALUES (%s, 'summarize', "
                  "'other', 9_000_000)", (last_month,))
    assert _echo()  # the monthly ceiling resets with the month; the daily one was never near


def test_monthly_ceiling_is_configured() -> None:
    budget = pipeline_config()["budget"]
    assert int(budget["monthly_tokens"]) >= int(budget["daily_tokens"]) > 0


# ───────────────────────────── 3. PROV-04 rollback ─────────────────────────────
def seed_rollback_article(*, rights: str = "full") -> dict[str, Any]:
    src = add_source(rights_mode=rights)
    art = add_article(src, status="published", rev_rights=rights)
    old = add_snapshot(art["article_id"], art["revision_id"], "full", age_hours=48,
                       with_translation=True)
    new = add_snapshot(art["article_id"], art["revision_id"], "full", age_hours=1,
                       with_translation=True)
    return {"source": src, "article": art["article_id"], "revision": art["revision_id"],
            "old": old["snapshot_id"], "new": new["snapshot_id"],
            "old_summary": old["summary_id"], "new_summary": new["summary_id"]}


def test_rollback_points_back_and_records_why(clean_db):
    ids = seed_rollback_article()
    assert current_snapshot(ids["article"]) == ids["new"]

    result = rollback.rollback(ids["article"], ids["old"], actor="editor",
                               reason="the newer summary dropped the caveat")
    assert result["rolled_back"] is True and result["previous_snapshot_id"] == ids["new"]
    assert result["mode"] == "full"
    assert current_snapshot(ids["article"]) == ids["old"]

    action = row("editorial_actions", action="rollback")
    assert action["actor"] == "editor" and action["target_id"] == ids["article"]
    assert "newer summary" in action["reason"]
    assert action["before"]["current_snapshot_id"] == ids["new"]
    assert action["after"]["current_snapshot_id"] == ids["old"]
    # Append-only history: the newer snapshot is still there, unwithdrawn, for the audit.
    assert row("publication_snapshots", id=ids["new"])["withdrawn_at"] is None


def test_rollback_refuses_versions_it_must_not_publish(clean_db):
    ids = seed_rollback_article()
    with pytest.raises(AdminError) as exc:  # the live one
        rollback.rollback(ids["article"], ids["new"], actor="editor", reason="x")
    assert "already the published one" in exc.value.message

    with pytest.raises(AdminError) as exc:  # somebody else's snapshot
        rollback.rollback(new_id("art"), ids["old"], actor="editor", reason="x")
    assert exc.value.status == 404

    with pytest.raises(AdminError) as exc:  # a withdrawn version
        gone = add_snapshot(ids["article"], ids["revision"], "full", age_hours=72,
                            with_translation=True, withdrawn=True)["snapshot_id"]
        rollback.rollback(ids["article"], gone, actor="editor", reason="x")
    assert "withdrawn" in exc.value.message

    # Its summary lost approval after publication: the version is no longer publishable (VER-06).
    with db.conn() as c:
        add_review(c, "summary", ids["old_summary"], "issues")
    with pytest.raises(AdminError) as exc:
        rollback.rollback(ids["article"], ids["old"], actor="editor", reason="x")
    assert "no longer approved" in exc.value.message
    with db.conn() as c:  # a later passing review clears it again — the latest verdict governs
        add_review(c, "summary", ids["old_summary"], "passed")

    rollback.rollback(ids["article"], ids["old"], actor="editor", reason="back to the first version")
    assert current_snapshot(ids["article"]) == ids["old"]
    with pytest.raises(AdminError) as exc:  # newer than the live pointer: forward, not back
        rollback.rollback(ids["article"], ids["new"], actor="editor", reason="forward, not back")
    assert "previously published" in exc.value.message
    assert current_snapshot(ids["article"]) == ids["old"]


def test_rollback_refuses_a_version_whose_rights_were_reduced(clean_db):
    """AC-21 + PROV-04: rights can go down after publication; the old version must clear the
    *current* ceiling, not the one that was in force when it was published."""
    ids = seed_rollback_article()
    old_full = add_snapshot(ids["article"], ids["revision"], "full", age_hours=72,
                            with_translation=True)["snapshot_id"]
    with db.conn() as c:  # the 72 h one is history, not the live pointer; rights were then lowered
        c.execute("UPDATE articles SET current_snapshot_id = %s WHERE id = %s",
                  (ids["new"], ids["article"]))
        c.execute("UPDATE sources SET rights_mode = 'link_only' WHERE id = %s", (ids["source"],))

    with pytest.raises(AdminError) as exc:
        rollback.rollback(ids["article"], old_full, actor="editor", reason="bring the old version back")
    assert exc.value.status == 409
    assert "rights were reduced to link_only" in exc.value.message
    assert current_snapshot(ids["article"]) == ids["new"]


def test_rollback_refuses_a_card_removed_by_d038(clean_db):
    """D-038: a snapshot published as summary_only/excerpt is no longer a publishable mode."""
    ids = seed_rollback_article()
    with db.conn() as c:
        historic = c.execute(
            "INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason, "
            "summary_id, public_doc, search_text, published_at) VALUES (%s, %s, %s, 'summary_only', "
            "'before D-038', %s, %s, 'sample', now() - interval '240 hours') RETURNING id",
            (new_id("pub"), ids["article"], ids["revision"], ids["old_summary"],
             Jsonb({"id": ids["article"], "mode": "summary_only"})),
        ).fetchone()["id"]

    with pytest.raises(AdminError) as exc:
        rollback.rollback(ids["article"], historic, actor="editor", reason="bring the card back")
    assert exc.value.status == 409
    assert "full translations only" in exc.value.message


def test_rollback_never_resurrects_a_withdrawn_article(clean_db):
    from cain.publish import withdraw

    ids = seed_rollback_article()
    withdraw.withdraw(ids["article"], actor="editor", reason="source complaint")
    with pytest.raises(AdminError) as exc:
        rollback.rollback(ids["article"], ids["old"], actor="editor", reason="oops")
    assert exc.value.status == 409 and "withdrawn" in exc.value.message
    assert current_snapshot(ids["article"]) is None


def test_rollback_respects_a_revoked_source(clean_db):
    """RIGHTS-03: a disabled, metadata-only source is a gate hard stop, rollback included."""
    ids = seed_rollback_article()
    with db.conn() as c:
        c.execute("UPDATE sources SET enabled = false, rights_mode = 'link_only' WHERE id = %s",
                  (ids["source"],))
    with pytest.raises(AdminError) as exc:
        rollback.rollback(ids["article"], ids["old"], actor="editor", reason="bring back v1")
    assert exc.value.status == 409 and "disabled and metadata-only" in exc.value.message


def test_rollback_route(client):
    login(client)
    ids = seed_rollback_article()
    r = client.post(f"/api/admin/articles/{ids['article']}/rollback",
                    json={"snapshot_id": ids["old"], "reason": "the first summary was accurate"})
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "full"
    assert current_snapshot(ids["article"]) == ids["old"]

    again = client.post(f"/api/admin/articles/{ids['article']}/rollback",
                        json={"snapshot_id": ids["old"], "reason": "already current"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "conflict"

    no_reason = client.post(f"/api/admin/articles/{ids['article']}/rollback",
                            json={"snapshot_id": ids["new"], "reason": ""})
    assert no_reason.status_code == 422

    anonymous = TestClient(__import__("cain.api.app", fromlist=["create_app"]).create_app())
    blocked = anonymous.post(f"/api/admin/articles/{ids['article']}/rollback",
                             json={"snapshot_id": ids["new"], "reason": "x"})
    assert blocked.status_code == 401


def test_rollback_cli(clean_db):
    ids = seed_rollback_article()
    out = cli(["article", "rollback", ids["article"], ids["old"], "--reason",
               "editor preferred it", "--json"])
    assert out["rolled_back"] is True and current_snapshot(ids["article"]) == ids["old"]
    assert row("editorial_actions", action="rollback")["actor"] == "cli"

    failed = cli(["article", "rollback", "art_missing", "pub_missing", "--reason", "x"],
                 expect_exit=1)
    assert "error:" in failed.output


# ───────────────────────────── 4. ENT-01 / ADM-05 entities ─────────────────────────────
def profile(*, as_of: str = "2026-05-01",
            source_url: str = "https://example.org/about") -> dict[str, Any]:
    return {"roles": [{"role": "research engineer", "org": "Example Lab", "as_of": as_of,
                       "source_url": source_url}],
            "why_relevant": "Writes about inference costs."}


def make_entity(name_zh: str | None = "示例作者", **extra: Any) -> str:
    payload: dict[str, Any] = {"kind": "person", "name_zh": name_zh, "profile": profile()}
    payload.update(extra)
    return entities.create(payload, actor="cli", reason="registry work")["entity_id"]


def test_entity_create_is_unreviewed_until_approved(clean_db):
    eid = make_entity(name_en="Sample Author", aliases=["S. Author"])
    assert row("entities", id=eid)["status"] == "unreviewed"
    with db.conn() as c:
        assert resolve.resolve(c, "示例作者", "person") is None  # unreviewed never resolves

    approved = entities.approve(eid, actor="admin", reason="affiliation checked on the lab page")
    assert approved["entity"]["status"] == "approved"
    assert approved["same_name"] == []
    with db.conn() as c:
        assert resolve.resolve(c, "示例作者", "person") == eid
        assert resolve.resolve(c, "S. Author", "person") == eid  # aliases resolve (ENT-01)
        assert resolve.resolve(c, "nobody known", "person") is None  # unknown stays unresolved
    actions = rows("SELECT action FROM editorial_actions WHERE target_id = %s ORDER BY created_at", eid)
    assert [a["action"] for a in actions] == ["entity_create", "entity_approve"]


def test_entity_validation_refuses_malformed_and_evidence_free_profiles(clean_db):
    with pytest.raises(AdminError) as exc:  # unknown kind
        entities.create({"kind": "vibe", "name_zh": "示例"}, actor="cli", reason="x")
    assert "kind must be one of" in exc.value.message

    with pytest.raises(AdminError) as exc:  # no name form at all
        entities.create({"kind": "person", "aliases": ["x"]}, actor="cli", reason="x")
    assert "name_zh or name_en" in exc.value.message

    with pytest.raises(AdminError) as exc:  # undated role (ENT-02: as-of or it is not a role)
        entities.create({"kind": "person", "name_zh": "示例",
                         "profile": {"roles": [{"role": "engineer",
                                                "source_url": "https://example.org/a"}]}},
                        actor="cli", reason="x")
    assert "as_of" in exc.value.message

    with pytest.raises(AdminError) as exc:  # http evidence
        entities.create({"kind": "person", "name_zh": "示例",
                         "profile": profile(source_url="http://example.org/a")}, actor="cli", reason="x")
    assert "https source_url" in exc.value.message

    with pytest.raises(AdminError) as exc:  # a vague as-of date
        entities.create({"kind": "person", "name_zh": "示例",
                         "profile": profile(as_of="spring 2026")}, actor="cli", reason="x")
    assert "ISO date" in exc.value.message

    with pytest.raises(AdminError) as exc:  # approving in the same breath as creating
        entities.create({"kind": "person", "name_zh": "示例", "status": "approved",
                         "profile": profile()}, actor="cli", reason="x")
    assert exc.value.status == 400 and "approve action" in exc.value.message

    with pytest.raises(AdminError) as exc:  # an unexpected profile key
        entities.create({"kind": "person", "name_zh": "示例",
                         "profile": {"roles": [], "biography": "invented"}}, actor="cli", reason="x")
    assert "unknown profile field" in exc.value.message

    unreviewed = entities.create({"kind": "person", "name_zh": "示例"}, actor="cli",
                                 reason="noted them, no evidence yet")["entity_id"]
    with pytest.raises(AdminError) as exc:  # approval needs evidence, not confidence
        entities.approve(unreviewed, actor="cli", reason="looks right")
    assert exc.value.status == 409 and "evidence" in exc.value.message
    assert row("entities", id=unreviewed)["status"] == "unreviewed"


def test_entities_are_never_merged_by_name(clean_db):
    """AC-15: two approved people sharing one Chinese name stay distinct — and stay unresolved."""
    a = make_entity("李明", name_en="Li Ming (Lab)")
    b = make_entity("李明", name_en="Li Ming (Institute)")
    assert entities.approve(a, actor="cli", reason="checked the lab page")["same_name"] == []
    assert entities.approve(b, actor="cli", reason="checked the institute page")["same_name"] == [a]

    listed = entities.list_entities(q="李明")["entities"]
    assert {e["id"] for e in listed} == {a, b}
    assert sorted(next(e["same_name"] for e in listed if e["id"] == a)) == [b]
    with db.conn() as c:
        assert resolve.resolve(c, "李明", "person") is None  # ambiguous ⇒ no card, no merge


def test_entity_update_and_retire(clean_db):
    eid = make_entity(aliases=["Old Alias"])
    entities.approve(eid, actor="cli", reason="checked")

    updated = entities.update(eid, {"aliases": ["New Alias"],
                                    "disambiguation": "not the other person of this name"},
                              actor="admin", reason="the author corrected their own alias")
    assert updated["entity"]["aliases"] == ["New Alias"]
    assert updated["entity"]["disambiguation"] == "not the other person of this name"
    assert updated["entity"]["status"] == "approved"  # an edit does not silently unapprove
    with pytest.raises(AdminError):  # approval is never a patch field
        entities.update(eid, {"status": "approved"}, actor="admin", reason="x")
    with db.conn() as c:
        assert resolve.resolve(c, "New Alias", "person") == eid
        assert resolve.resolve(c, "Old Alias", "person") is None

    assert entities.retire(eid, reason="left the field", actor="admin")["status"] == "retired"
    with db.conn() as c:
        assert resolve.resolve(c, "New Alias", "person") is None  # retired stops resolving
    with pytest.raises(AdminError):  # ... and does not come back by approval
        entities.approve(eid, actor="admin", reason="x")


def test_entity_routes(client):
    login(client)
    r = client.post("/api/admin/entities", json={
        "reason": "registry", "kind": "organization", "name_en": "Example Lab",
        "profile": {"roles": [{"role": "independent lab", "as_of": "2026-01-01",
                              "source_url": "https://example.org/about"}]}})
    assert r.status_code == 200, r.text
    eid = r.json()["entity_id"]
    assert r.json()["entity"]["status"] == "unreviewed"

    bad = client.post("/api/admin/entities", json={"reason": "x", "kind": "city", "name_zh": "示例"})
    assert bad.status_code == 422

    patch = client.patch(f"/api/admin/entities/{eid}",
                         json={"reason": "typo fixed", "name_en": "Example Labs"})
    assert patch.status_code == 200 and patch.json()["entity"]["name_en"] == "Example Labs"

    approve = client.post(f"/api/admin/entities/{eid}/approve", json={"reason": "checked"})
    assert approve.status_code == 200 and approve.json()["status"] == "approved"

    assert [e["id"] for e in client.get("/api/admin/entities", params={"q": "Example"}).json()["entities"]] == [eid]
    assert client.get("/api/admin/entities", params={"q": "no such name"}).json()["entities"] == []
    assert client.post(f"/api/admin/entities/{eid}/retire",
                       json={"reason": "superseded by another row"}).json()["status"] == "retired"

    anonymous = TestClient(__import__("cain.api.app", fromlist=["create_app"]).create_app())
    assert anonymous.get("/api/admin/entities").status_code == 401


def test_entities_cli_add_from_yaml(clean_db, tmp_path):
    doc = tmp_path / "entities.yaml"
    doc.write_text(
        "entities:\n"
        "  - id: ent_fixture_lab\n"
        "    kind: organization\n"
        "    name_en: Example Lab\n"
        "    aliases: [Lab]\n"
        "    profile:\n"
        "      roles:\n"
        "        - role: independent lab\n"
        "          as_of: 2026-02-01\n"
        "          source_url: https://example.org/about\n"
        "  - id: ent_bad\n"
        "    kind: person\n"
        "    name_zh: 示例\n"
        "    profile:\n"
        "      roles:\n"
        "        - role: engineer\n"
        "          as_of: 2026-02-01\n"
        "          source_url: http://example.org/about\n",
        encoding="utf-8",
    )
    out = cli(["entities", "add", "--file", str(doc), "--json"])
    assert out["created"] == ["ent_fixture_lab"]
    assert out["skipped"][0]["id"] == "ent_bad" and "https" in out["skipped"][0]["error"]

    listed = cli(["entities", "list", "--q", "Example", "--json"])
    assert [e["id"] for e in listed["entities"]] == ["ent_fixture_lab"]
    assert listed["entities"][0]["status"] == "unreviewed"

    assert cli(["entities", "approve", "ent_fixture_lab", "--reason", "checked the page",
                "--json"])["status"] == "approved"
    assert cli(["entities", "retire", "ent_fixture_lab", "--reason", "duplicate of another row",
                "--json"])["status"] == "retired"


# ───────────────────────────── 5. NFR-04 lag ─────────────────────────────
def test_overview_reports_lag_and_source_delay(clean_db):
    from cain.admin import service

    src = add_source()
    now = datetime.now(UTC)
    a = add_article(src, discovered_at=now - timedelta(hours=3), published_at=now - timedelta(hours=4))
    b = add_article(src, discovered_at=now - timedelta(hours=5), published_at=now - timedelta(hours=5))
    add_snapshot(a["article_id"], a["revision_id"], "full", age_hours=2, with_translation=True)
    add_snapshot(b["article_id"], b["revision_id"], "full", age_hours=2, with_translation=True)
    # Published 60 h ago (outside the 24 h window) and never published at all: both excluded.
    old = add_article(src, discovered_at=now - timedelta(days=4), published_at=now - timedelta(days=4))
    add_snapshot(old["article_id"], old["revision_id"], "full", age_hours=60, with_translation=True)
    add_article(src)

    lag = service.overview()["lag"]
    assert lag["window_hours"] == 24 and lag["n"] == 2
    assert 55 <= lag["p50_minutes"] <= 185  # between the 60 and 180 minute samples
    assert lag["p90_minutes"] >= lag["p50_minutes"]
    # source delay is the other number: (discovery − the source's own publication time)
    assert lag["source_delay"]["n"] == 2
    assert 0 <= lag["source_delay"]["p50_minutes"] <= 125


def test_overview_lag_is_honest_with_no_data(clean_db):
    from cain.admin import service

    add_source()
    lag = service.overview()["lag"]
    assert lag["n"] == 0 and lag["p50_minutes"] is None and lag["p90_minutes"] is None
    assert lag["source_delay"] == {"p50_minutes": None, "n": 0}


def test_overview_lag_measures_the_first_publication(clean_db):
    from cain.admin import service

    src = add_source()
    art = add_article(src, discovered_at=datetime.now(UTC) - timedelta(hours=12))
    add_snapshot(art["article_id"], art["revision_id"], "full", age_hours=6, with_translation=True)
    add_snapshot(art["article_id"], art["revision_id"], "full", age_hours=1, with_translation=True)
    lag = service.overview()["lag"]
    assert lag["n"] == 1 and 350 <= lag["p50_minutes"] <= 370  # ≈360 min, not the ≈660 of the newest


# ───────────────────────────── 6. SEC-02 content-type ─────────────────────────────
class _Site(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    routes: dict

    def handle_error(self, request, client_address):  # client may abort; not a failure
        pass


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status: int, body: bytes = b"", *, content_type: str = "text/html; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        route = self.server.routes.get(self.path.split("?", 1)[0])
        if route is None:
            self._send(404, b"<html><body>no route</body></html>")
        else:
            route(self)


@pytest.fixture
def site():
    """One synthetic page server per test on a free port in 9700-9799."""
    httpd: _Site | None = None
    last: Exception | None = None
    for _ in range(40):
        port = random.randint(9700, 9799)
        try:
            httpd = _Site(("127.0.0.1", port), _Handler)
            break
        except OSError as exc:
            last = exc
    if httpd is None:
        raise RuntimeError(f"no free port in 9700-9799: {last}")
    httpd.routes = {"/robots.txt": lambda h: h._send(200, ROBOTS_BODY,
                                                     content_type="text/plain; charset=utf-8")}
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield Fixture(httpd)
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


class Fixture:
    def __init__(self, httpd: _Site):
        self.httpd = httpd
        self.base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def url(self, path: str) -> str:
        return self.base + path

    def route(self, path: str, body: bytes, *, content_type: str) -> str:
        self.httpd.routes[path] = lambda h: h._send(200, body, content_type=content_type)
        return self.url(path)


@pytest.fixture(autouse=True)
def _local_fetch(monkeypatch):
    """Test-only: loopback allowed, real DNS refused, robots cache per test."""
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)

    def getaddrinfo(host, port=0, *args, **kwargs):
        host = str(host)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise AssertionError(f"test tried to resolve {host!r}") from None
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    from cain.fetch import robots

    robots.reset()
    yield
    robots.reset()


def run_extract(article_id: str) -> dict[str, Any]:
    from cain.jobs import runner
    from cain.pipeline import registry

    registry.load_all()
    queue.enqueue("extract", {"article_id": article_id}, key=f"extract:{article_id}:sec02")
    job = queue.claim("test-worker", kinds=["extract"], limits={}, lease_s=600)
    assert job is not None, "no claimable extract job"
    return runner.HANDLERS["extract"](job)


@pytest.mark.parametrize("content_type", ["application/pdf", "image/png", "application/json", ""])
def test_extract_refuses_a_non_html_page_and_keeps_the_feed_text(site, content_type):
    src = add_source()
    url = site.route("/document", b"%PDF-1.4 sample bytes, obviously not an HTML page",
                     content_type=content_type)
    art = add_article(src, url=url, status="discovered",
                      feed_summary="Sample feed summary of the post that turns out to be a PDF.")
    result = run_extract(art["article_id"])

    assert result["extraction_status"] == "unsupported" and result["scope"] == "feed_excerpt"
    rev = row("article_revisions", id=result["revision_id"])
    assert rev["extraction_status"] == "unsupported" and rev["stored_text"] is True
    assert texts(result["revision_id"]) == ["Sample feed summary of the post that turns out to be a PDF."]
    assert row("articles", id=art["article_id"])["status"] == "extracted"  # not failed, not blocked
    assert rows("SELECT id FROM jobs WHERE kind = 'screen'")  # enrichment continues on the excerpt


def test_extract_with_no_feed_summary_falls_back_to_the_title(site):
    src = add_source()
    url = site.route("/binary", bytes(range(64)) * 40, content_type="application/octet-stream")
    art = add_article(src, url=url, status="discovered")
    result = run_extract(art["article_id"])
    assert result["extraction_status"] == "unsupported" and result["scope"] == "title_only"
    assert texts(result["revision_id"]) == []
    assert row("article_revisions", id=result["revision_id"])["stored_text"] is False


def test_extract_still_reads_html_and_plain_text(site):
    """Accepted content types keep the pre-SEC-02 behaviour: parse, don't refuse."""
    src = add_source()
    html = site.route("/post", (FIXTURES / "html" / "article_basic.html").read_bytes(),
                      content_type="text/html; charset=utf-8")
    plain = site.route("/plain", ("示例纯文本文章 sample plain article text。 " * 30).encode(),
                       content_type="text/plain; charset=utf-8")

    art = add_article(src, url=html, status="discovered")
    result = run_extract(art["article_id"])
    rev = row("article_revisions", id=result["revision_id"])
    assert rev["extraction_status"] == "ok" and rev["extraction_scope"] == "full_text"

    art = add_article(src, url=plain, status="discovered")
    result = run_extract(art["article_id"])
    assert row("article_revisions", id=result["revision_id"])["extraction_status"] == "ok"
