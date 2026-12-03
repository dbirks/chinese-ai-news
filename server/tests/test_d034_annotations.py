"""D-034 (owner polish pass): an underline must open something, and only where it helps.

Four reader complaints, four contracts, all with obviously synthetic content ("Example Lab", 示例…):

* a tap that answers "No context is available for X" / "Sense uncertain" — rows that cannot fill a
  card are dropped by the projection itself, so a re-publish repairs already-shipped articles;
* a person underlined in every paragraph — a name keeps **one** underline per layer, at its first
  appearance in reading order (document segment order, not id order);
* a biography for a pseudonymous interviewee — the entity_profile model answers step 0 (``notable``)
  and a "no" stores nothing and is never asked again;
* a TL;DR full of reflexive caveats — the schema keeps at most two.

Plus the two smaller D-034 contracts: entity cards carry tone-marked pinyin, and ``Voices`` is
reserved for personal blogs (``source_type = independent_blog``).
"""
from __future__ import annotations

import random
from typing import Any

import pytest
from publication_policy import legacy_publication  # noqa: F401  (fixture, used via pytestmark)

from cain import db
from cain.db import Jsonb
from cain.ids import new_id
from cain.publish import projection, snapshot

pytestmark = pytest.mark.usefixtures("legacy_publication")

# ─────────────────────────── synthetic content ───────────────────────────

PERSON = "王双"
PERSON_EN = "Wang Shuang"
BIOGRAPHY = ("Wang Shuang is a fictional researcher at Example Lab, a sample institute that exists "
             "only in this project's test data.")
CLAIM_ONE = "Example Lab says its sample model cuts inference cost by forty percent."
CLAIM_TWO = f"{PERSON_EN} says the sample numbers still need more checks."


def _segments(n: int) -> dict[int, str]:
    """n distinct sample paragraphs; paragraphs 2 and 10 both name the same person."""
    out: dict[int, str] = {}
    for i in range(1, n + 1):
        if i == 2:
            out[i] = f"{PERSON}說，示例數字還需要更多驗證，第{i}段是合成的示例文字。"
        elif i == 10:
            out[i] = f"{PERSON}在第{i}段再次出現，示例內容均為虛構。"
        else:
            out[i] = f"第{i}段是合成的示例文字，示例實驗室是虛構機構。"
    return out


SEGMENTS = _segments(12)


def _en(n: int) -> dict[int, str]:
    return {i: (f"{PERSON_EN} said the sample figures in paragraph {i} need more checks."
                if i in (2, 10) else f"Sample paragraph {i} of a synthetic report.")
            for i in range(1, n + 1)}


@pytest.fixture(autouse=True)
def _db(clean_db):
    yield clean_db


@pytest.fixture
def fake():
    """The fake model with the content-aware generators installed (D-034 step 0 included)."""
    from cain.providers import fake_generators, router

    provider = router.fake_provider()
    provider.reset()
    fake_generators.install()
    yield provider
    provider.reset()


# ─────────────────────────── row builders ───────────────────────────

def add_source(*, source_type="independent_blog", section_hint=None, name="Example Lab") -> str:
    sid = new_id("src")
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, section_hint, adapter, enabled, "
            "rights_mode, rights_basis, max_excerpt_chars, last_success_at) "
            "VALUES (%s, %s, 'https://example.org', %s, %s, 'rss', true, 'full', 'owned_fixture', 0, now())",
            (sid, name, source_type, section_hint),
        )
    return sid


def add_article(source: str, segments: dict[int, str]) -> tuple[str, str]:
    art_id, rev_id = new_id("art"), new_id("rev")
    with db.conn() as c:
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, "
            "author_name, published_at, discovered_at, language, status, current_revision_id) "
            "VALUES (%s, %s, %s, %s, %s, NULL, now(), now(), 'zh-Hans', 'enriching', %s)",
            (art_id, source, f"https://example.org/{art_id}", new_id("fp"), "示例文章", rev_id),
        )
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, "
            "extraction_scope, parser_version, rights_mode) VALUES (%s, %s, 1, %s, %s, 'full_text', "
            "'test', 'full')",
            (rev_id, art_id, new_id("hash"), "示例文章"),
        )
        for ordinal, text in segments.items():
            c.execute(
                "INSERT INTO source_segments (id, revision_id, ordinal, kind, text, text_hash) "
                "VALUES (%s, %s, %s, 'p', %s, %s)",
                (f"{rev_id}:s{ordinal}", rev_id, ordinal, text, new_id("h")),
            )
    return art_id, rev_id


