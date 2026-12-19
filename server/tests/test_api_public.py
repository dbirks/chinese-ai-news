"""Public API tests (docs/ARCHITECTURE.md §8, API-01, RNK-02, AC-27).

Sources/articles/snapshots are inserted directly as public_doc dicts — the publish module is a
parallel task. All timestamps relative to now(); DB only, no network.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from cain import db
from cain.db import Jsonb
from cain.ids import new_id


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _ago(**kw) -> str:
    return _iso(datetime.now(UTC) - timedelta(**kw))


def _doc(article_id: str, source: dict, *, title_en: str = "A synthetic story",
         section="models_research", forms=("news",), topics=("open_weights",),
         mode="full", teaser=("Sample teaser bullet.",), published_at=None,
         score=0.5, extra: dict | None = None) -> dict:
    published_at = published_at if published_at is not None else _ago(hours=2)
    doc = {
        "id": article_id,
        "title_en": title_en,
        "title_zh": None,
        "source": {"id": source["id"], "name": source["name"], "name_zh": None,
                   "source_type": "independent_blog", "homepage": "https://example.org"},
        "author": None,
        "forms": list(forms),
        "section": section,
        "topics": list(topics),
        "published_at": published_at,
        "discovered_at": _ago(hours=1),
        "is_archival": False,
        "teaser": list(teaser),
        "mode": mode,
        "original_url": f"https://example.org/{article_id}",
        "why_selected": None,
        "score": score,
        "dither_seed": 42,
        "tldr": None,
        "reading": {"mode": mode, "reason": "fixture", "segments": []},
        "annotations": [],
        "entities": [],
        "provenance": {"source_published_at": published_at, "discovered_at": _ago(hours=1),
                       "last_updated_at": _ago(hours=1)},
        "corrections": [],
        "related": [],
    }
    if extra:
        doc.update(extra)
    return doc


def add_source(sid="src-exlab", name="Example Lab", *, enabled=True, **kw) -> str:
    cols = {"id": sid, "name": name, "homepage": "https://example.org",
            "source_type": "independent_blog", "adapter": "rss", "enabled": enabled,
            "rights_mode": kw.get("rights_mode", "full")}
    cols["last_success_at"] = kw.get("last_success_at", datetime.now(UTC) - timedelta(minutes=10))
    cols["consecutive_errors"] = kw.get("consecutive_errors", 0)
    keys = ", ".join(cols)
    ph = ", ".join(["%s"] * len(cols))
    with db.conn() as c:
        c.execute(f"INSERT INTO sources ({keys}) VALUES ({ph})", list(cols.values()))
    return sid


def add_article(source: str, *, doc: dict | None = None, status="published",
                search_text="", pinned_until=None, current_snapshot=True,
                withdrawn=False, doc_id=None, **doc_kw) -> tuple[str, str]:
    """Insert article + revision + snapshot; returns (article_id, snapshot_id)."""
    with db.conn() as c:
        art_id = doc_id or new_id("art")
        doc = doc if doc is not None else _doc(art_id, {"id": source, "name": "Example Lab"}, **doc_kw)
        doc["id"] = art_id
        rev_id = new_id("rev")
        snap_id = new_id("pub") if current_snapshot else None
        c.execute(
            """
            INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                  published_at, discovered_at, status, current_snapshot_id,
                                  pinned_until)
            VALUES (%s, %s, %s, %s, %s, %s, now(), %s, NULL, %s)
            """,
            (art_id, source, f"https://example.org/{art_id}", new_id("fp"),
             doc.get("title_en", "t"), datetime.now(UTC), status, pinned_until),
        )
        c.execute(
            """
            INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title,
                                           extraction_scope, parser_version, rights_mode)
            VALUES (%s, %s, 1, %s, %s, 'full_text', 'test', 'full')
            """,
            (rev_id, art_id, new_id("h"), doc.get("title_en", "t")),
        )
        if snap_id:
            c.execute(
                """
                INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason,
                                                   public_doc, search_text, search_tsv,
                                                   withdrawn_at, withdrawn_reason)
                VALUES (%s, %s, %s, %s, 'fixture', %s, %s,
                        to_tsvector('simple', %s), %s, %s)
                """,
                (snap_id, art_id, rev_id, doc["mode"], Jsonb(doc), search_text, search_text,
                 datetime.now(UTC) if withdrawn else None,
                 "This article has been withdrawn." if withdrawn else None),
            )
            c.execute(
                "UPDATE articles SET current_snapshot_id = %s WHERE id = %s",
                (snap_id, art_id),
            )
            if withdrawn:
                c.execute(
                    "UPDATE articles SET status='withdrawn', current_snapshot_id=NULL WHERE id=%s",
                    (art_id,),
                )
    return art_id, snap_id


def _add_trend_snapshot(*, stale=False, items=1, status="published", window=72,
                        article_ids=()) -> str:
    calc = datetime.now(UTC) - (timedelta(hours=4) if stale else timedelta(minutes=10))
    trs = new_id("trs")
    with db.conn() as c:
        c.execute(
            "INSERT INTO trend_snapshots (id, calculated_at, window_hours, algorithm_version, status)"
            " VALUES (%s, %s, %s, 'test', %s)",
            (trs, calc, window, status),
        )
        for rank in range(items):
            clu = new_id("clu")
            c.execute(
                "INSERT INTO event_clusters (id, kind, label_en, confirmation) "
                "VALUES (%s, 'event', %s, 'independently_reported')",
                (clu, f"Sample cluster {rank}"),
            )
            c.execute(
                """
                INSERT INTO trend_items (id, snapshot_id, cluster_id, rank, kind, label, title_en,
                                         synthesis, score, components, independent_sources,
                                         total_mentions, article_ids)
                VALUES (%s, %s, %s, %s, 'event', 'emerging', %s, 'Sample synthesis.', 0.9, '{}',
                        2, 3, %s)
                """,
                (new_id("tri"), trs, clu, rank + 1, f"Sample trend title {rank}",
                 list(article_ids)),
            )
    return trs


@pytest.fixture()
def client(clean_db) -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app(), raise_server_exceptions=True)


# ─────────────── home ───────────────

def test_home_shape_and_sections(client):
    add_source()
    add_article("src-exlab", title_en="Top pick story", score=0.9,
                section="models_research", mode="full")
    add_article("src-exlab", title_en="Second story", score=0.3,
                section="models_research")
    r = client.get("/api/home")
    assert r.status_code == 200
    body = r.json()
    assert body["top_pick"] and body["top_pick"]["title_en"] == "Top pick story"
    assert [s["key"] for s in body["sections"]] == \
        ["models_research", "voices", "open_source", "industry_society"]
    assert [s["name"] for s in body["sections"]] == [
        "Models & Research", "Voices", "Open Source & Engineering", "Industry & Society"]
    assert body["sections"][0]["items"]  # the story lands in its section (top pick excluded elsewhere)
    assert body["trending"]["status"] == "never" and body["trending"]["items"] == []
    assert body["pipeline"]["stale"] is False
    assert body["pipeline"]["last_poll_at"].endswith("Z")
    assert body["generated_at"].endswith("Z")
    assert r.headers["cache-control"] == "public, max-age=60"


def test_home_ranking_decays_with_age(client):
    """A high-scoring story from two days ago loses the front page to a decent story from today."""
    add_source()
    add_article("src-exlab", title_en="Old strong story", score=0.9, published_at=_ago(hours=40))
    add_article("src-exlab", title_en="Fresh decent story", score=0.5, published_at=_ago(hours=1))
    add_article("src-exlab", title_en="Fresh weak story", score=0.1, published_at=_ago(hours=1))
    body = client.get("/api/home").json()
    assert body["top_pick"]["title_en"] == "Fresh decent story"
    titles = [i["title_en"] for i in body["sections"][0]["items"]]
    assert titles == ["Old strong story", "Fresh weak story"]  # 0.9·2^-40/24 ≈ 0.28 > 0.1


def test_home_trending_stale_and_never(client):
    add_source()
    art_id, _ = add_article("src-exlab")
    _add_trend_snapshot(stale=True, items=1, article_ids=[art_id])
    body = client.get("/api/home").json()
    tr = body["trending"]
    assert tr["status"] == "stale" and tr["stale"] is True
    assert tr["items"][0]["articles"][0]["id"] == art_id

    _add_trend_snapshot(stale=False, items=0, status="empty")
    body = client.get("/api/home").json()
    assert body["trending"]["status"] == "empty"  # newest (fresh, empty) snapshot wins


def test_trending_drops_items_without_public_articles(client):
    add_source()
    art_id, _ = add_article("src-exlab")
    _add_trend_snapshot(items=1, article_ids=[art_id])
    assert client.get("/api/trends").json()["items"][0]["articles"]
    # withdraw the only article → the trend item is left with 0 public articles → dropped
    with db.conn() as c:
        c.execute("UPDATE articles SET suppressed = true WHERE id = %s", (art_id,))
    body = client.get("/api/trends").json()
    assert body["items"] == [] and body["status"] == "empty"


# ─────────────── latest / cursor pagination ───────────────

def test_latest_cursor_pagination_stable(client):
    add_source()
    ids = []
    for i in range(7):
        art, _ = add_article("src-exlab", published_at=_ago(hours=3 * i + 1),
                             title_en=f"Story {i}")
        ids.append(art)
    seen, cursor, pages = [], None, 0
    while True:
        r = client.get("/api/latest", params={"limit": 3} | ({"cursor": cursor} if cursor else {}))
        assert r.status_code == 200
        page = r.json()
        got = [item["id"] for item in page["items"]]
        assert not (set(got) & set(seen)), "cursor repeated an item"
        seen += got
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
        assert pages < 10
    assert seen == ids  # descending by published_at, complete coverage over 3 pages
    assert pages == 3


def test_latest_filters(client):
    add_source("src-a", name="Lab A")
    add_source("src-b", name="Lab B")
    add_article("src-a", section="voices", forms=("opinion",), topics=("policy",),
                doc_id="art_filter-voices", title_en="Opinion piece")
    add_article("src-b", doc_id="art_filter-news", title_en="Plain news")
    body = client.get("/api/latest", params={"form": "opinion"}).json()
    assert [i["id"] for i in body["items"]] == ["art_filter-voices"]
    body = client.get("/api/latest", params={"source": "src-b"}).json()
    assert [i["id"] for i in body["items"]] == ["art_filter-news"]
    body = client.get("/api/latest", params={"section": "voices"}).json()
    assert [i["id"] for i in body["items"]] == ["art_filter-voices"]
    assert client.get("/api/latest", params={"cursor": "!!!notbase64!!!"}).status_code == 400


def test_voices_filter(client):
    add_source()
    add_article("src-a" if False else "src-exlab", forms=("interview",),
                section="models_research", doc_id="art_v-int", title_en="Interview")
    add_article("src-exlab", forms=("opinion",), section="voices",
                doc_id="art_v-op", title_en="Opinion")
    add_article("src-exlab", forms=("news",), doc_id="art_v-news", title_en="News")
    body = client.get("/api/voices").json()
    assert {i["id"] for i in body["items"]} == {"art_v-int", "art_v-op"}


def test_ranked_diversity_cap(client):
    add_source("src-dom", name="Dominant Lab")
    add_source("src-min", name="Minor Lab")
    for i in range(5):
        add_article("src-dom", score=0.9, doc_id=f"art_dom{i}", title_en=f"Dom {i}")
    add_article("src-min", score=0.1, doc_id="art_min0", title_en="Min 0")
    body = client.get("/api/ranked", params={"limit": 4}).json()
    ids = [i["id"] for i in body["items"]]
    assert len(ids) == 4
    assert sum(1 for i in ids if i.startswith("art_dom")) <= 3  # RNK-02 per-source cap
    assert "art_min0" in ids  # the minor source surfaces once the cap bites


def test_ranked_pins_come_first(client):
    add_source()
    add_article("src-exlab", score=0.9, doc_id="art_hi", title_en="High score")
    add_article("src-exlab", score=0.1, pinned_until=datetime.now(UTC) + timedelta(days=1),
                doc_id="art_pin", title_en="Pinned low score")
    body = client.get("/api/ranked").json()
    assert body["items"][0]["id"] == "art_pin"


# ─────────────── article view ───────────────

def test_article_view_and_errors(client):
    add_source()
    art_id, _ = add_article("src-exlab", title_en="Full article",
                            extra={"internal_prompt": "SECRET-INTERNAL-KEY"})
    r = client.get(f"/api/articles/{art_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["title_en"] == "Full article"
    assert "reading" in body and "provenance" in body
    assert "SECRET-INTERNAL-KEY" not in r.text  # API-01 allowlist
    # StoryCard endpoints must strip heavy fields too
    card = client.get("/api/latest").json()["items"][0]
    assert "tldr" not in card and "reading" not in card and "annotations" not in card
    assert "provenance" not in card and "SECRET-INTERNAL-KEY" not in json.dumps(card)

    assert client.get("/api/articles/art_never").status_code == 404

    withdrawn_id, _ = add_article("src-exlab", withdrawn=True, title_en="Gone")
    r = client.get(f"/api/articles/{withdrawn_id}")
    assert r.status_code == 410
    assert r.json() == {"withdrawn": True, "reason": "This article has been withdrawn."}


def test_withdrawn_absent_from_feeds_and_search(client):
    add_source()
    add_article("src-exlab", search_text="open weights release",
                doc_id="art_live", title_en="Live story")
    gone, _ = add_article("src-exlab", search_text="open weights withdrawn",
                          withdrawn=True, doc_id="art_gone", title_en="Withdrawn story")
    ids = [i["id"] for i in client.get("/api/latest").json()["items"]]
    assert ids == ["art_live"]
    hits = client.get("/api/search", params={"q": "weights"}).json()["items"]
    assert [h["id"] for h in hits] == ["art_live"]  # AC-27
    assert client.get(f"/api/articles/{gone}").status_code == 410


# ─────────────── search ───────────────

def test_search_chinese_and_english(client):
    add_source()
    add_article("src-exlab", doc_id="art_zh", title_en="Chinese model release",
                search_text="本月，该实验室发布了新一代开源模型，采用开放权重策略。", extra={})
    add_article("src-exlab", doc_id="art_en", title_en="Open weights debate",
                search_text="An open weights release sparked debate.")
    entry = new_id("gls")
    with db.conn() as c:
        c.execute(
            "INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category, status)"
            " VALUES (%s, '开源', 'kāi yuán', 'kai yuan', 'technical', 'approved')", (entry,))
        c.execute(
            "INSERT INTO glossary_senses (id, entry_id, ordinal, english) "
            "VALUES (%s, %s, 1, 'open source')", (new_id("sen"), entry))

    r = client.get("/api/search", params={"q": "开源"})
    assert r.status_code == 200
    body = r.json()
    assert [i["id"] for i in body["items"]] == ["art_zh"]
    assert "开源" in body["items"][0]["snippet"]
    assert body["exact"]["id"] == entry and body["glossary"] == []  # D-033: the exact term is not repeated
    assert r.headers["cache-control"] == "no-store"

    r = client.get("/api/search", params={"q": "weights"})
    hits = r.json()["items"]
    assert {i["id"] for i in hits} == {"art_en"}  # tsv/ILIKE over public snapshot text
    assert "weights" in hits[0]["snippet"].lower()


# ─────────────── glossary & featured word ───────────────

def test_glossary_endpoints(client):
    add_source()
    entry = new_id("gls")
    other = new_id("gls")
    art = "art_gloss"
    ann_doc = _doc(art, {"id": "src-exlab", "name": "Example Lab"})
    ann_doc["annotations"] = [{
        "id": new_id("ann"), "segment_id": "s1", "layer": "zh", "start": 0, "end": 2,
        "surface": "开源", "kind": "term", "learning_only": False, "uncertain": False,
        "note": None, "glossary": {"id": entry, "simplified": "开源", "pinyin": "kāi yuán",
                                   "category": "technical", "senses": [], "status": "approved",
                                   "redirect_to": None},
        "entity": None,
    }]
    add_article("src-exlab", doc=ann_doc, doc_id=art)
    with db.conn() as c:
        for gid, simp in ((entry, "开源"), (other, "词汇")):
            c.execute(
                "INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category, status)"
                " VALUES (%s, %s, %s, %s, 'technical', 'approved')",
                (gid, simp, "pinyin", "pinyin"))
    body = client.get("/api/glossary", params={"q": "开源"}).json()
    assert [e["id"] for e in body["items"]] == [entry]

    r = client.get(f"/api/glossary/{entry}")
    assert r.status_code == 200
    detail = r.json()
    assert detail["id"] == entry
    assert [a["id"] for a in detail["related_articles"]] == [art]
    assert client.get("/api/glossary/gls_missing").status_code == 404

    assert client.get("/api/featured-word").status_code == 200  # null when nothing picked


# ─────────────── sources & people ───────────────

def test_sources_endpoint(client):
    add_source("src-active", name="Active Lab", enabled=True)
    add_source("src-paused", name="Paused Lab", enabled=False)
    add_source("src-error", name="Broken Lab", enabled=True, consecutive_errors=4)
    add_source("src-published", name="Disabled But Published", enabled=False)
    add_article("src-published")  # gives the disabled source published items
    body = client.get("/api/sources").json()
    by_id = {s["id"]: s for s in body["sources"]}
    assert set(by_id) == {"src-active", "src-error", "src-published"}
    assert by_id["src-active"]["status"] == "active"
    assert by_id["src-error"]["status"] == "error"
    assert by_id["src-published"]["status"] == "paused"
    assert by_id["src-active"]["last_success_at"].endswith("Z")
    assert isinstance(body["methodology_md"], str) and body["methodology_md"]


def test_people_endpoint(client):
    add_source()
    ent = new_id("ent")
    art = "art_person"
    doc = _doc(art, {"id": "src-exlab", "name": "Example Lab"})
    doc["entities"] = [{"id": ent, "kind": "person", "name_en": "Ada Example",
                        "name_zh": "示例", "context_note": None, "roles": [],
                        "status": "approved"}]
    add_article("src-exlab", doc=doc, doc_id=art)
    with db.conn() as c:
        c.execute(
            "INSERT INTO entities (id, kind, name_en, name_zh, profile, status) "
            "VALUES (%s, 'person', 'Ada Example', '示例', "
            "'{\"roles\": [{\"role\": \"CEO\", \"org\": \"Example Lab\"}]}', 'approved')",
            (ent,),
        )
    r = client.get(f"/api/people/{ent}")
    assert r.status_code == 200
    body = r.json()
    assert body["name_en"] == "Ada Example"
    assert body["roles"][0]["role"] == "CEO"
    assert [a["id"] for a in body["articles"]] == [art]
    assert client.get("/api/people/ent_missing").status_code == 404
    with db.conn() as c:
        c.execute("UPDATE entities SET status='retired' WHERE id=%s", (ent,))
    assert client.get(f"/api/people/{ent}").status_code == 404


# ─────────────── corrections ───────────────

def test_corrections_accepted_then_rate_limited(client):
    add_source()
    art, _ = add_article("src-exlab")
    payload = {"target_type": "article", "target_id": art, "category": "mistranslation",
               "message": "The quote attribution looks wrong."}
    for i in range(5):
        r = client.post("/api/corrections", json=payload)
        assert r.status_code == 202, i
        body = r.json()
        assert body["status"] == "received" and body["id"].startswith("cor_")
    r = client.post("/api/corrections", json=payload)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "rate_limited"
    # validation: short message
    r = client.post("/api/corrections", json={**payload, "message": "hi"})
    assert r.status_code == 422
    # unknown target
    r = client.post("/api/corrections", json={**payload, "target_id": "art_never"})
    assert r.status_code == 404


# ─────────────── health, headers, openapi ───────────────

def test_live_answers_without_the_database(client, monkeypatch):
    """D-036: the liveness probe must not depend on the database or DNS; /api/health stays the readiness check."""
    from cain import db as cain_db

    def unreachable(*_a, **_k):
        raise OSError("failed to resolve host 'chinese-ai-news-postgres'")

    monkeypatch.setattr(cain_db, "conn", unreachable)
    r = client.get("/api/live")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert client.get("/api/health").status_code == 503  # readiness still reports the outage


def test_health(client):
    add_source()
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["db"] is True
    assert body["last_poll_at"].endswith("Z")
    assert "queue" in body
    assert r.headers["cache-control"] == "no-store"


def test_health_recovers_when_pool_reconnect_budget_expires(client):
    """Issue 17: an exhausted pool must not leave readiness stuck at 503 after Postgres returns."""
    first = db._get_pool()
    try:
        # Simulate psycopg giving up on this pool, then make it unavailable as it is after close().
        # The callback must forget it; the next health probe opens a replacement pool.
        first.reconnect_failed()
        first.close()
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["db"] is True
        second = db._get_pool()
        assert second is not first
        # A late callback from the old pool must not discard its replacement.
        first.reconnect_failed()
        assert db._get_pool() is second
    finally:
        db.reset_pool()


def test_security_headers_and_request_id(client):
    r = client.get("/api/home")
    assert r.headers["content-security-policy"].startswith("default-src 'self'")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-request-id"]
    r = client.get("/api/home", headers={"X-Request-ID": "abc123"})
    assert r.headers["x-request-id"] == "abc123"


def test_openapi_and_error_envelope(client):
    r = client.get("/api/openapi.json")
    assert r.status_code == 200
    spec = r.json()
    assert "/api/home" in spec["paths"] and "/api/articles/{article_id}" in spec["paths"]
    r = client.get("/api/docs")
    assert r.status_code == 200
    # unknown API path → typed error envelope
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["code"] == "not_found" and err["request_id"]
