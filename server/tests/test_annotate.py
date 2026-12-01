"""``annotate``: glossary occurrences, entity mentions, people cards (ANN, ENT, VOC, AC-13..16).

Everything is built from obviously synthetic fixture text (示例 / Example Lab / example.test); the
glossary is a handful of hand-written entries rather than the production seed, so the expectations
below are about our own anchoring rules, not about seed content. No network: the fake provider is
scripted per test (``CAIN_LLM_PROVIDER=fake`` comes from conftest). Summary/translation versions are
created directly — the upstream stages belong to other workers.

Covers ANN-01/02/07/08, ENT-01/03/04, VOC-05/06 (data side), AC-13/14/15/16 at data level.
"""
from __future__ import annotations

import contextlib
import hashlib
import re
from typing import Any

import pytest
from publication_policy import legacy_publication  # noqa: F401  (fixture, used via pytestmark)

from cain import db
from cain.db import Jsonb
from cain.entities import resolve as entity_resolve
from cain.glossary import annotator, lookup
from cain.ids import new_id
from cain.pipeline import annotate, registry
from cain.providers import router

#: The annotation tests publish summary_only cards to reach a document; ADR 0005's completeness
#: policy is exercised in test_full_publish.py.
pytestmark = pytest.mark.usefixtures("legacy_publication")

# ─────────────────────────── synthetic content ───────────────────────────

SEG_MAIN = "工程师认为行业越来越内卷，VRAM 不够用，推理成本很高。"
TLDR_TEXT = "Engineers say the industry is competing harder while inference costs stay high."
TLDR_TEXT_2 = "李明 said the sample model still needs more memory."
AUTHOR = "示例作者"


@pytest.fixture(autouse=True)
def _handlers():
    registry.load_all()


@pytest.fixture(autouse=True)
def fake():
    fake = router.fake_provider()
    fake.reset()
    yield fake
    fake.reset()


@pytest.fixture(autouse=True)
def _db(fake, clean_db):
    lookup.invalidate_cache()
    yield
    lookup.invalidate_cache()


# ─────────────────────────── row builders ───────────────────────────


@contextlib.contextmanager
def _conn():
    """A read connection for helpers that take one (same context-manager contract as ``db.conn``)."""
    with db.conn() as c:
        yield c


def _snapshot_doc(snapshot_id: str) -> dict[str, Any]:
    with db.conn() as c:
        return c.execute("SELECT public_doc FROM publication_snapshots WHERE id = %s",
                         (snapshot_id,)).fetchone()["public_doc"]


def add_glossary(simplified: str, senses: list[tuple[str, str]], *, category: str = "technical",
                 traditional: str | None = None) -> dict[str, Any]:
    """One approved entry with senses ``[(english, sense_id), …]``; returns {id, senses:[…]}."""
    entry_id = new_id("gls")
    with db.conn() as c:
        c.execute(
            "INSERT INTO glossary_entries (id, simplified, traditional, pinyin, pinyin_plain, category) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (entry_id, simplified, traditional, "pīnyīn", "pinyin", category),
        )
        for ordinal, (english, sense_id) in enumerate(senses, start=1):
            c.execute(
                "INSERT INTO glossary_senses (id, entry_id, ordinal, english) VALUES (%s, %s, %s, %s)",
                (sense_id, entry_id, ordinal, english),
            )
    lookup.invalidate_cache()  # the trie cache is per-process; never trust it across tests
    return {"id": entry_id, "senses": [s for _e, s in senses]}


def add_article(*, segments: dict[int, str], rights_mode: str = "summary_only",
                author: str | None = AUTHOR, status: str = "enriching") -> tuple[str, str]:
    art_id, rev_id = new_id("art"), new_id("rev")
    sid = new_id("src")
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, enabled, rights_mode, "
            "rights_basis, max_excerpt_chars) VALUES (%s, 'Example Lab', 'https://example.test', "
            "'independent_blog', 'rss', true, %s, 'owned_fixture', 400)",
            (sid, "excerpt" if rights_mode in ("excerpt", "full") else rights_mode),
        )
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, "
            "author_name, language, status, current_revision_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, 'zh-Hans', %s, %s)",
            (art_id, sid, f"https://example.test/{art_id}", new_id("fp"), "示例文章", author,
             status, rev_id),
        )
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, "
            "extraction_scope, parser_version, rights_mode) VALUES (%s, %s, 1, %s, '示例文章', "
            "'full_text', 'test', %s)",
            (rev_id, art_id, hashlib.sha256(rev_id.encode()).hexdigest()[:16], rights_mode),
        )
        for ordinal, spec in segments.items():
            kind, text = spec if isinstance(spec, tuple) else ("p", spec)
            c.execute(
                "INSERT INTO source_segments (id, revision_id, ordinal, kind, text, text_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (f"{rev_id}:s{ordinal}", rev_id, ordinal, kind, text,
                 hashlib.sha256(text.encode()).hexdigest()[:16]),
            )
    return art_id, rev_id