def add_summary(rev_id: str, *, claims: tuple[str, ...] = (CLAIM_ONE, CLAIM_TWO)) -> str:
    run_id = new_id("run")
    sum_id = new_id("sum")
    with db.conn() as c:
        c.execute(
            "INSERT INTO processing_runs (id, stage, revision_id, provider, requested_model, "
            "started_at, completed_at, outcome) VALUES (%s, 'summarize', %s, 'fake', 'm-sum', now(), "
            "now(), 'ok')",
            (run_id, rev_id),
        )
        data = {
            "title_en": "Example Lab says its sample model cuts inference cost",
            "input_scope": "full_text",
            "tldr": [{"text": text, "claim_type": "reported_fact", "speaker": None,
                      "segment_ids": [f"s{i + 1}"]} for i, text in enumerate(claims)],
            "thesis": None, "caveats": [],
        }
        c.execute(
            "INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en, "
            "data, status) VALUES (%s, %s, %s, 1, 'full_text', %s, %s, 'passed')",
            (sum_id, rev_id, run_id, data["title_en"], Jsonb(data)),
        )
        c.execute(
            "INSERT INTO review_versions (id, target_type, target_id, reviewer_kind, reviewer, "
            "independent, scope, result) VALUES (%s, 'summary', %s, 'model', 'm-review', true, "
            "'full', 'passed')",
            (new_id("rvw"), sum_id),
        )
    return sum_id


def add_translation(rev_id: str, texts: dict[int, str]) -> str:
    run_id = new_id("run")
    trn_id = new_id("trn")
    with db.conn() as c:
        c.execute(
            "INSERT INTO processing_runs (id, stage, revision_id, provider, requested_model, "
            "started_at, completed_at, outcome) VALUES (%s, 'translate', %s, 'fake', 'm-trn', now(), "
            "now(), 'ok')",
            (run_id, rev_id),
        )
        segments = [{"id": f"t{i}", "source_segment_ids": [f"s{i}"], "text": text}
                    for i, text in texts.items()]
        c.execute(
            "INSERT INTO translation_versions (id, revision_id, run_id, version, scope, source_lang, "
            "segments, complete, status) VALUES (%s, %s, %s, 1, 'full', 'zh-Hans', %s, true, 'passed')",
            (trn_id, rev_id, run_id, Jsonb(segments)),
        )
        c.execute(
            "INSERT INTO review_versions (id, target_type, target_id, reviewer_kind, reviewer, "
            "independent, scope, result) VALUES (%s, 'translation', %s, 'model', 'm-review', true, "
            "'full', 'passed')",
            (new_id("rvw"), trn_id),
        )
    return trn_id


def add_classification(rev_id: str, *, section="models_research") -> str:
    cls_id = new_id("cls")
    with db.conn() as c:
        c.execute(
            "INSERT INTO classifications (id, revision_id, forms, section, topics, relevant, spam) "
            "VALUES (%s, %s, '{opinion}', %s, '{}', true, false)",
            (cls_id, rev_id, section),
        )
    return cls_id


def add_entity(*, kind="person", name_zh=PERSON, name_en=PERSON_EN, background=True,
               status="auto") -> str:
    """An entity; its background cites a unique sample page (one page, one entity, by contract)."""
    ent_id = new_id("ent")
    profile: dict[str, Any] = {"roles": []}
    if background:
        profile["background"] = {
            "text_en": BIOGRAPHY, "source_title": "Example Lab (sample page)",
            "source_url": f"https://example.org/about/{ent_id}", "source_lang": "web",
            "summarized_by": "collective/model-a", "sources": [],
        }
    with db.conn() as c:
        c.execute(
            "INSERT INTO entities (id, kind, name_zh, name_en, profile, status) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (ent_id, kind, name_zh, name_en, Jsonb(profile), status),
        )
    return ent_id


