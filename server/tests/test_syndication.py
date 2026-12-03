"""Syndication feed tests (docs/FEEDS.md).

Seeds published snapshots directly (same approach as test_api_public.py); the router is attached
to a bare FastAPI app here — app.py wiring is the orchestrator's job. No network.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import feedparser
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cain import config, db
from cain.db import Jsonb
from cain.ids import new_id

BASE = "https://chinese-ai.news"


@pytest.fixture()
def client(clean_db, monkeypatch) -> TestClient:
    monkeypatch.setattr(config.settings(), "public_base_url", BASE)
    from cain.api import syndication

    app = FastAPI()
    app.include_router(syndication.router)
    return TestClient(app, raise_server_exceptions=True)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _ago(**kw) -> str:
    return _iso(datetime.now(UTC) - timedelta(**kw))


def add_source(sid="src-exlab", name="Example Lab") -> str:
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, enabled, rights_mode,"
            " last_success_at, consecutive_errors)"
            " VALUES (%s, %s, 'https://example.org', 'independent_blog', 'rss', true,"
            " 'full', %s, 0)",
            (sid, name, datetime.now(UTC) - timedelta(minutes=10)),
        )
    return sid


def add_article(source: str, *, title_en="A synthetic story", section="models_research",
                teaser=("Sample teaser bullet.",), published_at=None, withdrawn=False,
                topics=("open_weights",)) -> str:
    """Insert article + revision + current snapshot; returns the article id."""
    with db.conn() as c:
        art_id = new_id("art")
        published_at = published_at or _ago(hours=2)
        doc = {
            "id": art_id,
            "title_en": title_en,
            "title_zh": None,
            "source": {"id": source, "name": "Example Lab", "name_zh": None,
                       "source_type": "independent_blog", "homepage": "https://example.org"},
            "author": None,
            "forms": ["news"],
            "section": section,
            "topics": list(topics),
            "published_at": published_at,
            "discovered_at": _ago(hours=1),
            "is_archival": False,
            "teaser": list(teaser),
            "mode": "full",
            "original_url": f"https://example.org/{art_id}",
            "why_selected": None,
            "score": 0.5,
            "dither_seed": 42,
            "tldr": None,
            "reading": {"mode": "full", "reason": "fixture", "segments": []},
            "annotations": [],
            "entities": [],
            "provenance": {"source_published_at": published_at, "discovered_at": _ago(hours=1),
                           "last_updated_at": _ago(hours=1)},
            "corrections": [],
            "related": [],
        }
        rev_id = new_id("rev")
        snap_id = new_id("pub")
        c.execute(
            """
            INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                  published_at, discovered_at, status, current_snapshot_id)
            VALUES (%s, %s, %s, %s, %s, %s, now(), 'published', NULL)
            """,
            (art_id, source, f"https://example.org/{art_id}", new_id("fp"), title_en,
             datetime.now(UTC)),
        )
        c.execute(
            """
            INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title,
                                           extraction_scope, parser_version, rights_mode)
            VALUES (%s, %s, 1, %s, %s, 'full_text', 'test', 'full')
            """,
            (rev_id, art_id, new_id("h"), title_en),
        )
        c.execute(
            """
            INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason,
                                               public_doc, search_text, search_tsv,
                                               withdrawn_at, withdrawn_reason)
            VALUES (%s, %s, %s, 'full', 'fixture', %s, '', to_tsvector('simple', ''),
                    %s, %s)
            """,
            (snap_id, art_id, rev_id, Jsonb(doc),
             datetime.now(UTC) if withdrawn else None,
             "Withdrawn for test." if withdrawn else None),
        )
        if withdrawn:
            c.execute("UPDATE articles SET status='withdrawn' WHERE id=%s", (art_id,))
        else:
            c.execute("UPDATE articles SET current_snapshot_id=%s WHERE id=%s",
                      (snap_id, art_id))
    return art_id


def _seed_two(client) -> tuple[str, str]:
    add_source()
    old = add_article("src-exlab", title_en="Older story", published_at=_ago(hours=5))
    new = add_article("src-exlab", title_en="Newer story", published_at=_ago(minutes=30))
    return old, new


# ─────────────── parsing & content ───────────────

def test_atom_feed_parses_clean(client):
    _seed_two(client)
    r = client.get("/feed.xml")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/atom+xml")
    parsed = feedparser.parse(r.content)
    assert parsed.bozo == 0, parsed.get("bozo_exception")
    assert parsed.version == "atom10"
    assert len(parsed.entries) == 2


def test_rss_feed_parses_clean(client):
    _seed_two(client)
    r = client.get("/rss.xml")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/rss+xml")
    parsed = feedparser.parse(r.content)
    assert parsed.bozo == 0, parsed.get("bozo_exception")
    assert parsed.version == "rss20"
    assert len(parsed.entries) == 2


def test_items_newest_first(client):
    _seed_two(client)
    parsed = feedparser.parse(client.get("/feed.xml").content)
    assert [e.title for e in parsed.entries] == ["Newer story", "Older story"]


def test_feed_holds_up_to_feed_limit_across_api_pages(client, monkeypatch):
    # FEED_LIMIT is larger than one API page (feeds.LIMIT_MAX), so the feed walks the keyset cursor.
    from cain.api import feeds, syndication
    monkeypatch.setattr(feeds, "LIMIT_MAX", 3)
    monkeypatch.setattr(syndication, "FEED_LIMIT", 7)
    add_source()
    for i in range(9):
        add_article("src-exlab", title_en=f"Story {i}", published_at=_ago(minutes=10 + i))
    parsed = feedparser.parse(client.get("/feed.xml").content)
    titles = [e.title for e in parsed.entries]
    assert len(titles) == 7 and len(set(titles)) == 7  # three pages walked, capped, no repeats


def test_withdrawn_story_absent(client):
    add_source()
    add_article("src-exlab", title_en="Kept story", published_at=_ago(hours=3))
    add_article("src-exlab", title_en="Gone story", published_at=_ago(hours=1), withdrawn=True)
    body = client.get("/feed.xml").text
    assert "Kept story" in body
    assert "Gone story" not in body


def test_section_feed_only_that_section(client):
    add_source()
    add_article("src-exlab", title_en="Research piece", section="models_research")
    add_article("src-exlab", title_en="Voices piece", section="voices")
    parsed = feedparser.parse(client.get("/feeds/models_research.xml").content)
    assert [e.title for e in parsed.entries] == ["Research piece"]
    parsed = feedparser.parse(client.get("/feeds/voices.rss").content)
    assert [e.title for e in parsed.entries] == ["Voices piece"]


def test_unknown_section_is_404(client):
    add_source()
    assert client.get("/feeds/nope.xml").status_code == 404


def test_ids_stable_and_links_absolute(client):
    add_source()
    art_id = add_article("src-exlab", title_en="Stable id story")
    first = client.get("/feed.xml").text
    second = client.get("/feed.xml").text
    assert first == second  # same items, same serialization
    assert f"{BASE}/a/{art_id}" in first
    root = ET.fromstring(first)
    ns = "{http://www.w3.org/2005/Atom}"
    entry = root.find(f"{ns}entry")
    assert entry.find(f"{ns}id").text == f"{BASE}/a/{art_id}"
    links = {el.get("rel"): el.get("href") for el in entry.findall(f"{ns}link")}
    assert links["alternate"] == f"{BASE}/a/{art_id}"
    assert links["related"].startswith("https://example.org/")


def test_attribution_in_items(client):
    add_source()
    add_article("src-exlab", title_en="Attributed story")
    parsed = feedparser.parse(client.get("/feed.xml").content)
    content = parsed.entries[0].content[0].value
    assert "originally published by" in content
    assert "Example Lab" in content
    assert "https://example.org/" in content
    # Source metadata present for aggregators.
    src = ET.fromstring(client.get("/feed.xml").text).find(
        ".//{http://www.w3.org/2005/Atom}source")
    assert src is not None and src.find("{http://www.w3.org/2005/Atom}title").text == "Example Lab"


def test_control_chars_stripped_from_title(client):
    add_source()
    # NUL itself is rejected by Postgres text columns; use other XML-illegal control chars.
    add_article("src-exlab", title_en="Bad \x0b control \x1fchar\x08 here")
    r = client.get("/feed.xml")
    assert r.status_code == 200
    parsed = feedparser.parse(r.content)
    assert parsed.bozo == 0, parsed.get("bozo_exception")
    assert parsed.entries[0].title == "Bad  control char here"


def test_empty_feed_valid(client):
    parsed = feedparser.parse(client.get("/feed.xml").content)
    assert parsed.bozo == 0, parsed.get("bozo_exception")
    assert parsed.entries == []


# ─────────────── caching ───────────────

def test_cache_headers(client):
    _seed_two(client)
    r = client.get("/feed.xml")
    assert r.headers["cache-control"] == "public, max-age=600"
    assert r.headers["etag"].startswith('W/"')
    assert "last-modified" in r.headers


def test_304_on_matching_etag(client):
    _seed_two(client)
    r = client.get("/feed.xml")
    etag = r.headers["etag"]
    r2 = client.get("/feed.xml", headers={"if-none-match": etag})
    assert r2.status_code == 304
    assert r2.content == b""
    # Weak-match form and unrelated etag behave per RFC 9110.
    assert client.get("/feed.xml", headers={"if-none-match": etag.replace('W/', '')}).status_code == 304
    assert client.get("/feed.xml", headers={"if-none-match": 'W/"deadbeef"'}).status_code == 200


def test_304_on_if_modified_since(client):
    _seed_two(client)
    r = client.get("/feed.xml")
    lm = r.headers["last-modified"]
    assert client.get("/feed.xml", headers={"if-modified-since": lm}).status_code == 304
    older = format_datetime(datetime.now(UTC) - timedelta(days=1), usegmt=True)
    assert client.get("/feed.xml", headers={"if-modified-since": older}).status_code == 200


def test_etag_changes_when_content_changes(client):
    add_source()
    before = client.get("/feed.xml").headers["etag"]
    add_article("src-exlab", title_en="Fresh story", published_at=_ago(minutes=1))
    after = client.get("/feed.xml").headers["etag"]
    assert before != after