def add_summary(rev_id: str, *, claims: list[dict[str, Any]], entities: list[dict[str, Any]] | None = None,
                status: str = "passed", version: int = 1) -> str:
    """A summary_versions row + its own processing_runs row (upstream stages are not ours)."""
    with db.conn() as c:
        run_id = c.execute(
            "INSERT INTO processing_runs (id, stage, revision_id, provider, requested_model, "
            "started_at, completed_at, outcome) VALUES (%s, 'summarize', %s, 'fake', 'm-sum', now(), "
            "now(), 'ok') RETURNING id",
            (new_id("run"), rev_id),
        ).fetchone()["id"]
        sum_id = new_id("sum")
        data: dict[str, Any] = {
            "title_en": "Sample: engineers describe a harder market", "input_scope": "full_text",
            "tldr": claims, "thesis": None, "caveats": ["Sample fixture data."],
            "entities": entities or [], "topics": [], "event_candidates": [],
        }
        c.execute(
            "INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en, "
            "data, status) VALUES (%s, %s, %s, %s, 'full_text', %s, %s, %s)",
            (sum_id, rev_id, run_id, version, data["title_en"], Jsonb(data), status),
        )
    return sum_id


def add_entity(name_zh: str | None = None, *, name_en: str | None = None, kind: str = "person",
               status: str = "approved", aliases: list[str] | None = None) -> str:
    ent_id = new_id("ent")
    with db.conn() as c:
        c.execute(
            "INSERT INTO entities (id, kind, name_en, name_zh, aliases, profile, status) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (ent_id, kind, name_en, name_zh, aliases or [], Jsonb({"roles": []}), status),
        )
    return ent_id


def add_translation(rev_id: str, *, segments: list[dict[str, Any]], status: str = "passed") -> str:
    with db.conn() as c:
        run_id = c.execute(
            "INSERT INTO processing_runs (id, stage, revision_id, provider, requested_model, "
            "started_at, completed_at, outcome) VALUES (%s, 'translate', %s, 'fake', 'm-trn', now(), "
            "now(), 'ok') RETURNING id",
            (new_id("run"), rev_id),
        ).fetchone()["id"]
        trn_id = new_id("trn")
        c.execute(
            "INSERT INTO translation_versions (id, revision_id, run_id, version, scope, source_lang, "
            "segments, complete, status) VALUES (%s, %s, %s, 1, 'full', 'zh-Hans', %s, true, %s)",
            (trn_id, rev_id, run_id, Jsonb(segments), status),
        )
        if status == "passed":  # VER-06: the gate only shows a translation with a passing review
            c.execute(
                "INSERT INTO review_versions (id, target_type, target_id, reviewer_kind, reviewer, "
                "independent, scope, result) VALUES (%s, 'translation', %s, 'model', 'm-review', true, "
                "'full', 'passed')",
                (new_id("rvw"), trn_id),
            )
    return trn_id


def claim(text: str, *, speaker: str | None = None, segment_ids: list[str] | None = None) -> dict[str, Any]:
    return {"text": text, "claim_type": "reported_fact", "speaker": speaker,
            "segment_ids": segment_ids or ["s1"]}


def job(art_id: str, rev_id: str) -> Any:
    from cain.jobs.queue import Job

    return Job(id=0, kind="annotate", payload={"article_id": art_id, "revision_id": rev_id},
               resource="model:flash", priority=50, attempts=1, max_attempts=5,
               idempotency_key=f"annotate-{new_id('x')}", lease_owner="test")


def rows(table: str, **where: Any) -> list[dict[str, Any]]:
    clause = " AND ".join(f"{k} = %s" for k in where) or "TRUE"
    order = {"jobs": "id", "article_entities": "role, surface",
             "annotation_occurrences": "artifact_type, segment_id, start_cp"}.get(
                 table, "started_at, id")
    with db.conn() as c:
        return [dict(r) for r in c.execute(
            f"SELECT * FROM {table} WHERE {clause} ORDER BY {order}", tuple(where.values())).fetchall()]


