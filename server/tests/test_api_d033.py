"""D-033 read API tests (docs/ARCHITECTURE.md §8.1).

Search exact match + people + story_count, /api/latest/counts, glossary seen_in / related_terms /
characters, and the people photo endpoints. Fixture rows only; DB only, no network.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_api_public import _ago, _doc, add_article, add_source

from cain import db
from cain.db import Jsonb
from cain.ids import new_id


@pytest.fixture()
def client(clean_db) -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app(), raise_server_exceptions=True)


def add_entry(simplified, *, pinyin, pinyin_plain=None, traditional=None, category="technical",
              senses=("open source",), status="approved") -> str:
    gid = new_id("gls")
    with db.conn() as c:
        c.execute(
            "INSERT INTO glossary_entries (id, simplified, traditional, pinyin, pinyin_plain, "
            "category, status) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (gid, simplified, traditional, pinyin,
             pinyin_plain if pinyin_plain is not None else pinyin.replace(" ", ""),
             category, status),
        )
        for ordinal, english in enumerate(senses, start=1):
            c.execute(
                "INSERT INTO glossary_senses (id, entry_id, ordinal, english) VALUES (%s, %s, %s, %s)",
                (new_id("sen"), gid, ordinal, english),
            )
    return gid


def add_annotated_article(source, article_id, *, entry_id, surface="开源",
                          search_text="Sample text that does not repeat the term.",
                          published_at=None) -> str:
    """A current published story whose public_doc annotates `entry_id` (the projection's shape)."""
    doc = _doc(article_id, {"id": source, "name": "Example Lab"}, published_at=published_at)
    doc["annotations"] = [{
        "id": new_id("ann"), "sense_id": None, "segment_id": "s1", "layer": "zh",
        "start": 0, "end": len(surface), "surface": surface, "kind": "term",
        "learning_only": False, "uncertain": False, "note": None,
        "glossary": {"id": entry_id, "simplified": surface, "pinyin": "kāi yuán",
                     "category": "technical", "senses": [], "status": "approved",
                     "redirect_to": None},
        "entity": None,
    }]
    add_article(source, doc=doc, doc_id=article_id, search_text=search_text)
    return article_id


def add_person_article(source, article_id, *, entity_id, name_en, name_zh=None,
                       published_at=None) -> str:
    """A current published story whose public_doc lists the entity (how readers reach a person)."""
    doc = _doc(article_id, {"id": source, "name": "Example Lab"}, published_at=published_at)
    doc["entities"] = [{"id": entity_id, "kind": "person", "name_en": name_en, "name_zh": name_zh,
                        "context_note": None, "roles": [], "status": "approved"}]
    add_article(source, doc=doc, doc_id=article_id, search_text=f"Sample story about {name_en}.")
    return article_id


def add_entity(name_en, *, name_zh=None, profile=None, status="approved", kind="person") -> str:
    ent = new_id("ent")
    with db.conn() as c:
        c.execute(
            "INSERT INTO entities (id, kind, name_en, name_zh, profile, status) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (ent, kind, name_en, name_zh, Jsonb(profile or {}), status),
        )
    return ent


# ─────────────── search: exact glossary hit ───────────────

def test_search_exact_by_hanzi_and_its_annotated_stories_join(client):
    add_source()
    entry = add_entry("开源", pinyin="kāi yuán", senses=("open source",))
    add_article("src-exlab", doc_id="art_text", title_en="Text match",
                search_text="开源 is how the lab describes its new weights.")
    add_annotated_article("src-exlab", "art_ann", entry_id=entry)

    r = client.get("/api/search", params={"q": "开源"})
    assert r.status_code == 200
    body = r.json()
    assert body["exact"]["id"] == entry
    assert body["exact"]["seen_in"] == 1
    assert [g["id"] for g in body["glossary"]] == []  # the exact entry is not repeated
    assert [i["id"] for i in body["items"]] == ["art_text", "art_ann"]  # ranked hits first
    assert body["story_count"] == 2


def test_search_exact_by_toneless_pinyin(client):
    add_source()
    entry = add_entry("开源", pinyin="kāi yuán", pinyin_plain="kaiyuan")
    body = client.get("/api/search", params={"q": "  KaiYuan "}).json()
    assert body["exact"]["id"] == entry
    assert entry not in [g["id"] for g in body["glossary"]]


def test_search_exact_by_english_sense_split_on_semicolon(client):
    add_source()
    entry = add_entry("内卷", pinyin="nèi juǎn", pinyin_plain="neijuan",
                      senses=("involution; rat race",))
    assert client.get("/api/search", params={"q": "rat race"}).json()["exact"]["id"] == entry
    assert client.get("/api/search", params={"q": "Involution"}).json()["exact"]["id"] == entry
    # a partial word is not an exact match
    assert client.get("/api/search", params={"q": "involution of values"}).json()["exact"] is None


def test_search_exact_absent_and_story_count_is_the_page_length(client):
    add_source()
    add_article("src-exlab", doc_id="art_only", search_text="An open weights release.")
    body = client.get("/api/search", params={"q": "weights"}).json()
    assert body["exact"] is None
    assert body["story_count"] == 1
    assert [i["id"] for i in body["items"]] == ["art_only"]


def test_search_story_count_counts_the_whole_result(client):
    add_source()
    for i in range(4):
        add_article("src-exlab", doc_id=f"art_w{i}", title_en=f"Weights {i}",
                    search_text=f"open weights sample {i}")
    body = client.get("/api/search", params={"q": "weights", "limit": 2}).json()
    assert len(body["items"]) == 2
    assert body["story_count"] == 4
    assert body["next_cursor"]


# ─────────────── search: people ───────────────

def test_search_people_hit_and_role(client):
    add_source()
    ceo = add_entity("Ada Example", name_zh="示例", profile={
        "roles": [{"role": "Founder", "org": "Old Lab", "as_of": "2024-01-01",
                   "source_url": "https://example.org/a"},
                  {"role": "CEO", "org": "Example Lab", "as_of": "2026-02-01",
                   "source_url": "https://example.org/b"}]})
    add_person_article("src-exlab", "art_ceo", entity_id=ceo, name_en="Ada Example")
    assert client.get("/api/search", params={"q": "ada example"}).json()["people"] == [
        {"id": ceo, "name_en": "Ada Example", "name_zh": "示例", "role": "CEO, Example Lab"}]


def test_search_people_role_from_intro_and_filters(client):
    add_source()
    long_sentence = ("Dr. Chen leads the Example Lab team that builds open Chinese-language models "
                     "for reasoning research and evaluates them in production every single week.")
    intro_only = add_entity("Chen Example", status="auto", profile={
        "roles": [], "background": {"text_en": long_sentence, "source_title": "Example Lab",
                                   "source_url": "https://example.org", "source_lang": "en",
                                   "summarized_by": "inkling-2-mini"}})
    add_person_article("src-exlab", "art_intro", entity_id=intro_only, name_en="Chen Example")
    people = client.get("/api/search", params={"q": "chen example"}).json()["people"]
    assert len(people) == 1
    role = people[0]["role"]
    assert role is not None and len(role) <= 80 and role.endswith("…")
    assert role.startswith("Dr. Chen leads")

    # unapproved with no intro, or approved but never published: not offered
    never = add_entity("Nora Nobody", status="unreviewed", profile={"roles": []})
    assert client.get("/api/search", params={"q": "nora"}).json()["people"] == []
    add_person_article("src-exlab", "art_unapproved", entity_id=never, name_en="Nora Nobody")
    assert client.get("/api/search", params={"q": "nora"}).json()["people"] == []

    # approved, but no current published story mentions them
    add_entity("Polly Unpublished", profile={"roles": [{"role": "Analyst"}]})
    assert client.get("/api/search", params={"q": "polly"}).json()["people"] == []

    # at most four people
    for i in range(6):
        ent = add_entity(f"Multi Example {i}", profile={"roles": [{"role": "Researcher"}]})
        add_person_article("src-exlab", f"art_m{i}", entity_id=ent, name_en=f"Multi Example {i}")
    assert len(client.get("/api/search", params={"q": "multi example"}).json()["people"]) == 4


# ─────────────── latest counts ───────────────

def test_latest_counts(client):
    add_source()
    add_article("src-exlab", doc_id="art_c1", section="models_research", forms=("news",))
    add_article("src-exlab", doc_id="art_c2", section="voices", forms=("opinion", "interview"))
    add_article("src-exlab", doc_id="art_c3", section="models_research", forms=("news",),
                published_at=_ago(days=9))            # older than the week
    add_article("src-exlab", doc_id="art_c4", withdrawn=True, section="voices",
                forms=("opinion",))                   # withdrawn
    r = client.get("/api/latest/counts")
    assert r.status_code == 200
    body = r.json()
    assert body == {"week_total": 2,
                    "by_section": {"models_research": 1, "voices": 1},
                    "by_form": {"news": 1, "opinion": 1, "interview": 1}}
    assert r.headers["cache-control"] == "public, max-age=60"


def test_latest_counts_empty_database(client):
    assert client.get("/api/latest/counts").json() == {
        "week_total": 0, "by_section": {}, "by_form": {}}


# ─────────────── glossary: seen_in, related terms, characters ───────────────

def test_glossary_seen_in_on_list_and_entry(client):
    add_source()
    entry = add_entry("开源", pinyin="kāi yuán")
    other = add_entry("词汇", pinyin="cí huì", pinyin_plain="cihui")
    add_annotated_article("src-exlab", "art_s1", entry_id=entry)
    add_annotated_article("src-exlab", "art_s2", entry_id=entry)
    gone = add_annotated_article("src-exlab", "art_s3", entry_id=entry)
    with db.conn() as c:  # a withdrawn story is not "seen"
        c.execute("UPDATE articles SET suppressed = true WHERE id = %s", (gone,))

    items = client.get("/api/glossary", params={"q": "开源"}).json()["items"]
    assert [e["seen_in"] for e in items if e["id"] == entry] == [2]
    detail = client.get(f"/api/glossary/{entry}").json()
    assert detail["seen_in"] == 2
    assert sorted(a["id"] for a in detail["related_articles"]) == ["art_s1", "art_s2"]
    assert client.get(f"/api/glossary/{other}").json()["seen_in"] == 0


def test_glossary_related_terms_same_category_then_character(client):
    add_source()
    entry = add_entry("推理", pinyin="tuī lǐ", pinyin_plain="tuili", category="technical")
    same_cat = add_entry("训练", pinyin="xùn liàn", pinyin_plain="xunlian", category="technical")
    shares = add_entry("理论物理", pinyin="lǐlùn wùlǐ", pinyin_plain="lilunwuli", category="policy")
    unrelated = add_entry("咖啡", pinyin="kāfēi", pinyin_plain="kafei", category="culture")
    add_entry("候选", pinyin="hòuxuǎn", pinyin_plain="houxuan", category="technical",
              status="candidate")  # not approved: never suggested
    detail = client.get(f"/api/glossary/{entry}").json()
    ids = [t["id"] for t in detail["related_terms"]]
    assert ids == [same_cat, shares]  # same category first, then the shared character
    assert entry not in ids and unrelated not in ids
    assert detail["related_terms"][0]["seen_in"] == 0
    assert client.get("/api/glossary/gls_missing").status_code == 404


def test_glossary_characters_with_provenance_or_absent(client):
    add_source()
    entry = add_entry("学生", pinyin="xué sheng", pinyin_plain="xuesheng")
    run = new_id("run")
    with db.conn() as c:
        c.execute(
            "INSERT INTO processing_runs (id, stage, provider, requested_model, resolved_model, "
            "started_at, outcome) VALUES (%s, 'glossary_chars', 'collective', 'inkling-2-mini', "
            "'inkling-2-mini-2026-11-01', now(), 'ok')", (run,),
        )
        c.execute(
            "INSERT INTO glossary_extras (entry_id, kind, data, run_id) VALUES (%s, 'characters', %s, %s)",
            (entry, Jsonb({
                "characters": [{"char": "学", "pinyin": "xué", "english": "to learn",
                                "words": [{"zh": "学习", "en": "to study"}]},
                               {"char": "生", "pinyin": "shēng", "english": "life; to grow",
                                "words": []}],
                "note": "Together: a person who learns — a student.",
            }), run),
        )
    detail = client.get(f"/api/glossary/{entry}").json()
    assert detail["characters"] == {
        "characters": [
            {"char": "学", "pinyin": "xué", "english": "to learn",
             "words": [{"zh": "学习", "en": "to study"}]},
            {"char": "生", "pinyin": "shēng", "english": "life; to grow", "words": []}],
        "note": "Together: a person who learns — a student.",
        "made_by": "inkling-2-mini-2026-11-01",
    }
    assert client.get("/api/glossary/" + add_entry("老师", pinyin="lǎo shī",
                                                   pinyin_plain="laoshi")).json()["characters"] is None


# ─────────────── people photo ───────────────

SAMPLE_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffd9")


def add_photo(entity_id, *, mime="image/jpeg", license_="CC BY-SA 4.0") -> None:
    with db.conn() as c:
        c.execute(
            "INSERT INTO entity_photos (entity_id, bytes, mime, width, height, license, credit, "
            "file_page_url) VALUES (%s, %s, %s, 400, 500, %s, %s, %s)",
            (entity_id, SAMPLE_JPEG, mime, license_,
             "Photo by Example Photographer / Wikimedia Commons",
             "https://commons.wikimedia.org/wiki/File:Example_photographer.jpg"),
        )


def test_people_photo_metadata_and_bytes(client):
    add_source()
    ent = add_entity("Ada Example", profile={"roles": [{"role": "CEO", "org": "Example Lab"}]})
    add_person_article("src-exlab", "art_photo", entity_id=ent, name_en="Ada Example")
    add_photo(ent)

    body = client.get(f"/api/people/{ent}").json()
    assert body["photo"] == {
        "url": f"/api/people/{ent}/photo", "license": "CC BY-SA 4.0",
        "credit": "Photo by Example Photographer / Wikimedia Commons",
        "file_page_url": "https://commons.wikimedia.org/wiki/File:Example_photographer.jpg"}

    r = client.get(f"/api/people/{ent}/photo")
    assert r.status_code == 200
    assert r.content == SAMPLE_JPEG
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "public, max-age=86400"


def test_people_without_photo(client):
    add_source()
    ent = add_entity("Ada Example", profile={"roles": []})
    add_person_article("src-exlab", "art_nophoto", entity_id=ent, name_en="Ada Example")
    assert client.get(f"/api/people/{ent}").json()["photo"] is None
    assert client.get(f"/api/people/{ent}/photo").status_code == 404
    assert client.get("/api/people/ent_never/photo").status_code == 404


def test_auto_person_with_intro_is_public_with_background(client):
    """D-033: an auto entity with a sourced intro gets a people page (shown as not yet reviewed)."""
    from psycopg.types.json import Jsonb

    from cain import db

    bg = {"text_en": "Sample Person C is a fictional researcher.", "source_title": "Example", "source_lang": "web",
          "source_url": "https://example.test/c", "summarized_by": "sample-model",
          "sources": [{"title": "Example", "url": "https://example.test/c"}]}
    with db.conn() as c:
        c.execute("INSERT INTO entities (id, kind, name_zh, name_en, profile, status) VALUES "
                  "('ent_auto_intro', 'person', '示例丙', 'Sample Person C', %s, 'auto'), "
                  "('ent_auto_bare', 'person', '示例丁', 'Sample Person D', '{}', 'auto')",
                  (Jsonb({"background": bg}),))
    res = client.get("/api/people/ent_auto_intro")
    assert res.status_code == 200
    assert res.json()["status"] == "auto"
    assert res.json()["background"]["text_en"].startswith("Sample Person C")
    assert client.get("/api/people/ent_auto_bare").status_code == 404


def test_byline_drops_urls_and_emails():
    from cain.publish.projection import byline

    assert byline(" Sample Author ") == "Sample Author"
    assert byline("https://example.test/p/author/sample") is None
    assert byline("sample@example.test") is None
    assert byline(None) is None