def add_mention(rev_id: str, surface: str, *, entity_id: str | None = None,
                note: str | None = "Quoted in the sample article.") -> str:
    ae_id = new_id("ae")
    with db.conn() as c:
        c.execute(
            "INSERT INTO article_entities (id, revision_id, entity_id, surface, role, context_note) "
            "VALUES (%s, %s, %s, %s, 'quoted', %s)",
            (ae_id, rev_id, entity_id, surface, note),
        )
    return ae_id


def add_occurrence(rev_id: str, *, artifact_type: str, artifact_id: str, segment_id: str,
                   text: str, kind: str, surface: str | None = None, entity_id: str | None = None,
                   glossary_id: str | None = None, sense_id: str | None = None,
                   note: str | None = None, uncertain: bool = False) -> str:
    surface = surface or text
    ann_id = new_id("ann")
    start = text.find(surface)
    assert start >= 0, f"{surface!r} is not in the test text"
    with db.conn() as c:
        c.execute(
            "INSERT INTO annotation_occurrences (id, revision_id, artifact_type, artifact_id, "
            "segment_id, start_cp, end_cp, surface, surface_hash, kind, glossary_entry_id, sense_id, "
            "entity_id, contextual_note, uncertain, learning_only, valid) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, false, true)",
            (ann_id, rev_id, artifact_type, artifact_id, segment_id, start, start + len(surface),
             surface, new_id("h"), kind, glossary_id, sense_id, entity_id, note, uncertain),
        )
    return ann_id


def add_glossary(*, senses: int = 1, simplified: str = "内卷") -> tuple[str, str | None]:
    entry_id = new_id("gls")
    sense_id: str | None = None
    with db.conn() as c:
        c.execute(
            "INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category) "
            "VALUES (%s, %s, 'nèijuǎn', 'neijuan', 'cultural')", (entry_id, simplified),
        )
        for ordinal in range(1, senses + 1):
            sid = new_id("sen")
            c.execute(
                "INSERT INTO glossary_senses (id, entry_id, ordinal, english, note) "
                "VALUES (%s, %s, %s, 'Involution; excessive competition', 'Sample usage note.')",
                (sid, entry_id, ordinal),
            )
            sense_id = sense_id or sid
    return entry_id, sense_id


def scalar_id(sql: str, param: str) -> str:
    with db.conn() as c:
        return c.execute(sql, (param,)).fetchone()["id"]


def publish_and_doc(article_id: str) -> dict[str, Any]:
    with db.conn() as c:
        revision = c.execute("SELECT current_revision_id AS r FROM articles WHERE id = %s",
                             (article_id,)).fetchone()["r"]
        have = c.execute("SELECT 1 FROM translation_versions WHERE revision_id = %s",
                         (revision,)).fetchone()
    if have is None:
        # D-038: nothing publishes without a complete, reviewed translation of the whole article.
        with db.conn() as c:
            segs = c.execute("SELECT ordinal FROM source_segments WHERE revision_id = %s "
                             "ORDER BY ordinal", (revision,)).fetchall()
        add_translation(revision, {row["ordinal"]: f"Sample translation {row['ordinal']}."
                                   for row in segs})
    result = snapshot.publish(article_id)
    assert result["published"], result
    with db.conn() as c:
        return c.execute("SELECT public_doc AS doc FROM publication_snapshots WHERE id = %s",
                         (result["snapshot_id"],)).fetchone()["doc"]


def zh_layers(doc: dict[str, Any], surface: str) -> list[dict[str, Any]]:
    return [a for a in doc["annotations"] if a["surface"] == surface]


# ─────────────────── the reader only gets rows that open something ───────────────────

@pytest.fixture
def shipped():
    """A full-rights article: 12 Chinese segments, their translation, two TL;DR claims."""
    src = add_source(section_hint="models_research")
    art, rev = add_article(src, SEGMENTS)
    add_summary(rev)
    add_translation(rev, _en(12))
    add_classification(rev)
    return art, rev