def valid(rev_id: str, **where: Any) -> list[dict[str, Any]]:
    extra = f" AND {' AND '.join(f'{k} = %s' for k in where)}" if where else ""
    with db.conn() as c:
        return [dict(r) for r in c.execute(
            f"SELECT * FROM annotation_occurrences WHERE revision_id = %s AND valid{extra} "
            "ORDER BY artifact_type, segment_id, start_cp", (rev_id, *tuple(where.values()))).fetchall()]


def pick(entry: dict[str, Any], *, sense: str | None = None, surface: str | None = None,
         kind: str = "term", note: str | None = None, uncertain: bool = False) -> dict[str, Any]:
    return {"kind": kind, "glossary_entry_id": entry["id"], "sense_id": sense,
            "surface": surface if surface is not None else "", "contextual_note": note,
            "uncertain": uncertain}


# ─────────────────────────── ANN-01/02/13: term occurrences ───────────────────────────


def test_normal_terms_are_anchored_and_acronyms_are_not(fake):
    """ANN-01/02/AC-13: 内卷 + 推理 get cards with exact offsets; VRAM never does."""
    neijuan = add_glossary("内卷", [("Involution; excessive competition", "sns_nj")], category="cultural")
    tuili = add_glossary("推理", [("[Inference] running a trained model", "sns_inf"),
                                  ("Reasoning; deduction", "sns_rea")])
    art, rev = add_article(segments={1: SEG_MAIN})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    fake.script["AnnotateOutput"] = [{"picks": [
        pick(neijuan, kind="cultural", note="Sample: used for competitive pressure."),
        pick(tuili, sense="sns_inf", note="Sample: model inference cost."),
    ], "learning_term_ids": []}]

    out = annotate.handle(job(art, rev))
    assert out["annotations_normal"] == 2
    occs = valid(rev, artifact_type="source_segment")
    surfaces = {o["surface"] for o in occs if not o["learning_only"]}
    assert surfaces == {"内卷", "推理"}
    assert "VRAM" not in {o["surface"] for o in occs}  # not in the glossary, never a Latin acronym card
    with _conn() as conn:
        texts = annotator.segment_texts(rev, conn=conn)
    for occ in occs:
        assert texts[occ["segment_id"]][occ["start_cp"]:occ["end_cp"]] == occ["surface"]
        assert occ["surface_hash"] == hashlib.sha256(occ["surface"].encode()).hexdigest()
    cultural = next(o for o in occs if o["surface"] == "内卷")
    assert cultural["kind"] == "cultural" and cultural["glossary_entry_id"] == neijuan["id"]
    assert cultural["sense_id"] == "sns_nj"
    assert cultural["contextual_note"].startswith("Sample:")


def test_first_occurrence_is_normal_repeats_are_learning_only(fake):
    """ANN-01/08 + VOC-05: one context card; later occurrences exist for learning mode only."""
    tuili = add_glossary("推理", [("Inference", "sns_inf")])
    seg = "推理很重要。团队说推理成本下降，但推理仍受显存限制。"
    xiancun = add_glossary("显存", [("Video memory; VRAM", "sns_vram")])
    art, rev = add_article(segments={1: seg})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    fake.script["AnnotateOutput"] = [{"picks": [pick(tuili, sense="sns_inf")],
                                      "learning_term_ids": [xiancun["id"]]}]

    annotate.handle(job(art, rev))
    occs = valid(rev, artifact_type="source_segment")
    normal = [o for o in occs if not o["learning_only"]]
    learning = [o for o in occs if o["learning_only"]]
    assert [o["surface"] for o in normal if o["surface"] == "推理"] == ["推理"]
    assert normal[0]["start_cp"] == 0  # first meaningful occurrence wins (ANN-01)
    tuili_learning = [o for o in learning if o["surface"] == "推理"]
    assert len(tuili_learning) == 2  # occurrences 2 and 3 are available in Mandarin-highlight mode
    assert {o["surface"] for o in tuili_learning} == {"推理"}
    assert any(o["surface"] == "显存" for o in learning)  # learning_term_ids become highlights
    with _conn() as conn:
        texts = annotator.segment_texts(rev, conn=conn)
    for occ in learning:
        assert texts[occ["segment_id"]][occ["start_cp"]:occ["end_cp"]] == occ["surface"]


