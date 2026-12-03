"""Security review + fuzz of the PUBLIC read API (sec review, 2026-12-03).

Every check reproduces an adversarial request against a local TestClient and asserts a bounded,
non-leaking answer: a malformed / hostile input yields a 4xx (never a 500, never a stack trace,
never internal text), and a non-public object is never returned by the by-id routes. The app is
assembled from the public + syndication routers directly (admin wiring is the orchestrator's job
and is being edited concurrently). DB + fake provider only; no network.
"""
from __future__ import annotations

import base64
import datetime
import random
import xml.etree.ElementTree as ET

import feedparser
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cain import db
from cain.db import Jsonb
from cain.ids import new_id

_NOW = datetime.datetime.now(datetime.UTC)


def _iso(d: datetime.datetime) -> str:
    return d.astimezone(datetime.UTC).isoformat().replace("+00:00", "Z")


@pytest.fixture(autouse=True)
def _clean(clean_db):
    yield


@pytest.fixture
def app() -> FastAPI:
    from cain.api import public, syndication

    a = FastAPI()
    a.include_router(public.router)
    a.include_router(syndication.router)
    return a


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _source():
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, enabled, rights_mode, "
            "last_success_at) VALUES ('s1', 'S', 'https://example.org', 'independent_blog', "
            "'rss', true, 'full', %s) ON CONFLICT DO NOTHING", (_NOW,))
    yield


def _add_article(title="A synthetic story", *, suppressed=False, status=None, withdrawn=False,
                 mode="full", section="models_research", teaser=(), search_text="") -> str:
    """Insert a full article+revision+current-snapshot; returns the article id."""
    if status is None:
        status = "withdrawn" if withdrawn else "published"
    pub = _NOW - datetime.timedelta(hours=2)
    with db.conn() as c:
        art = new_id("art")
        doc = {
            "id": art, "title_en": title, "title_zh": None,
            "source": {"id": "s1", "name": "S", "name_zh": None,
                       "source_type": "independent_blog", "homepage": "https://example.org"},
            "author": None, "forms": ["news"], "section": section, "topics": [],
            "published_at": _iso(pub), "discovered_at": _iso(_NOW), "is_archival": False,
            "teaser": list(teaser), "mode": mode, "original_url": f"https://example.org/{art}",
            "why_selected": None, "score": 0.5, "dither_seed": 42, "tldr": None,
            "reading": {"mode": mode, "reason": "fixture", "segments": []},
            "annotations": [], "entities": [],
            "provenance": {"source_published_at": _iso(pub), "discovered_at": _iso(_NOW),
                           "last_updated_at": _iso(_NOW)},
            "corrections": [], "related": [],
        }
        rev = new_id("rev")
        snap = new_id("pub")
        w_at = _NOW if withdrawn else None
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,"
            " published_at, discovered_at, status, current_snapshot_id, suppressed)"
            " VALUES (%s, 's1', %s, %s, %s, %s, now(), %s, NULL, %s)",
            (art, f"u-{art}", new_id("fp"), title, pub, status, suppressed))
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title,"
            " extraction_scope, parser_version, rights_mode)"
            " VALUES (%s, %s, 1, 'h', %s, 'full_text', 't', 'full')", (rev, art, title))
        c.execute(
            "INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason,"
            " public_doc, search_text, search_tsv, withdrawn_at, withdrawn_reason)"
            " VALUES (%s, %s, %s, %s, 'fixture', %s, %s, to_tsvector('simple', %s), %s, %s)",
            (snap, art, rev, mode, Jsonb(doc), search_text, search_text, w_at,
             "withdrawn for test" if withdrawn else None))
        if not withdrawn:
            c.execute("UPDATE articles SET current_snapshot_id = %s WHERE id = %s", (snap, art))
    return art


def _glossary(status="approved", simplified="开源"):
    gid = new_id("gls")
    with db.conn() as c:
        c.execute(
            "INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category, status)"
            " VALUES (%s, %s, 'kāi yuán', 'kai yuan', 'technical', %s)", (gid, simplified, status))
        c.execute("INSERT INTO glossary_senses (id, entry_id, ordinal, english)"
                  " VALUES (%s, %s, 1, 'a synthetic sense')", (new_id("sen"), gid))
    return gid