def test_uncertain_rows_are_dropped_end_to_end(shipped):
    """(a) A tap must never answer "sense uncertain": an uncertain row ships nothing."""
    art, rev = shipped
    entity = add_entity()
    add_mention(rev, PERSON, entity_id=entity)
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s2",
                   text=SEGMENTS[2], kind="person", surface=PERSON, entity_id=entity,
                   note="Sample note.", uncertain=True)
    assert zh_layers(publish_and_doc(art), PERSON) == []


def test_term_row_needs_a_resolved_entry_and_a_sense_or_a_note(shipped):
    """A dotted word must open a dictionary card: no sense and no note is not a card."""
    art, rev = shipped
    bare_entry, _ = add_glossary(senses=0, simplified="躺平")  # senses all removed
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s3",
                   text=SEGMENTS[3], kind="term", surface="示例", glossary_id=bare_entry,
                   sense_id=None, note="   ")
    live_entry, live_sense = add_glossary(simplified="内卷")
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s4",
                   text=SEGMENTS[4], kind="term", surface="示例", glossary_id=live_entry,
                   sense_id=live_sense, note=None)
    doc = publish_and_doc(art)
    layers = {(a["segment_id"], a["layer"]) for a in doc["annotations"]}
    assert layers == {("s4", "zh")}, "only the row with a resolvable entry and a real sense survives"
    assert doc["annotations"][0]["glossary"]["id"] == live_entry


def test_a_bare_note_row_survives_only_with_a_note(shipped):
    """A row with neither glossary nor entity is the article's own note or nothing."""
    art, rev = shipped
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s6",
                   text=SEGMENTS[6], kind="vocab", surface="示例", note="")
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s7",
                   text=SEGMENTS[7], kind="vocab", surface="示例", note="Sample: a usage note.")
    hits = zh_layers(publish_and_doc(art), "示例")
    assert [(a["segment_id"], a["note"]) for a in hits] == [("s7", "Sample: a usage note.")]


def test_a_name_without_a_background_is_not_underlined(shipped):
    """(b/c) The old "context note only" card is gone: no sourced intro → no underline at all."""
    art, rev = shipped
    entity = add_entity(background=False)
    add_mention(rev, PERSON, entity_id=entity)
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s2",
                   text=SEGMENTS[2], kind="person", surface=PERSON, entity_id=entity,
                   note="Quoted in the sample article.")
    doc = publish_and_doc(art)
    assert zh_layers(doc, PERSON) == []
    assert any(c["name_zh"] == PERSON and not c["background"] for c in doc["entities"]), \
        "the mention still shows in the entity list, only never as a dead tap in the text"


def test_a_name_is_underlined_once_per_layer_at_its_first_appearance(shipped):
    """(b) One underline per layer, on the first appearance in *reading* order.

    Segment ids sort as ``s10 < s2``, so a projection that trusted ``ORDER BY segment_id`` would
    keep paragraph 10; the document ships paragraphs in ordinal order, and that is what counts.
    """
    art, rev = shipped
    entity = add_entity()
    add_mention(rev, PERSON, entity_id=entity)
    trn = scalar_id("SELECT id FROM translation_versions WHERE revision_id = %s", rev)
    for ordinal in (10, 2):  # inserted out of reading order on purpose
        add_occurrence(rev, artifact_type="source_segment", artifact_id=rev,
                       segment_id=f"{rev}:s{ordinal}", text=SEGMENTS[ordinal], kind="person",
                       surface=PERSON, entity_id=entity, note="Quoted in the sample article.")
        add_occurrence(rev, artifact_type="translation", artifact_id=trn, segment_id=f"s{ordinal}",
                       text=_en(12)[ordinal], kind="person", surface=PERSON_EN, entity_id=entity,
                       note="Quoted in the sample article.")
    sum_id = scalar_id("SELECT id FROM summary_versions WHERE revision_id = %s", rev)
    add_occurrence(rev, artifact_type="summary", artifact_id=sum_id, segment_id="c1",
                   text=CLAIM_TWO, kind="person", surface=PERSON_EN, entity_id=entity,
                   note="Quoted in the sample article.")

    doc = publish_and_doc(art)
    layers = {(a["layer"], a["segment_id"]) for a in doc["annotations"]}
    assert layers == {("zh", "s2"), ("en", "s2"), ("summary", "c1")}, doc["annotations"]
    assert {a["entity"]["background"]["text_en"] for a in doc["annotations"]} == {
        projection.english_only(BIOGRAPHY)}
    assert {a["entity"]["name_pinyin"] for a in doc["annotations"] if a["layer"] == "zh"} == {
        "Wáng Shuāng"}