def test_surrogate_pair_text_keeps_code_point_offsets(fake):
    """ANN-02/AC-14: 𠮷 (U+20BB7, a surrogate pair in UTF-16) before the term must not shift offsets."""
    neijuan = add_glossary("内卷", [("Involution", "sns_nj")], category="cultural")
    seg = "𠮷田说，行业越来越内卷。"
    art, rev = add_article(segments={1: seg})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    fake.script["AnnotateOutput"] = [{"picks": [pick(neijuan, kind="cultural", sense="sns_nj")], "learning_term_ids": []}]

    annotate.handle(job(art, rev))
    occ = next(o for o in valid(rev, artifact_type="source_segment") if o["surface"] == "内卷")
    assert occ["start_cp"] == seg.index("内卷")  # code points, not UTF-16 units
    assert seg[occ["start_cp"]:occ["end_cp"]] == "内卷"
    assert occ["end_cp"] - occ["start_cp"] == 2
    # …and the byte/UTF-16 view really is different here, so the assertion above is not vacuous.
    assert len(seg.encode("utf-16-le")) // 2 != len(seg)


def test_overlapping_candidates_longest_wins():
    """ANN-08: 大语言模型 vs 语言模型 — the longest meaningful expression is annotated."""
    add_glossary("开源", [("Open source", "sns_open")])
    big = add_glossary("大语言模型", [("Large language model", "sns_big")])
    small = add_glossary("语言模型", [("Language model", "sns_small")])
    seg = "团队在开源大语言模型上做了微调。"
    _, rev = add_article(segments={1: seg})
    with db.conn() as c:
        cands = annotator.candidates(rev, conn=c)
    by_surface = {cd["surface"] for cd in cands}
    entry_ids = {cd["entry_id"] for cd in cands}
    assert "大语言模型" in by_surface and big["id"] in entry_ids
    assert "语言模型" not in by_surface and small["id"] not in entry_ids  # nested: no second card
    assert "开源" in by_surface  # the non-overlapping neighbour survives
    # deconflict directly: overlapping spans, longest survives, ties go to the earliest (ANN-08)
    text = "开源大语言模型"
    a = annotator.occurrence(revision_id=rev, artifact_type="source_segment", artifact_id=rev,
                             segment_id=f"{rev}:s1", text=text, start=0, end=2, surface="开源",
                             kind="term", glossary_entry_id=big["id"])
    b = annotator.occurrence(revision_id=rev, artifact_type="source_segment", artifact_id=rev,
                             segment_id=f"{rev}:s1", text=text, start=2, end=7, surface="大语言模型",
                             kind="term", glossary_entry_id=big["id"])
    cc = annotator.occurrence(revision_id=rev, artifact_type="source_segment", artifact_id=rev,
                              segment_id=f"{rev}:s1", text=text, start=3, end=7, surface="语言模型",
                              kind="term", glossary_entry_id=small["id"])
    kept = annotator.deconflict([a, cc, b])
    assert [o["surface"] for o in kept] == ["开源", "大语言模型"]
    assert [o["start_cp"] for o in kept] == [0, 2]


def test_model_inventions_are_dropped_not_repaired(fake):
    """ANN-07: an unknown entry id or a surface that is not in the text produces no anchor."""
    tuili = add_glossary("推理", [("Inference", "sns_inf")])
    art, rev = add_article(segments={1: SEG_MAIN})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    fake.script["AnnotateOutput"] = [{"picks": [
        {"kind": "term", "glossary_entry_id": "gls_does_not_exist", "sense_id": None,
         "surface": "内卷", "contextual_note": "invented", "uncertain": False},
        {"kind": "term", "glossary_entry_id": tuili["id"], "sense_id": None,
         "surface": "不存在词", "contextual_note": "wrong surface", "uncertain": False},
    ], "learning_term_ids": ["gls_nope"]}]

    out = annotate.handle(job(art, rev))
    assert out["annotations_normal"] == 0
    src = valid(rev, artifact_type="source_segment")
    assert [o for o in src if not o["learning_only"]] == []
    # the term really is in the text, so it still exists as a (sense-less) learning highlight
    assert any(o["surface"] == "推理" and o["learning_only"] for o in src)
    assert all(o["contextual_note"] != "invented" for o in src)


def test_code_segments_are_never_annotated(fake):
    neijuan = add_glossary("内卷", [("Involution", "sns_nj")], category="cultural")
    art, rev = add_article(segments={1: ("code", "内卷 = involution  # 内卷"), 2: "正文里的内卷值得注释。"})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    fake.script["AnnotateOutput"] = [{"picks": [pick(neijuan, kind="cultural", sense="sns_nj")], "learning_term_ids": []}]

    annotate.handle(job(art, rev))
    occs = [o for o in valid(rev, artifact_type="source_segment") if o["surface"] == "内卷"]
    assert {o["segment_id"] for o in occs} == {f"{rev}:s2"}