def _enc_off(n) -> str:
    return base64.urlsafe_b64encode(f"off|{n}".encode()).decode()


def _enc_key(ts="2026-01-01T00:00:00Z", sid="art_x") -> str:
    return base64.urlsafe_b64encode(f"{ts}|{sid}".encode()).decode()


def _get(client, path, params=None):
    """Issue a GET, skipping when the HTTP transport itself cannot encode the value (lone surrogates
    and NUL are rejected by httpx/urllib3 before ever reaching the server, so they are not a server
    5xx — they simply cannot be delivered as an HTTP query/path parameter)."""
    try:
        return client.get(path, params=params)
    except AssertionError:
        raise
    except Exception as exc:  # noqa: BLE001 - transport rejects malformed unicode / NUL in the URL
        pytest.skip(f"transport cannot encode this value into a request: {type(exc).__name__}")


# ─────────────── leaked-object regressions ───────────────

def test_suppressed_article_keeps_url_but_leaves_surfaces(client):
    """RNK-03 (verified, not a bug): suppression de-lists a story from feeds/search/ranked but the
    direct /api/articles/{id} address intentionally still resolves; only withdrawal 410s."""
    art = _add_article("De-listed but linked", suppressed=True, search_text="delefingerprint")
    assert client.get(f"/api/articles/{art}").status_code == 200          # RNK-03: address alive
    assert "delefingerprint" not in client.get("/api/latest").text          # de-listed from Latest
    assert "delefingerprint" not in client.get("/api/ranked").text          # and Ranked
    assert "delefingerprint" not in client.get("/api/search", params={"q": "delefingerprint"}).text
    # A withdrawn story, by contrast, is gone (410).
    gone = _add_article("Withdrawn", withdrawn=True)
    assert client.get(f"/api/articles/{gone}").status_code == 410


def test_suppressed_absent_from_feeds_and_search(client):
    _add_article("Suppressed but searchable", search_text="suppressfingerprint", suppressed=True)
    _add_article("Live story", search_text="livefingerprint", suppressed=False)
    assert "suppressfingerprint" not in client.get("/api/latest").text
    assert "suppressfingerprint" not in client.get("/api/search", params={"q": "livefingerprint"}).text
    assert "livefingerprint" in client.get("/api/search", params={"q": "livefingerprint"}).text


def test_candidate_glossary_entry_is_404_on_by_id(client):
    """SHOULD-FIX: an unreviewed candidate draft must not be readable by id (the list excludes it)."""
    gid = _glossary(status="candidate", simplified="保密草稿")
    r = client.get(f"/api/glossary/{gid}")
    assert r.status_code == 404, r.text
    approved = _glossary(status="approved")
    assert client.get(f"/api/glossary/{approved}").status_code == 200


def test_failed_trend_snapshot_is_404(client):
    """SHOULD-FIX: /api/trends/{id} must only expose published/empty snapshots (status filter)."""
    trs = new_id("trs")
    with db.conn() as c:
        c.execute(
            "INSERT INTO trend_snapshots (id, calculated_at, window_hours, algorithm_version,"
            " status, diagnostics) VALUES (%s, now(), 72, 't', 'failed', 'internal boom secret')",
            (trs,))
    r = client.get(f"/api/trends/{trs}")
    assert r.status_code == 404, r.text
    assert "internal boom" not in r.text and "secret" not in r.text


# ─────────────── offset / limit DoS regressions ───────────────

@pytest.mark.parametrize("path", ["/api/ranked", "/api/search"])
@pytest.mark.parametrize("off", ["10000000000000000000", "2" + "0" * 30, "9223372036854775808",
                                  "999999999999", "9223372036854775807"])
def test_huge_offset_cursor_is_400_not_500(client, path, off):
    """BLOCKER: a crafted OFFSET cursor must not overflow int8 (500) nor force a deep scan."""
    params = {"cursor": _enc_off(off)}
    if path == "/api/search":
        params["q"] = "anything"
    r = client.get(path, params=params)
    assert r.status_code == 400, (r.status_code, r.text[:160])
    assert "Traceback" not in r.text and "Internal" not in r.text


