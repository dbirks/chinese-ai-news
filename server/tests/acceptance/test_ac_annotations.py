"""Acceptance: glossary annotations and people cards (spec §16 AC-13..AC-17, ANN-01..08, ENT-01/04, VOC-05/06).

Every test runs the real queue and stages against the local synthetic web with the deterministic
FakeProvider: rights are ``full`` (owned fixture) so the Chinese segments the reader actually sees
are shipped together with the anchors the annotate stage stored for them.

All text is synthetic (示例…); no real people, terms or articles.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from cain import db, ids
from cain.glossary import lookup
from cain.providers import fake_generators

from .conftest import rfc822, rows, scalar

# ─────────────────────────────── synthetic content ───────────────────────────────
# Distinct Chinese paragraphs per article (identical/reordered text is a near-duplicate by design).

COMPETE_TITLE = "示例笔记：单位推理成本的三次尝试"
COMPETE_PARAS = [
    "工程师认为行业越来越内卷，VRAM 不够用，推理成本很高。",
    "他补充说，团队为了压低每一百万 token 的价格，把量化和批处理都重新调了一遍。",
    "文末提醒这些数字来自示例集群，换一批硬件就可能完全不同，不能当作结论。",
]

CODEPOINT_TITLE = "示例杂记：编码与字体的一次小检查"
CODEPOINT_PARAS = [
    "𠮷田工程师说，示例团队的竞争已经内卷到连人名用字都要换一种编码。",
    "他顺便讨论了算力的分配方式，认为调度比堆卡更能决定体验。",
    "后记里他又提到内卷，但强调这只是随口的说法。",
]

NAMES_TITLE = "示例会议记录：两位同名的发言人"
NAMES_PARAS = [
    "张示例在示例大会上介绍了新的调度方案，并回答了两个提问。",
    "会议记录还列出其他发言人，但只写了机构名称，没有写具体职务。",
    "纪要末尾说明内容与任何真实人物无关，数字均为示例。",
]

REPEAT_TITLE = "示例专栏：一个词为什么会反复出现"
REPEAT_PARAS = [
    "作者说，行业里谈论内卷的人越来越多，可真正解释内卷是什么的文章并不多。",
    "他又举了一个内卷的例子：同样的评测集，被不同团队反复刷新。",
    "专栏结尾请读者提供反例，并说明判断只基于示例样本。",
]

#: annotate-stage picks the tests inject (schemas in cain.pipeline.schemas.AnnotationPick)
NOTE_COMPETE = "Sample note: used here for escalating, self-defeating competition."
NOTE_INFER = "Sample note: in this article 推理 means serving a trained model, not logical reasoning."


def glossary_entry(form: str) -> dict[str, Any]:
    """The approved seed entry for an exact simplified form."""
    items, _ = lookup.search(form, limit=20)
    hits = [e for e in items if e["simplified"] == form]
    assert hits, f"glossary seed has no approved entry for {form!r}"
    return hits[0]


def sense_id(entry: dict[str, Any], english_prefix: str) -> str:
    """The id of this entry's sense whose English gloss starts with ``english_prefix``."""
    hits = [s for s in entry["senses"] if s["english"].lower().startswith(english_prefix.lower())]
    assert hits, f"{entry['simplified']} has no {english_prefix!r} sense: {entry['senses']}"
    return hits[0]["id"]


def script_annotate(fake, picks: list[dict[str, Any]], learning_term_ids: list[str] | None = None) -> None:
    """Queue the annotate role's answer (FIFO per schema name; one annotate call per revision)."""
    fake.script["AnnotateOutput"] = [{"picks": picks, "learning_term_ids": learning_term_ids or []}]


def script_summary_entities(fake, title: str, entities: list[dict[str, Any]]) -> None:
    """Keep the sample summary payload but pin its ``entities`` list for one article."""
    base = fake_generators.summary_output

    def gen(user, rng):
        payload = base(user, rng)
        if title[:10] in user:
            payload["entities"] = entities
        return payload

    fake.generators["StructuredSummary"] = gen


def add_person(name_zh: str, *, name_en: str | None = None, disambiguation: str | None = None) -> str:
    """Insert an approved person profile the way the editor path would (no merge by name)."""
    entity_id = ids.new_id("ent")
    with db.conn() as c:
        c.execute(
            "INSERT INTO entities (id, kind, name_en, name_zh, disambiguation, status) "
            "VALUES (%s, 'person', %s, %s, %s, 'approved')",
            (entity_id, name_en, name_zh, disambiguation),
        )
    return entity_id