def test_density_cap_scales_with_length():
    """ANN-08: ~10 on a typical article, +1 per 1500 chars, never above 16."""
    assert annotator.density_cap(0) == 10
    assert annotator.density_cap(1499) == 10
    assert annotator.density_cap(1500) == 11
    assert annotator.density_cap(4500) == 13
    assert annotator.density_cap(500_000) == 16


def test_occurrence_guard_rejects_any_imperfect_span():
    """ANN-02: a span that does not slice to the surface is refused, never clipped."""
    base = {"revision_id": "rev_1", "artifact_type": "source_segment", "artifact_id": "rev_1",
            "segment_id": "rev_1:s1", "text": "内卷很严重", "surface": "内卷", "kind": "term"}
    assert annotator.occurrence(**{**base, "start": 0, "end": 2}) is not None
    assert annotator.occurrence(**{**base, "start": 1, "end": 3}) is None  # wrong text
    assert annotator.occurrence(**{**base, "start": 3, "end": 9}) is None  # out of range
    assert annotator.occurrence(**{**base, "start": 1, "end": 1}) is None  # empty
    assert annotator.occurrence(**{**base, "start": -1, "end": 1}) is None


# ─────────────────────────── ANN-04/05: translation + summary layers ───────────────────────────


def test_translation_layer_anchors_only_on_a_real_gloss_match(fake):
    """ANN-02: a Chinese term maps to the English text only when a dictionary gloss appears there."""
    tuili = add_glossary("推理", [("Inference", "sns_inf")])
    art, rev = add_article(segments={1: "推理成本很高。", 2: "团队讨论了推理的边界。"}, rights_mode="excerpt")
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    add_translation(rev, segments=[
        {"id": "t1", "source_segment_ids": ["s1"], "text": "Inference cost stays high."},
        {"id": "t2", "source_segment_ids": ["s2"], "text": "The team discussed something else entirely."},
    ])
    fake.script["AnnotateOutput"] = [{"picks": [pick(tuili, sense="sns_inf")], "learning_term_ids": []}]

    out = annotate.handle(job(art, rev))
    occs = valid(rev, artifact_type="translation")
    assert len(occs) == 1  # s2's translation has no gloss → skipped, never guessed
    occ = occs[0]
    assert occ["surface"] == "Inference"
    assert occ["sense_id"] == "sns_inf" and occ["glossary_entry_id"] == tuili["id"]
    assert out["translation_id"] is not None and occ["artifact_id"] == out["translation_id"]
    assert occ["segment_id"] == "s1"


def test_translation_layer_skips_acronym_glosses_and_respects_word_bounds(fake):
    """ANN-01/02: the English anchor needs a real gloss; a bare acronym is never underlined."""
    xiancun = add_glossary("显存", [("Video memory; VRAM", "sns_vram")])
    art, rev = add_article(segments={1: "显存不够，只能量化。", 2: "显存已经用完了。"}, rights_mode="excerpt")
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    add_translation(rev, segments=[
        {"id": "t1", "source_segment_ids": ["s1"], "text": "The video memory is short, so we quantize."},
        {"id": "t2", "source_segment_ids": ["s2"], "text": "VRAM is completely full."},
    ])
    fake.script["AnnotateOutput"] = [{"picks": [pick(xiancun, sense="sns_vram")], "learning_term_ids": []}]

    annotate.handle(job(art, rev))
    occs = valid(rev, artifact_type="translation")
    assert len(occs) == 1  # the first occurrence anchors; its English carries a real gloss
    assert occs[0]["surface"] == "video memory" and occs[0]["segment_id"] == "s1"
    assert occs[0]["glossary_entry_id"] == xiancun["id"]
    learning = [o for o in valid(rev, artifact_type="source_segment") if o["learning_only"]]
    assert [o["segment_id"] for o in learning] == [f"{rev}:s2"]  # repeats stay Chinese-only
    assert re.search(r"(?<!\w)video(?!\w)", "Videos everywhere", re.IGNORECASE) is None