def test_a_mention_linked_to_an_entity_of_the_other_kind_is_not_underlined(shipped):
    """An organization mention resolved to a *person* entity (an app named after its developer's
    entity) would open the wrong card; it ships no underline, and the person's own mention keeps
    its first-appearance underline."""
    art, rev = shipped
    entity = add_entity()
    add_mention(rev, PERSON, entity_id=entity)
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s1",
                   text=SEGMENTS[1], kind="organization", surface="示例", entity_id=entity,
                   note="The sample app reviewed.")
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s2",
                   text=SEGMENTS[2], kind="person", surface=PERSON, entity_id=entity,
                   note="Quoted in the sample article.")
    doc = publish_and_doc(art)
    names = [(a["kind"], a["segment_id"]) for a in doc["annotations"] if a.get("entity")]
    assert names == [("person", "s2")], doc["annotations"]

# ─────────────────────────── pinyin on the card ───────────────────────────

def test_entity_cards_carry_tone_marked_pinyin(shipped):
    """D-034: the card says how to say the name; a Latin name gets nothing invented."""
    art, rev = shipped
    person = add_entity(name_zh="王双", name_en=PERSON_EN)
    lab = add_entity(kind="organization", name_zh="字节跳动", name_en="ByteDance (sample)")
    add_mention(rev, "王双", entity_id=person)
    add_mention(rev, "字节跳动", entity_id=lab)
    add_mention(rev, "OpenAI")  # unresolved and Latin: no pinyin
    cards = {c["name_zh"]: c for c in publish_and_doc(art)["entities"]}
    assert cards["王双"]["name_pinyin"] == "Wáng Shuāng"
    assert cards["字节跳动"]["name_pinyin"] == "Zìjié Tiàodòng"
    assert cards["OpenAI"]["name_pinyin"] is None


def test_pinyin_helper_never_invents_a_reading():
    assert projection.name_pinyin("王双", "person") == "Wáng Shuāng"
    assert projection.name_pinyin("张三丰", "person") == "Zhāng Sānfēng"
    assert projection.name_pinyin("欧阳夏丹", "person") == "Ōuyáng Xiàdān"
    assert projection.name_pinyin("字节跳动", "organization") == "Zìjié Tiàodòng"
    assert projection.name_pinyin("OpenAI", "organization") is None
    assert projection.name_pinyin("𠮷田", "person") is None  # pypinyin cannot read 𠮷: no fake reading
    assert projection.name_pinyin(None) is None


def test_a_latin_gloss_is_cut_from_the_chinese_name_and_the_pinyin_follows():
    """Live case: "凯文·艾莫兹（Kévin Aymoz）" showed the gloss and no pinyin on the person card."""
    assert projection.clean_name_zh("凯文·艾莫兹（Kévin Aymoz）") == "凯文·艾莫兹"
    assert projection.clean_name_zh("示例实验室 (Sample Lab)") == "示例实验室"
    assert projection.clean_name_zh("OpenAI") == "OpenAI"  # nothing Han left to keep: unchanged
    assert projection.clean_name_zh("王双（示例）") == "王双（示例）"  # a Chinese aside is not a gloss
    assert projection.name_pinyin("凯文·艾莫兹（Kévin Aymoz）", "person") == "Kǎiwén Àimòzī"


# ─────────────────────────── section: Voices = personal blogs ───────────────────────────

@pytest.mark.parametrize("source_type, hint, expected", [
    ("journalism", "industry_society", "industry_society"),  # the source's own section wins
    ("podcast", "models_research", "models_research"),
    ("community", "voices", "industry_society"),             # a voices hint is no help
    ("journalism", None, "industry_society"),                # no hint at all
    ("independent_blog", "industry_society", "voices"),      # a blog stays in Voices
])
def test_voices_requires_a_personal_blog(source_type, hint, expected):
    """D-034: the screener files an opinion piece as voices; only a personal blog may keep it."""
    src = add_source(source_type=source_type, section_hint=hint)
    art, rev = add_article(src, {1: "示例評論文章，內容均為虛構。"})
    add_summary(rev)
    add_classification(rev, section="voices")
    assert publish_and_doc(art)["section"] == expected


