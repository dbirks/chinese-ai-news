"""AC-28 (spec §16): fresh deploy, provider outage, and backup → restore into a new database.

Three throwaway databases are created on the local test Postgres through ``CAIN_TEST_ADMIN_URL``
and dropped again at the end of each test; the models are the fake provider and the "web" is the
harness's local mini-site, so nothing here touches the network.

The backup half goes through :mod:`cain.admin.backup` instead of ``pg_dump`` on purpose (NFR-09):
the file is a versioned, portable gzip'd ``COPY`` stream, so a dump taken on the cluster's Postgres
restores into any other supported Postgres, and the worker image needs no extra binary.
"""
from __future__ import annotations

import contextlib
import gzip
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from typer.testing import CliRunner

from cain import config, db
from cain.admin import backup
from cain.jobs import queue
from cain.providers.base import TransientProviderError

from .conftest import rfc822, rows, scalar

ADMIN_URL = os.environ.get("CAIN_TEST_ADMIN_URL", "postgresql://cain:cain@127.0.0.1:55433/postgres")

#: model-backed pipeline stages — the ones an LLM Collective outage should stop, nothing else
MODEL_KINDS = ("screen", "summarize", "review_summary", "translate", "review_translation", "annotate")

PARAS_A = [
    "示例实验室的工程师认为，长上下文推理的瓶颈正在从算力转向显存带宽。" * 2,
    "作者在文中说明，这只是基于示例集群的初步测量，并不意味着结论适用于所有模型。" * 2,
    "文章还提到，团队把注意力内核开源，但服务权重仍然保留在内部。" * 2,
]
PARAS_B = [
    "另一位示例开发者写道，独立开发者在出海时最难的不是技术，而是支付和合规。" * 2,
    "他认为国内的价格战让很多小团队转向海外市场，但也承认这条路并不轻松。" * 2,
    "文末列出了几个示例工具，并提醒读者这些数字来自个人经验。" * 2,
]


# ─────────────── helpers ───────────────

def _admin_conn() -> psycopg.Connection:
    return psycopg.connect(ADMIN_URL, autocommit=True)


@contextlib.contextmanager
def fresh_database(slug: str):
    """Create an empty database and point this process at it; drop it and hand the DB back after."""
    name = f"cain_ac28_{slug}_{uuid.uuid4().hex[:8]}"
    with _admin_conn() as c:
        c.execute(f'CREATE DATABASE "{name}"')
    url = ADMIN_URL.rsplit("/", 1)[0] + "/" + name
    saved = os.environ.get("CAIN_DATABASE_URL")
    os.environ["CAIN_DATABASE_URL"] = url
    config.settings.cache_clear()
    db.reset_pool()
    try:
        yield url
    finally:
        db.reset_pool()  # before dropping, or the pool keeps the database alive
        os.environ["CAIN_DATABASE_URL"] = saved
        config.settings.cache_clear()
        db.reset_pool()
        with _admin_conn() as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def cli(args: list[str], *, expect_exit: int = 0, json_out: bool = True) -> object:
    """Run ``cain`` in-process: return its ``--json`` payload, its stdout, or the failed result."""
    from cain.cli import app as cli_app

    result = CliRunner().invoke(cli_app, args, catch_exceptions=expect_exit != 0)
    assert result.exit_code == expect_exit, result.output
    if expect_exit != 0:
        return result
    return json.loads(result.stdout) if json_out else result.stdout


def article_ids(body: dict) -> list[str]:
    return [item["id"] for item in body["items"]]


def home_ids(body: dict) -> list[str]:
    ids = [body["top_pick"]["id"]] if body.get("top_pick") else []
    for section in body.get("sections") or []:
        ids += [card["id"] for card in section.get("items") or []]
    return ids


def item(slug: str, title: str, paras: list[str], hours_ago: int) -> dict:
    return {"slug": slug, "title": title, "paragraphs": paras,
            "date": rfc822(datetime.now(UTC) - timedelta(hours=hours_ago))}


def published_ids() -> list[str]:
    return sorted(r["id"] for r in rows("SELECT id FROM articles WHERE status = 'published'"))


# ─────────────── 1. fresh deploy ───────────────