def test_person_names_are_annotated_in_the_summary(fake):
    """AC-15/ENT-03 data level: a resolved person gets a summary-layer card, no invented bio."""
    ent = add_entity("李明", name_en="Li Ming")
    art, rev = add_article(segments={1: "李明说示例模型还需要更多显存。"})
    add_summary(rev, claims=[claim(TLDR_TEXT), claim(TLDR_TEXT_2, speaker="李明")],
                entities=[{"surface": "李明", "kind": "person", "role": "quoted"}])
    fake.script["AnnotateOutput"] = [{"picks": [
        {"kind": "person", "glossary_entry_id": None, "sense_id": None, "surface": "李明",
         "contextual_note": "Described in the sample article as the speaker.", "uncertain": False},
    ], "learning_term_ids": []}]

    out = annotate.handle(job(art, rev))
    occs = valid(rev, artifact_type="summary")
    assert len(occs) == 1
    occ = occs[0]
    assert occ["segment_id"] == "c1" and occ["surface"] == "李明"
    assert occ["kind"] == "person" and occ["entity_id"] == ent
    claims = [TLDR_TEXT, TLDR_TEXT_2]
    assert claims[int(occ["segment_id"][1:])][occ["start_cp"]:occ["end_cp"]] == occ["surface"]
    assert out["annotations_summary"] == 1


def test_uncertain_and_empty_note_picks_are_never_anchored(fake):
    """D-034: a hedged pick or a name with no note is dropped before anything is stored.

    The prompt asks the model for certainty (annotate.v2); the code does not trust it — an
    occurrence is what makes a word tappable, and a tap must open something.
    """
    tuili = add_glossary("推理", [("Inference", "sns_inf")])
    art, rev = add_article(segments={1: "李明说，示例模型还需要更多显存，推理成本也高。"})
    add_summary(rev, claims=[claim(TLDR_TEXT), claim(TLDR_TEXT_2, speaker="李明")],
                entities=[{"surface": "李明", "kind": "person", "role": "quoted"}])
    fake.script["AnnotateOutput"] = [{"picks": [
        {"kind": "person", "glossary_entry_id": None, "sense_id": None, "surface": "李明",
         "contextual_note": None, "uncertain": False},                     # no note → no underline
        {"kind": "person", "glossary_entry_id": None, "sense_id": None, "surface": "李明",
         "contextual_note": "Maybe the sample speaker.", "uncertain": True},  # hedged → no underline
        pick(tuili, sense="sns_inf", uncertain=True),                       # hedged term → no card
    ], "learning_term_ids": []}]

    out = annotate.handle(job(art, rev))
    assert out["annotations"] == 0 or all(
        o["learning_only"] for o in valid(rev)), "only learning-mode highlights survive"
    assert [o for o in valid(rev) if not o["learning_only"]] == []
    assert all(not o["uncertain"] for o in valid(rev)), "no uncertain row is stored at all"


def test_no_passing_summary_publishes_without_annotations(fake):
    art, rev = add_article(segments={1: SEG_MAIN})
    add_summary(rev, claims=[claim(TLDR_TEXT)], status="pending_review")
    out = annotate.handle(job(art, rev))
    assert "publish_enqueued" in out and out.get("annotations_normal", 0) == 0
    assert valid(rev) == []
    assert rows("jobs", kind="publish")


def test_screened_out_item_is_not_annotated(fake):
    """PIPE-07 cost hygiene: a spam/off-topic verdict stops the model call, not the pipeline."""
    add_glossary("推理", [("Inference", "sns_inf")])
    art, rev = add_article(segments={1: SEG_MAIN})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    with db.conn() as c:
        c.execute(
            "INSERT INTO classifications (id, revision_id, forms, relevant, spam, evidence) "
            "VALUES (%s, %s, '{other}', false, true, '{}')",
            (new_id("cls"), rev),
        )
    out = annotate.handle(job(art, rev))
    assert out["skipped"] == "screened_out"
    assert valid(rev) == []
    assert rows("processing_runs", stage="annotate") == []
    assert rows("jobs", kind="publish")


def test_stage_disabled_skips_the_model(fake, monkeypatch):
    add_glossary("推理", [("Inference", "sns_inf")])
    art, rev = add_article(segments={1: SEG_MAIN})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    real = annotate.pipeline_config

    def patched() -> dict[str, Any]:
        cfg = dict(real())
        cfg["stages"] = {**(cfg.get("stages") or {}), "annotate": False}
        return cfg

    monkeypatch.setattr(annotate, "pipeline_config", patched)
    out = annotate.handle(job(art, rev))
    assert out["skipped"] == "annotate_disabled"
    assert valid(rev) == []
    assert rows("processing_runs", stage="annotate") == []  # no model call, no provenance row
    assert rows("jobs", kind="publish")  # …and the article still moves on to publish