def test_other_sections_are_the_screener_regardless_of_source_type():
    src = add_source(source_type="journalism", section_hint="voices")
    art, rev = add_article(src, {1: "示例報導，內容均為虛構。"})
    add_summary(rev)
    add_classification(rev, section="open_source")
    assert publish_and_doc(art)["section"] == "open_source"


def test_an_editor_override_to_voices_is_never_moved():
    """CLS-01 vs D-034: the rule re-files the *screener's* guess; a human decision stands."""
    src = add_source(source_type="journalism", section_hint="industry_society")
    art, rev = add_article(src, {1: "示例報導，內容均為虛構。"})
    add_summary(rev)
    cls_id = add_classification(rev, section="models_research")
    with db.conn() as c:  # the editor files it in Voices; the screener never said so
        c.execute("UPDATE classifications SET override = %s WHERE id = %s",
                  (Jsonb({"section": "voices"}), cls_id))
    assert publish_and_doc(art)["section"] == "voices", "the override wins over the D-034 rule"


# ─────────────────────────── notable names only ───────────────────────────

def test_notable_no_stores_no_background_and_is_not_asked_again(fake, monkeypatch):
    """(c) A pseudonymous interviewee gets no bio, no underline, and no repeat lookup."""
    from cain.entities import websearch
    from cain.jobs.queue import Job
    from cain.pipeline import profile_entities, registry

    registry.load_all()
    monkeypatch.setattr(profile_entities, "_sources", lambda mention, title: (None, [
        websearch.Result(title="Sample page", url="https://example.org/sample",
                         snippet="A synthetic sample page.")]))

    src = add_source()
    pseudonym = "小雨"
    art, rev = add_article(src, {1: f"化名「{pseudonym}」的受訪者在示例文章中說，示例內容均為虛構。"})
    add_summary(rev, claims=("A person interviewed under a pseudonym makes a sample point.",))
    add_classification(rev)
    with db.conn() as c:
        c.execute(
            "INSERT INTO article_entities (id, revision_id, surface, role, context_note) "
            "VALUES (%s, %s, %s, 'quoted', %s)",
            (new_id("ae"), rev, pseudonym, f"化名「{pseudonym}」受訪"),
        )
        c.execute(
            "INSERT INTO annotation_occurrences (id, revision_id, artifact_type, artifact_id, "
            "segment_id, start_cp, end_cp, surface, surface_hash, kind, contextual_note, uncertain, "
            "learning_only, valid) VALUES (%s, %s, 'source_segment', %s, %s, 3, 5, %s, %s, 'person', "
            "%s, false, false, true)",
            (new_id("ann"), rev, rev, f"{rev}:s1", pseudonym, new_id("h"), f"化名「{pseudonym}」"),
        )

    def handle() -> dict[str, Any]:
        return profile_entities.handle(Job(
            id=0, kind="profile_entities", payload={"article_id": art, "revision_id": rev},
            resource="model:flash", priority=40, attempts=1, max_attempts=3,
            idempotency_key=f"profile-{new_id('x')}", lease_owner="test"))

    assert handle()["not_notable"] == 1
    with db.conn() as c:
        assert c.execute("SELECT count(*) AS n FROM entities").fetchone()["n"] == 0
        status = c.execute("SELECT profile_status FROM article_entities WHERE revision_id = %s",
                           (rev,)).fetchone()["profile_status"]
        runs_sql = "SELECT count(*) AS n FROM processing_runs WHERE stage = 'profile_entities'"
        assert c.execute(runs_sql).fetchone()["n"] == 1
    assert status == "not_notable"

    handle()  # the next run leaves the answered name alone: no second model call
    with db.conn() as c:
        assert c.execute("SELECT count(*) AS n FROM processing_runs WHERE stage = 'profile_entities'"
                         ).fetchone()["n"] == 1
    doc = publish_and_doc(art)
    assert doc["annotations"] == [], "a pseudonym is never underlined"
    assert all(not c["background"] for c in doc["entities"])


