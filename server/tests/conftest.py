"""Test DB: each pytest session creates a fresh database named cain_test_<worker or pid>, migrates it,
and points settings at it. Requires the dev Postgres (docker container `cain-pg`, port 55433) or
CAIN_TEST_ADMIN_URL. Tests never touch the network: the fake provider and local fixture servers only.
"""
import os
import uuid

import psycopg
import pytest

ADMIN_URL = os.environ.get("CAIN_TEST_ADMIN_URL", "postgresql://cain:cain@127.0.0.1:55433/postgres")


@pytest.fixture(scope="session", autouse=True)
def test_database():
    name = f"cain_test_{os.environ.get('CAIN_TEST_DB_SUFFIX', uuid.uuid4().hex[:8])}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}"')
        c.execute(f'CREATE DATABASE "{name}"')
    url = ADMIN_URL.rsplit("/", 1)[0] + "/" + name
    os.environ["CAIN_DATABASE_URL"] = url
    os.environ["CAIN_LLM_PROVIDER"] = "fake"
    os.environ["CAIN_ENTITY_PROFILES"] = "0"  # no Wikipedia from ordinary tests; test_entity_wiki turns it on
    from cain import config, db

    config.settings.cache_clear()
    db.reset_pool()
    db.migrate(url)
    yield url
    db.reset_pool()
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def clean_db(test_database):
    """Truncate all tables (except schema_migrations) before a test."""
    from cain import db

    with db.conn() as c:
        rows = c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'schema_migrations'"
        ).fetchall()
        if rows:
            c.execute("TRUNCATE " + ", ".join(f'"{r["tablename"]}"' for r in rows) + " RESTART IDENTITY CASCADE")
    yield


@pytest.fixture(autouse=True)
def _fresh_robots_cache():
    """robots.txt answers are cached per origin; tests reuse local ports, so start every test clean."""
    from cain.fetch import robots

    robots.reset()
    yield
    robots.reset()