# ─────────────────────────── ENT-01/04: people cards ───────────────────────────


def test_resolve_never_merges_shared_names():
    """ENT-01/04 (AC-15): two approved people share 张伟 → resolve() returns None."""
    a = add_entity("张伟", name_en="Zhang Wei (researcher)")
    b = add_entity("张伟", name_en="Zhang Wei (journalist)")
    assert a != b
    solo = add_entity("王芳", name_en="Wang Fang", aliases=["阿芳"])
    unapproved = add_entity("赵六", name_en="Zhao Liu", status="unreviewed")
    assert unapproved  # exists, but is not linkable until an editor approves it
    with db.conn() as c:
        assert entity_resolve.resolve(c, "张伟", "person") is None  # ambiguous by Chinese name
        assert entity_resolve.resolve(c, "不存在的人", "person") is None  # unknown
        assert entity_resolve.resolve(c, "王芳", "person") == solo  # unique match resolves
        assert entity_resolve.resolve(c, "Wang Fang", "person") == solo  # …via the English name too
        assert entity_resolve.resolve(c, "阿芳", "person") == solo  # …or a stored alias (ENT-01)
        assert entity_resolve.resolve(c, "赵六", "person") is None  # unapproved profile: no link
        assert entity_resolve.resolve(c, "张伟", "organization") is None  # kind must match too
        assert entity_resolve.resolve(c, "Zhang Wei (researcher)", "person") == a  # unique en name


def test_unresolved_mention_keeps_article_only_context(fake):
    """AC-15/ENT-04: the card carries only what the article said; no identity is invented."""
    add_entity("李明", name_en="One")
    add_entity("李明", name_en="Two")
    art, rev = add_article(segments={1: "李明说示例模型还需要更多显存。"})
    add_summary(rev, claims=[claim(TLDR_TEXT_2, speaker="李明")],
                entities=[{"surface": "李明", "kind": "person", "role": "quoted"}])
    fake.script["AnnotateOutput"] = [{"picks": [
        {"kind": "person", "glossary_entry_id": None, "sense_id": None, "surface": "李明",
         "contextual_note": "示例文章中，李明是发言者。", "uncertain": True},
    ], "learning_term_ids": []}]

    annotate.handle(job(art, rev))
    mentions = rows("article_entities", revision_id=rev)
    quoted = next(m for m in mentions if m["role"] == "quoted")
    assert quoted["entity_id"] is None
    assert quoted["context_note"] == "示例文章中，李明是发言者。"
    assert quoted["confidence"] == pytest.approx(entity_resolve.CONF_UNCERTAIN)
    # ENT-03: the byline is a separate row, not merged into the quoted person
    assert {m["role"] for m in mentions} == {"quoted", "author"}
    assert next(m for m in mentions if m["role"] == "author")["surface"] == AUTHOR


def test_notes_that_look_like_citations_are_not_stored(fake):
    art, rev = add_article(segments={1: "李明说示例模型还需要更多显存。"})
    add_summary(rev, claims=[claim(TLDR_TEXT_2, speaker="李明")],
                entities=[{"surface": "李明", "kind": "person", "role": "quoted"}])
    fake.script["AnnotateOutput"] = [{"picks": [
        {"kind": "person", "glossary_entry_id": None, "sense_id": None, "surface": "李明",
         "contextual_note": "See https://example.test/source [1]", "uncertain": False},
    ], "learning_term_ids": []}]

    annotate.handle(job(art, rev))
    quoted = next(m for m in rows("article_entities", revision_id=rev) if m["role"] == "quoted")
    assert quoted["context_note"] is None  # ANN-07: no invented citations reach the reader


# ─────────────────────────── AC-16 + idempotency ───────────────────────────