def test_the_article_context_reaches_the_profile_prompt(fake, monkeypatch):
    """The model can only refuse a pseudonym if the article's own sentence is in front of it."""
    from cain.entities import websearch
    from cain.pipeline import profile_entities, registry

    registry.load_all()
    monkeypatch.setattr(profile_entities, "_sources", lambda mention, title: (None, [
        websearch.Result(title="Sample page", url="https://example.org/sample",
                         snippet="A synthetic sample page.")]))
    seen: list[str] = []
    queued = list(fake.script.get("EntityProfileOutput") or [])
    base = fake.generators["EntityProfileOutput"]

    def gen(user, rng):
        seen.append(user)
        return base(user, rng)

    fake.generators["EntityProfileOutput"] = gen
    fake.script["EntityProfileOutput"] = queued or []

    src = add_source()
    art, rev = add_article(src, {1: "化名「小雨」的受訪者說，示例內容均為虛構。"})
    add_summary(rev, claims=("A pseudonymous interviewee makes a sample point.",))
    add_classification(rev)
    add_mention(rev, "小雨", entity_id=None, note="化名受訪。")
    add_occurrence(rev, artifact_type="source_segment", artifact_id=rev, segment_id=f"{rev}:s1",
                   text="化名「小雨」的受訪者說，示例內容均為虛構。", kind="person", surface="小雨",
                   note="化名受訪。")
    from cain.jobs.queue import Job

    out = profile_entities.handle(Job(
        id=0, kind="profile_entities", payload={"article_id": art, "revision_id": rev},
        resource="model:flash", priority=40, attempts=1, max_attempts=3,
        idempotency_key=f"profile-{new_id('x')}", lease_owner="test"))
    assert out["not_notable"] == 1
    assert seen and "化名" in seen[0], "the article's own sentence about the name is passed to the model"


def test_fake_model_refuses_a_pseudonym_but_profiles_anybody_else():
    """The fake answers step 0 from the article's own words, which is what the tests rely on."""
    from cain.providers import fake_generators as fg

    refused = fg.entity_profile_output("Name in the article: 化名「王雙」", random.Random(1))
    assert refused["notable"] == "no" and refused["summary_en"] == ""
    english = fg.entity_profile_output('{"context_sentence": "speaks under a pseudonym"}',
                                       random.Random(1))
    assert english["notable"] == "no"
    allowed = fg.entity_profile_output("Name in the article: 王雙", random.Random(1))
    assert allowed["notable"] == "yes"


def test_entity_profile_output_defaults_to_notable_for_old_answers():
    """v1–v3 payloads stay valid: a missing step-0 answer means "yes", not "no"."""
    from cain.pipeline.schemas import EntityProfileOutput

    old = EntityProfileOutput.model_validate({"same_entity": "yes", "summary_en": "Sample intro."})
    assert old.notable == "yes" and old.notable_reason is None
    refused = EntityProfileOutput.model_validate({"same_entity": "yes", "summary_en": "",
                                                 "notable": "no", "notable_reason": "化名受訪"})
    assert refused.notable == "no"


# ─────────────────────────── caveats ───────────────────────────

def test_caveats_are_clipped_to_two():
    """(d) The TL;DR's caveats are the author's own, at most two — the schema enforces the cap."""
    from cain.pipeline.schemas import StructuredSummary

    payload = {
        "title_en": "Sample headline", "input_scope": "full_text",
        "tldr": [{"text": "Sample point.", "claim_type": "reported_fact"}],
        "thesis": None, "caveats": ["one", "two", "three", "  ", "four"],
    }
    assert StructuredSummary.model_validate(payload).caveats == ["one", "two"]


def test_fake_summary_emits_at_most_two_caveats():
    from cain.providers import fake_generators as fg

    user = "\n".join(f"[s{i}] (p) 但这只是示例，尚未验证。" for i in range(1, 8))
    payload = fg.summary_output(user, random.Random(1))
    assert len(payload["caveats"]) == 2