def test_offset_within_cap_still_works(client):
    _add_article("Live", search_text="capworks")
    r = client.get("/api/ranked", params={"cursor": _enc_off(500)})
    assert r.status_code == 200
    r = client.get("/api/search", params={"q": "capworks", "cursor": _enc_off(1000)})
    assert r.status_code == 200


@pytest.mark.parametrize("limit", ["0", "-5", "1000000", "999999999999999999999", "1e400"])
def test_absurd_limit_is_never_500(client, limit):
    r = client.get("/api/latest", params={"limit": limit})
    assert r.status_code in (200, 400, 422), (r.status_code, r.text[:120])
    assert "Traceback" not in r.text
    r = client.get("/api/glossary", params={"q": "x", "limit": limit})
    assert r.status_code in (200, 400, 422), (r.status_code, r.text[:120])


def test_search_query_length_capped(client):
    r = client.get("/api/search", params={"q": "a" * 5000})
    assert r.status_code == 422  # route enforces max_length=200
    r = client.get("/api/glossary", params={"q": "a" * 5000})
    assert r.status_code == 422  # regression: glossary q now capped too


# ─────────────── corrections: rate-limit bypass + storage ───────────────

def test_corrections_ua_rotation_does_not_bypass(client):
    """BLOCKER: rate-limit identity must be the client IP, not salted(ip+User-Agent)."""
    art = _add_article("Public target")
    p = {"target_type": "article", "target_id": art, "category": "other",
         "message": "A valid correction message."}
    codes = [client.post("/api/corrections", json=p, headers={"User-Agent": f"bot-{i}"}).status_code
             for i in range(8)]
    assert codes[:5] == [202] * 5
    assert codes[5:] == [429, 429, 429]  # the 6th is limited regardless of the rotating UA