def test_contextual_sense_survives_when_valid_for_the_entry(fake):
    """AC-16: 推理 = reasoning here; the chosen sense is kept, an alien sense falls back."""
    tuili = add_glossary("推理", [("Inference", "sns_inf"), ("Reasoning; logical deduction", "sns_rea")])
    other = add_glossary("开源", [("Open source", "sns_open")])
    art, rev = add_article(segments={1: "新版本在复杂数学推理任务上更好。"})
    add_summary(rev, claims=[claim("The sample model improved at math reasoning.")])
    fake.script["AnnotateOutput"] = [{"picks": [pick(tuili, sense="sns_rea")], "learning_term_ids": []}]
    annotate.handle(job(art, rev))
    occ = next(o for o in valid(rev, artifact_type="source_segment") if not o["learning_only"])
    assert occ["sense_id"] == "sns_rea"

    # a sense id from another entry is not "close enough": first sense of 推理 wins (ANN-07)
    fake.script["AnnotateOutput"] = [{"picks": [pick(tuili, sense="sns_open")], "learning_term_ids": []}]
    add_summary(rev, claims=[claim("Second pass.")], version=2)
    annotate.handle(job(art, rev))
    occ = next(o for o in valid(rev, artifact_type="source_segment") if not o["learning_only"])
    assert occ["sense_id"] == "sns_inf"
    stored_senses = {o["sense_id"] for o in valid(rev)}
    assert "sns_open" not in stored_senses  # 开源's sense never attaches to 推理 (ANN-07)
    assert other["id"] not in {o["glossary_entry_id"] for o in valid(rev)}


def test_rerun_invalidates_previous_occurrences(fake):
    """PIPE-02 idempotency: a re-run replaces the valid set instead of stacking duplicates."""
    tuili = add_glossary("推理", [("Inference", "sns_inf")])
    neijuan = add_glossary("内卷", [("Involution", "sns_nj")], category="cultural")
    art, rev = add_article(segments={1: SEG_MAIN})
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    fake.script["AnnotateOutput"] = [{"picks": [pick(tuili, sense="sns_inf")], "learning_term_ids": []}]
    first = annotate.handle(job(art, rev))
    first_valid = valid(rev)
    assert first["annotations_normal"] == 1
    assert all(o["valid"] for o in first_valid)

    fake.script["AnnotateOutput"] = [{"picks": [pick(neijuan, kind="cultural", sense="sns_nj")],
                                      "learning_term_ids": []}]
    annotate.handle(job(art, rev))
    still_valid = valid(rev)
    assert {o["surface"] for o in still_valid if not o["learning_only"]} == {"内卷"}
    assert not any(o["surface"] == "推理" and not o["learning_only"] for o in still_valid)
    with db.conn() as c:
        stale = c.execute("SELECT count(*) AS n FROM annotation_occurrences WHERE revision_id = %s "
                          "AND NOT valid", (rev,)).fetchone()["n"]
        assert stale == len(first_valid)
        dupes = c.execute(
            "SELECT surface, segment_id, start_cp, count(*) AS n FROM annotation_occurrences "
            "WHERE revision_id = %s AND valid GROUP BY 1,2,3 HAVING count(*) > 1", (rev,)).fetchall()
        assert dupes == []
    # article_entities never duplicates either
    with db.conn() as c:
        n = c.execute("SELECT count(*) AS n FROM article_entities WHERE revision_id = %s",
                      (rev,)).fetchone()["n"]
    assert n == 1  # the byline author only


def test_public_document_carries_the_annotations(fake):
    """AC-13 data level end-to-end: annotate → publish → ArticleView.annotations."""
    from cain.publish import snapshot

    tuili = add_glossary("推理", [("Inference", "sns_inf")])
    neijuan = add_glossary("内卷", [("Involution", "sns_nj")], category="cultural")
    art, rev = add_article(segments={1: SEG_MAIN}, rights_mode="excerpt")
    add_summary(rev, claims=[claim(TLDR_TEXT)])
    add_translation(rev, segments=[{"id": "t1", "source_segment_ids": ["s1"],
                                    "text": "Engineers say involution and inference costs stay high."}])
    fake.script["AnnotateOutput"] = [{"picks": [pick(tuili, sense="sns_inf"),
                                      pick(neijuan, kind="cultural", sense="sns_nj")],
                                      "learning_term_ids": []}]
    annotate.handle(job(art, rev))
    result = snapshot.publish(art, actor="test")
    assert result["published"], result
    doc = result.get("doc") or _snapshot_doc(result["snapshot_id"])
    surfaces = {a["surface"] for a in doc["annotations"]}
    assert {"推理", "内卷"} <= surfaces
    assert {a["layer"] for a in doc["annotations"]} == {"zh", "en"}  # both texts are displayed
    with _conn() as conn:
        texts = annotator.segment_texts(rev, conn=conn)
    for ann in doc["annotations"]:
        if ann["layer"] == "zh":
            zh = next(s["zh"] for s in doc["reading"]["segments"] if s["id"] == ann["segment_id"])
            assert zh[ann["start"]:ann["end"]] == ann["surface"]
            assert zh == texts[f"{rev}:{ann['segment_id']}"]