def test_ac28_fresh_environment_bootstraps_and_is_idempotent(tmp_path):
    """AC-28: `cain bootstrap` on a brand-new database applies migrations and seeds sources/glossary, twice.

    This is the "deploy a fresh environment" step of the acceptance walkthrough: an empty database,
    no fixtures, one command — and running it again must not double-insert or fail.
    """
    with fresh_database("deploy") as url:
        with psycopg.connect(url) as c:  # prove it really is a fresh database
            assert c.execute("SELECT to_regclass('public.articles')").fetchone()[0] is None
            assert c.execute("SELECT current_database()").fetchone()[0].startswith("cain_ac28_deploy")

        first = cli(["bootstrap", "--json"])
        assert "0001_init.sql" in first["migrations"]
        assert first["sources"]["inserted"] > 0
        assert first["glossary"]["inserted"] > 0
        assert scalar("SELECT count(*) FROM schema_migrations") == len(list(db.MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")))
        sources_after_first = scalar("SELECT count(*) FROM sources")
        glossary_after_first = scalar("SELECT count(*) FROM glossary_entries")
        assert scalar("SELECT count(*) FROM articles") == 0

        second = cli(["bootstrap", "--json"])
        assert second["migrations"] == [], "second bootstrap re-applied migrations"
        assert second["sources"]["inserted"] == 0
        assert second["glossary"]["inserted"] == 0
        assert scalar("SELECT count(*) FROM sources") == sources_after_first
        assert scalar("SELECT count(*) FROM glossary_entries") == glossary_after_first

        # the freshly deployed site answers (empty, honestly) and can be backed up from the CLI
        from fastapi.testclient import TestClient

        from cain.api.app import create_app

        with TestClient(create_app()) as probe:
            assert probe.get("/api/latest").json()["items"] == []
            home = probe.get("/api/home").json()
            assert home["top_pick"] is None and home["pipeline"]["stale"] is True

        dump_path = tmp_path / "ac28-fresh-deploy.gz"
        report = cli(["backup", "dump", str(dump_path), "--json"])
        assert report["bytes"] > 0 and dump_path.exists()
        assert report["tables"]["sources"] == sources_after_first
        assert "admin_sessions" not in report["tables"], "sessions must not be part of a backup"
        assert "tables," in cli(["backup", "dump", str(tmp_path / "ac28-human.gz")], json_out=False)


# ─────────────── 2. provider outage ───────────────

def test_ac28_provider_outage_holds_model_jobs_then_recovers(pipe, client, fake, monkeypatch):
    """AC-28: with the model provider down, the site keeps serving what it has and the queue recovers.

    503 from the provider is a *throttle*, not a failure: the model jobs go back to ``queued``
    without burning an attempt, while polling and extraction — which need no model — carry on. When
    the provider comes back the same jobs finish and the article publishes.
    """
    outage = {"down": False}
    real_call = fake.generate_structured

    def flaky(**kwargs):
        if outage["down"]:
            raise TransientProviderError("collective is down for maintenance", status=503)
        return real_call(**kwargs)

    monkeypatch.setattr(fake, "generate_structured", flaky)

    # something published before the outage, to keep serving during it
    pipe.source("acc_outage_before", items=[item("a1", "示例： outage 前的文章", PARAS_A, 3)])
    out = pipe.drain()
    assert out["by_state"].get("dead", 0) == 0, out
    (before_id,) = published_ids()
    before = client.get(f"/api/articles/{before_id}").json()

    outage["down"] = True
    pipe.source("acc_outage_new", items=[item("b1", "示例： outage 期间的文章", PARAS_B, 1)])
    during = pipe.drain()

    # fetching and text extraction never needed the provider
    assert scalar("SELECT count(*) FROM source_polls WHERE source_id = %s AND outcome = 'ok'",
                  "acc_outage_new") == 1
    new_id = scalar("SELECT id FROM articles WHERE source_id = %s", "acc_outage_new")
    assert scalar("SELECT status FROM articles WHERE id = %s", new_id) == "extracted"
    assert scalar("SELECT count(*) FROM source_segments ss "
                  "JOIN article_revisions r ON r.id = ss.revision_id WHERE r.article_id = %s", new_id) > 0

    # model jobs wait in the queue instead of dying, and without spending attempts
    waiting = rows("SELECT kind, state, error_class, attempts FROM jobs WHERE kind = ANY(%s) "
                   "AND state <> 'succeeded'", list(MODEL_KINDS))
    assert waiting, "the outage did not reach a single model job"
    assert {r["state"] for r in waiting} == {"queued"}, waiting
    assert {r["error_class"] for r in waiting} == {"throttled"}, waiting
    assert {r["attempts"] for r in waiting} == {0}, waiting
    assert scalar("SELECT count(*) FROM jobs WHERE state = 'dead'") == 0
    assert during["by_state"].get("queued", 0) > 0
    assert scalar("SELECT count(*) FROM job_attempts WHERE outcome = 'failed'") > 0, "no trace of the outage"
    assert published_ids() == [before_id], "something published while the provider was down"

    # the public site is readable and shows the article it already had
    latest = client.get("/api/latest").json()
    assert article_ids(latest) == [before_id]
    home = client.get("/api/home").json()
    assert before_id in home_ids(home)
    assert home["pipeline"]["stale"] is False, "polling kept working, so home is not stale"
    assert client.get(f"/api/articles/{before_id}").json() == before
    assert client.get(f"/api/articles/{new_id}").status_code == 404, "an unpublished article must not leak"

    # the provider comes back; the same waiting jobs are picked up and the article publishes
    outage["down"] = False
    with db.conn() as c:
        c.execute("UPDATE jobs SET run_after = now() - interval '1 minute' WHERE state = 'queued'")
    after = pipe.drain()

    assert after["by_state"].get("dead", 0) == 0, after
    assert set(published_ids()) == {before_id, new_id}
    assert client.get(f"/api/articles/{new_id}").status_code == 200
    assert set(article_ids(client.get("/api/latest").json())) == {before_id, new_id}


# ─────────────── 3. backup → restore ───────────────

def test_ac28_backup_restores_into_fresh_database_and_serves_the_same_site(pipe, client, tmp_path):
    """AC-28: dump the live database, restore it into an empty one, and the site is identical.

    Also checks the two things a hand-rolled restore usually gets wrong: nothing is merged into a
    target that already has data, and the ``bigserial`` sequences are advanced past the restored
    rows so the next enqueued job does not collide with an existing primary key.
    """
    pipe.source("acc_dump_one", items=[item("a1", "示例：备份前发布的文章", PARAS_A, 4)])
    pipe.source("acc_dump_two", items=[item("b1", "示例：备份前的第二篇", PARAS_B, 6)])
    out = pipe.drain()
    assert out["by_state"].get("dead", 0) == 0, out
    ids = article_ids(client.get("/api/latest").json())
    assert len(ids) == 2
    docs_before = {i: client.get(f"/api/articles/{i}").json() for i in ids}
    live_db = scalar("SELECT current_database()")
    dump_path = tmp_path / "ac28-backup.gz"
    report = backup.dump(str(dump_path))
    assert report["tables"]["articles"] == 2
    assert report["tables"]["sources"] == 2
    assert report["tables"]["publication_snapshots"] == 2
    assert "admin_sessions" not in report["tables"]
    assert report["bytes"] == dump_path.stat().st_size > 0
    payload = gzip.decompress(dump_path.read_bytes())
    assert b"admin_sessions" not in payload and b"token_hash" not in payload
    # the flip side of that: a dump carries the fetched text verbatim, so it is private data
    assert PARAS_A[0][:24].encode() in payload

    with fresh_database("restore") as restored_url:
        result = cli(["backup", "restore", str(dump_path), "--json"])  # the operator's command
        assert scalar("SELECT current_database()") != live_db
        assert restored_url.endswith(scalar("SELECT current_database()"))
        assert result["tables"]["articles"] == 2
        assert result["tables"]["sources"] == 2
        assert "jobs.id" in result["sequences_reset"]

        assert article_ids(client.get("/api/latest").json()) == ids
        for article_id in ids:
            assert client.get(f"/api/articles/{article_id}").json() == docs_before[article_id]
        home = client.get("/api/home").json()
        assert set(home_ids(home)) == set(ids)

        # sequences: the queue keeps working in the restored database
        max_job = scalar("SELECT COALESCE(max(id), 0) FROM jobs")
        new_job = queue.enqueue("poll_source", {"source_id": "acc_dump_one"}, key="ac28:probe")
        assert new_job is not None and new_job > max_job
        assert scalar("SELECT state FROM jobs WHERE id = %s", new_job) == "queued"

        # restoring twice would merge rows onto rows: refused, loudly, unless --force
        refused = cli(["backup", "restore", str(dump_path), "--json"], expect_exit=1)
        assert "already has data" in refused.output
        with pytest.raises(backup.BackupError, match="already has data"):
            backup.restore(str(dump_path))
        forced = cli(["backup", "restore", str(dump_path), "--force", "--json"])
        assert forced["tables"]["articles"] == 2
        assert article_ids(client.get("/api/latest").json()) == ids


def test_ac28_backup_round_trips_self_referencing_rows(tmp_path):
    """AC-28: rows that point at *later* rows of their own table survive a dump → restore.

    ``articles.duplicate_of`` (like the ``supersedes`` / ``merged_into`` / ``redirect_to`` chains) is a
    foreign key onto the same table, and ``COPY`` streams rows in physical order, so a dump really can
    list a child before its parent — and even a two-row cycle. That is safe precisely because each
    table is loaded by a single ``COPY`` statement and immediate foreign keys are checked when the
    statement finishes, which is what lets this restore run without the superuser-only
    ``session_replication_role``. This test pins that property down for when the schema grows one more
    self-reference.
    """
    with fresh_database("selfrefs") as url:
        db.migrate(url)
        with db.conn() as c:
            c.execute("INSERT INTO sources (id, name, homepage, source_type, adapter) VALUES "
                      "('ac28_selfref', 'AC-28 self-ref (sample)', 'http://127.0.0.1/', 'news', 'rss')")
            for i in (1, 2, 3, 4, 5):
                c.execute("INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, "
                          "original_title) VALUES (%s, 'ac28_selfref', %s, %s, %s)",
                          (f"art_{i}", f"http://127.0.0.1/{i}", f"fp{i}", f"示例：自引用文章 {i}"))
            # this update order leaves art_1 (a child) physically ahead of art_2 (its parent)
            c.execute("UPDATE articles SET duplicate_of = 'art_2' WHERE id = 'art_1'")
            c.execute("UPDATE articles SET duplicate_of = 'art_3' WHERE id = 'art_2'")
            c.execute("UPDATE articles SET duplicate_of = 'art_5' WHERE id = 'art_4'")
            c.execute("UPDATE articles SET duplicate_of = 'art_4' WHERE id = 'art_5'")  # a cycle
            c.execute("INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, "
                      "original_title, duplicate_of) VALUES ('art_6', 'ac28_selfref', "
                      "'http://127.0.0.1/6', 'fp6', '示例：自引用到自己', 'art_6')")

        dump_path = tmp_path / "ac28-selfref.gz"
        assert backup.dump(str(dump_path))["tables"]["articles"] == 6
        lines = gzip.decompress(dump_path.read_bytes()).split(b"\n")
        dumped_ids = [x.split(b"\t")[0] for x in lines if x.split(b"\t")[0].startswith(b"art_")]
        assert len(dumped_ids) == 6
        assert dumped_ids.index(b"art_1") < dumped_ids.index(b"art_2"), \
            "the dump no longer lists a child before its parent: this test would prove nothing"

    with fresh_database("selfrefs_in"):
        restored = backup.restore(str(dump_path))
        assert restored["tables"]["articles"] == 6
        assert restored["tables"]["sources"] == 1
        assert rows("SELECT id, duplicate_of FROM articles ORDER BY id") == [
            {"id": "art_1", "duplicate_of": "art_2"},
            {"id": "art_2", "duplicate_of": "art_3"},
            {"id": "art_3", "duplicate_of": None},
            {"id": "art_4", "duplicate_of": "art_5"},
            {"id": "art_5", "duplicate_of": "art_4"},
            {"id": "art_6", "duplicate_of": "art_6"},
        ]

    # restore refuses anything that is not one of our dumps, rather than emptying a database
    junk = tmp_path / "not-a-backup.gz"
    junk.write_bytes(gzip.compress(b"hello, not a backup\n"))
    with pytest.raises(backup.BackupError, match="not a cain-backup file"):
        backup.restore(str(junk))