def full_source(pipe, source_id: str, slug: str, title: str, paragraphs: list[str]) -> None:
    pipe.source(source_id, rights_mode="full", rights_basis="owned_fixture",
                items=[{"slug": slug, "title": title, "paragraphs": paragraphs,
                        "date": rfc822(datetime.now(UTC) - timedelta(hours=2))}])


def doc_for(client, title: str) -> dict[str, Any]:
    art = scalar("SELECT id FROM articles WHERE original_title = %s", title)
    assert art is not None, f"no article row for {title!r}"
    response = client.get(f"/api/articles/{art}")
    assert response.status_code == 200, response.text
    return response.json()


def zh_annotations(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [a for a in doc["annotations"] if a["layer"] == "zh"]


def reading_order(annotations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort anchors the way the reader meets them: by segment number, then by offset."""
    return sorted(annotations, key=lambda a: (int(a["segment_id"].lstrip("s")), a["start"]))


# ─────────────────────────────── AC-13 ───────────────────────────────


def test_ac13_normal_mode_highlights_useful_terms_and_never_acronyms(pipe, client, fake):
    """AC-13/ANN-01,03: a few useful Chinese terms get cards; the acronym in the text gets none."""
    compete, infer = glossary_entry("内卷"), glossary_entry("推理")
    script_annotate(fake, [
        {"kind": "cultural", "glossary_entry_id": compete["id"], "surface": "内卷",
         "contextual_note": NOTE_COMPETE},
        {"kind": "term", "glossary_entry_id": infer["id"], "surface": "推理",
         "contextual_note": NOTE_INFER},
    ])
    full_source(pipe, "ac13_blog", "compete", COMPETE_TITLE, COMPETE_PARAS)
    pipe.drain()

    doc = doc_for(client, COMPETE_TITLE)
    assert doc["mode"] == "full" and doc["reading"]["segments"], "the reader needs the Chinese text"
    zh_text = {s["id"]: s["zh"] for s in doc["reading"]["segments"]}
    # term cards only: people/organization names are underlined too (D-030) and are checked in test_entity_wiki
    cards = [a for a in zh_annotations(doc) if not a["learning_only"] and a["kind"] not in ("person", "organization")]
    assert {"内卷", "推理"} == {a["surface"] for a in cards}, "the two useful terms carry context cards"
    assert all(a["note"] for a in cards), "each card explains how the term is used here"
    assert {a["glossary"]["id"] for a in cards} == {compete["id"], infer["id"]}
    assert any("VRAM" in zh_text[a["segment_id"]] for a in cards if a["surface"] == "内卷"), \
        "the 内卷 card is anchored in the paragraph the reader is looking at"
    # ANN-01/03: no card for a bare acronym, however often it appears in the text
    assert "VRAM" not in {a["surface"] for a in doc["annotations"]}, "acronyms are never highlighted"
    assert scalar("SELECT count(*) FROM annotation_occurrences WHERE surface = 'VRAM'") == 0
    assert all(not a["surface"].isascii() for a in zh_annotations(doc)), \
        f"no ASCII acronym is anchored in the Chinese text: {[a['surface'] for a in zh_annotations(doc)]}"


# ─────────────────────────────── AC-14 ───────────────────────────────


def test_ac14_anchors_slice_the_shipped_text_exactly_across_an_astral_character(pipe, client, fake):
    """AC-14/ANN-02: every zh anchor slices its displayed segment exactly (𠮷 is one code point)."""
    compete = glossary_entry("内卷")
    script_annotate(fake, [{"kind": "cultural", "glossary_entry_id": compete["id"], "surface": "内卷",
                            "contextual_note": NOTE_COMPETE}])
    full_source(pipe, "ac14_blog", "codepoint", CODEPOINT_TITLE, CODEPOINT_PARAS)
    pipe.drain()

    doc = doc_for(client, CODEPOINT_TITLE)
    zh_text = {s["id"]: s["zh"] for s in doc["reading"]["segments"]}
    assert any(text.startswith("𠮷") for text in zh_text.values()), "the astral paragraph is shipped"
    annotations = zh_annotations(doc)
    assert annotations, "the repeated/overlapping candidates still produce anchors"
    for ann in annotations:
        text = zh_text[ann["segment_id"]]
        assert text[ann["start"]:ann["end"]] == ann["surface"], \
            f"anchor {ann['start']}:{ann['end']} cuts {ann['surface']!r} out of {text!r}"

    astral = next(sid for sid, text in zh_text.items() if text.startswith("𠮷"))
    hits = [a for a in annotations if a["segment_id"] == astral and a["surface"] == "内卷"]
    assert len(hits) == 1, f"expected one 内卷 anchor in the 𠮷 segment, got {hits}"
    assert hits[0]["learning_only"] is False, "the first (post-astral) occurrence gets the card"
    assert hits[0]["start"] == zh_text[astral].index("内卷"), "offsets count code points, not UTF-16 units"
    assert len([a for a in annotations if a["surface"] == "内卷"]) == 2, "the repeat keeps its own anchor"


# ─────────────────────────────── AC-15 ───────────────────────────────


def test_ac15_two_approved_people_sharing_one_chinese_name_stay_unresolved(pipe, client, fake):
    """AC-15/ENT-01,04: a shared name with two approved profiles yields a card with id null, never a merge."""
    add_person("张示例", name_en="Zhang Shili (sample lab)", disambiguation="Sample profile one: systems speaker.")
    add_person("张示例", name_en="Zhang Shili (sample fund)", disambiguation="Sample profile two: policy analyst.")
    script_summary_entities(fake, NAMES_TITLE, [{"surface": "张示例", "kind": "person", "role": "subject"}])
    full_source(pipe, "ac15_blog", "names", NAMES_TITLE, NAMES_PARAS)
    pipe.drain()

    doc = doc_for(client, NAMES_TITLE)
    cards = [c for c in doc["entities"] if c["name_zh"] == "张示例"]
    assert cards, "the mentioned person still gets a card"
    assert all(c["id"] is None for c in cards), "two same-named profiles are never merged into one id (ENT-01)"
    assert all(not c["roles"] for c in cards), "no dated role from either profile is claimed"
    mention = rows("SELECT entity_id, confidence FROM article_entities WHERE surface = '张示例'")
    assert len(mention) == 1 and mention[0]["entity_id"] is None, "the mention row stays unresolved"
    assert mention[0]["confidence"] < 0.9, "an unresolved name is not stored with resolved confidence"


# ─────────────────────────────── AC-16 ───────────────────────────────


def test_ac16_the_sense_that_fits_the_article_is_the_one_shipped(pipe, client, fake):
    """AC-16/ANN-04,07, VOC-01: 推理 ships with the inference sense; the alternative gloss stays visible."""
    infer = glossary_entry("推理")
    inference = sense_id(infer, "Inference")
    script_annotate(fake, [{"kind": "term", "glossary_entry_id": infer["id"], "sense_id": inference,
                            "surface": "推理", "contextual_note": NOTE_INFER}])
    full_source(pipe, "ac16_blog", "compete2", COMPETE_TITLE, COMPETE_PARAS)
    pipe.drain()

    doc = doc_for(client, COMPETE_TITLE)
    ann = next(a for a in zh_annotations(doc) if a["surface"] == "推理")
    assert ann["sense_id"] == inference, "the pick's sense survives validation (AC-16)"
    entry = ann["glossary"]
    assert entry["id"] == infer["id"] and len(entry["senses"]) > 1, "a multi-meaning term lists its senses"
    chosen = next(s for s in entry["senses"] if s["id"] == ann["sense_id"])
    assert chosen["english"].lower().startswith("inference")
    assert ann["note"] == NOTE_INFER, "the card explains this article's use"
    assert any(s["id"] != ann["sense_id"] for s in entry["senses"]), "the alternative reading stays visible"


# ─────────────────────────────── AC-17 ───────────────────────────────


def test_ac17_repeated_term_first_card_plus_learning_only_occurrences(pipe, client, fake):
    """AC-17/VOC-05,06, ANN-01: one context card per term; later occurrences are learning-mode only."""
    compete = glossary_entry("内卷")
    script_annotate(fake, [{"kind": "cultural", "glossary_entry_id": compete["id"], "surface": "内卷",
                            "contextual_note": NOTE_COMPETE}])
    full_source(pipe, "ac17_blog", "repeat", REPEAT_TITLE, REPEAT_PARAS)
    pipe.drain()

    doc = doc_for(client, REPEAT_TITLE)
    zh_text = {s["id"]: s["zh"] for s in doc["reading"]["segments"]}
    hits = reading_order([a for a in zh_annotations(doc) if a["surface"] == "内卷"])
    assert len(hits) >= 2, f"a repeated term should yield several occurrences, got {hits}"
    assert [a["learning_only"] for a in hits[:1]] == [False], "the first occurrence is the context card"
    assert any(a["learning_only"] for a in hits[1:]), "later occurrences are highlighted only in learning mode"
    normal = [a for a in hits if not a["learning_only"]]
    assert len(normal) == 1, "normal mode annotates an entry once (ANN-01)"
    assert (hits[0]["segment_id"], hits[0]["start"]) < (hits[-1]["segment_id"], hits[-1]["start"]), \
        "the card sits on the earlier occurrence, not an arbitrary one"
    for ann in hits:
        assert zh_text[ann["segment_id"]][ann["start"]:ann["end"]] == "内卷", "anchors stay exact slices"