def test_corrections_xff_spoof_does_not_bypass(client):
    """X-Forwarded-For (client-appendable) must not mint fresh buckets; the limit still bites."""
    art = _add_article("Public target 2")
    p = {"target_type": "article", "target_id": art, "category": "other",
         "message": "A valid correction message."}
    codes = [client.post("/api/corrections", json=p,
                         headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code for i in range(8)]
    assert codes[:5] == [202] * 5
    assert all(c == 429 for c in codes[5:])  # XFF ignored -> same bucket -> rate limited


def test_corrections_huge_fields_rejected(client):
    """SHOULD-FIX: contact / target_version / segment_id are bounded free text (no multi-MB rows)."""
    art = _add_article("Public target 3")
    base = {"target_type": "article", "target_id": art, "category": "other",
            "message": "A valid correction message."}
    for field, size in (("contact", 1000), ("segment_id", 4000), ("target_version", 4000),
                        ("target_id", "z" * 200)):
        body = dict(base)
        if field == "target_id":
            body["target_id"] = size  # str of 200 chars
        else:
            body[field] = size * "X"
        r = client.post("/api/corrections", json=body)
        assert r.status_code == 422, (field, r.text[:120])


# ─────────────── broad fuzz: no route 500s, no leakage ───────────────

_FUZZ = [
    "", " ", "%", "_", "\\", "'", '"', "'; DROP TABLE articles;--", "%00", "*", "]]>",
    "\u4e00\u4e8c", "\U0001F600", "\udcff", "\x7f", "\x0b\x0c", "a" * 199, "a" * 200, "a" * 201,
    "\u0000", "\u202e", "<script>alert(1)</script>", "1e999", "-0", "0/-1", "..", "/..", "%n",
]


@pytest.mark.parametrize("param", ["cursor", "q", "form", "topic", "source", "section", "category"])
@pytest.mark.parametrize("value", _FUZZ + ["off|999999999999", _enc_off(10**25), _enc_key()])
def test_query_param_fuzz_never_5xx(client, param, value):
    for path in ("/api/latest", "/api/ranked", "/api/voices", "/api/glossary", "/api/search"):
        params = {param: value}
        if path == "/api/search":
            params.setdefault("q", "x")
        r = _get(client, path, params)
        assert r.status_code < 500, (path, param, value[:20], r.status_code, r.text[:200])
        assert "Traceback" not in r.text


@pytest.mark.parametrize("pid", ["", " ", "/", "..", "../..", "%2e%2e", "art_x%00", "a" * 5000,
                                  _FUZZ[7], "\udcff", "\u0000"])
def test_path_param_fuzz_never_5xx(client, pid):
    for tmpl in ("/api/articles/{}", "/api/glossary/{}", "/api/people/{}", "/api/trends/{}",
                 "/api/people/{}/photo"):
        r = _get(client, tmpl.format(pid))
        assert r.status_code < 500, (tmpl, pid[:20], r.status_code, r.text[:200])
        assert "Traceback" not in r.text


@pytest.mark.parametrize("window", ["0", "-1", "1", "720", "721", "999999999999999999999", "abc",
                                     "1e400", "", "   "])
def test_trends_window_bound(client, window):
    r = client.get("/api/trends", params={"window": window})
    assert r.status_code < 500, (window, r.status_code, r.text[:120])


@pytest.mark.parametrize("day", ["2026-13-40", "0000-00-00", "yesterday", "a" * 60,
                                  "2026-01-01", _NOW.strftime("%Y-%m-%d"), "99999-01-01", ""])
def test_featured_word_day_bound(client, day):
    r = client.get("/api/featured-word", params={"day": day})
    assert r.status_code < 500, (day, r.status_code, r.text[:120])


def test_random_param_soup_never_5xx(client):
    rnd = random.Random(1337)
    keys = ["cursor", "q", "limit", "offset", "form", "topic", "source", "section", "category",
            "window", "day", "t", "id", "name", "a", "b"]
    vals = _FUZZ + [str(rnd.randrange(-10**20, 10**20)) for _ in range(6)]
    for _ in range(120):
        params = {rnd.choice(keys): rnd.choice(vals) for _ in range(rnd.randrange(1, 6))}
        if "q" not in params and rnd.random() < 0.4:
            params["q"] = "x"
        r = _get(client, rnd.choice(["/api/latest", "/api/ranked", "/api/voices", "/api/search",
                                   "/api/glossary", "/api/home"]), params=params)
        assert r.status_code < 500, (params, r.status_code, r.text[:200])


# ─────────────── syndication: no XML injection / control-char breakage ───────────────

def _feed_client(app):
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("title", [
    "]]>&<\"'",  # CDATA-end breakout attempt
    "<script>alert(1)</script> & <b>bold</b>",
    "emoji 🚀 & ampersand <lt>",
])
def test_feed_title_injection_still_valid_xml(client, title):
    _add_article(title, teaser=["Teaser </content></item> with ]]> and <b>tags</b>"])
    for path in ("/feed.xml", "/rss.xml"):
        r = client.get(path)
        assert r.status_code == 200, r.text[:200]
        parsed = feedparser.parse(r.content)
        assert parsed.bozo == 0, parsed.get("bozo_exception")
    body = client.get("/feed.xml")
    assert body.status_code == 200
    # The raw title is escaped in the serialized XML (so it can never be live markup), yet the
    # injected ]]> / tags must not break out of their element or add a second entry.
    assert "<script>alert(1)</script>" not in body.text
    if "<script>" in title:
        assert "&lt;script&gt;" in body.text  # escaped, not live
    root = ET.fromstring(body.text)
    ns = "{http://www.w3.org/2005/Atom}"
    assert len(root.findall(f"{ns}entry")) == 1


def test_feed_ignores_giant_items(client, monkeypatch):
    from cain.api import feeds, syndication
    monkeypatch.setattr(syndication, "FEED_LIMIT", 5)
    monkeypatch.setattr(feeds, "LIMIT_MAX", 3)
    _add_article("Huge teaser", teaser=["x" * 4000] * 3)
    r = client.get("/feed.xml")
    assert r.status_code == 200
    assert feedparser.parse(r.content).bozo == 0
