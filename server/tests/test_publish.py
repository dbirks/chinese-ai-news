"""Publication gate, snapshot, projection and withdrawal tests (ARCHITECTURE §7).

Rows are built directly (the enrichment stages are separate work): sources/articles/revisions/
segments, ``processing_runs``, summary + translation versions with their ``review_versions`` rows,
classifications/scores and annotations. Everything is synthetic ("Example Lab", 示例…).

Covers PIPE-04/06, VER-05/06, RIGHTS-02/03, API-01, PROV-01..04, ANN-02, AC-07/20/21 (data level).
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from publication_policy import legacy_publication  # noqa: F401  (fixture, used via pytestmark)

from cain import db
from cain.db import Jsonb
from cain.ids import new_id
from cain.publish import projection, snapshot, withdraw
from cain.publish.gate import evaluate

#: These gate/snapshot scenarios describe the modes themselves (RIGHTS/VER/PROV/ANN) and predate
#: ADR 0005, so they run with the completeness policy off. The policy itself is tested in
#: test_full_publish.py; the shipped [publication] keys stay covered there too.
pytestmark = pytest.mark.usefixtures("legacy_publication")


@pytest.fixture(autouse=True)
def _db(clean_db):
    """Every test starts from an empty database (rows are built by the helpers below)."""
    yield clean_db


# ─────────────── synthetic fixture text (never real news) ───────────────

TITLE_ZH = "示例实验室发布新的开放权重模型"
SEG_ZH = {
    1: "示例实验室在今天发布的示例报告中说明，新模型的推理成本下降了四成。",
    2: "报告称该团队使用了更小的注意力缓存，并把全部示例权重放在公开仓库中。",
    3: "第三位示例评审者认为这些数字仍然来自单一集群，因此还需更多验证工作。",
}
SEG_EN = {
    1: "Example Lab said in today's sample report that the new model cuts inference cost by 40%.",
    2: "The report credits a smaller attention cache and says all sample weights are published.",
    3: "A third sample reviewer said the figures still come from one cluster and needs more checks.",
}
CLAIM_TEXT = "Example Lab says its sample model cuts inference cost by forty percent."
SPEAKER = "Example Lab report"
MODEL_A = "collective/model-a-translate"
MODEL_B = "collective/model-b-review"
SUMMARY_MODEL = "collective/model-summarize"


def _now(**kw) -> datetime:
    return datetime.now(UTC) - timedelta(**kw)


# ─────────────── row helpers ───────────────

def add_source(rights_mode="summary_only", *, sid=None, max_excerpt_chars=0, enabled=True,
               rights_basis="public_feed_summary", name="Example Lab") -> str:
    sid = sid or new_id("src")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO sources (id, name, homepage, source_type, adapter, enabled, rights_mode,
                                 rights_basis, max_excerpt_chars, last_success_at)
            VALUES (%s, %s, 'https://example.org', 'independent_blog', 'rss', %s, %s, %s, %s, now())
            """,
            (sid, name, enabled, rights_mode, rights_basis, max_excerpt_chars),
        )
    return sid


def add_article(source: str, *, rights_mode="summary_only", extraction_scope="full_text",
                status="eligible", language="zh-Hans", title=TITLE_ZH, segments=(),
                published_at=None, url=None, author="林一", pinned=False, suppressed=False) -> tuple[str, str]:
    """Article + its first revision (+ source_segments and current_revision pointer)."""
    art_id, rev_id = new_id("art"), new_id("rev")
    published_at = _now(hours=3) if published_at is None else published_at
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                  author_name, published_at, discovered_at, language, status,
                                  current_revision_id, suppressed, pinned_until)
            VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s, %s, %s, %s, %s)
            """,
            (art_id, source, url or f"https://example.org/{art_id}", new_id("fp"), title, author,
             published_at, language, status, rev_id, suppressed,
             _now(days=-1) if pinned else None),
        )
        c.execute(
            """
            INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title,
                                           extraction_scope, parser_version, rights_mode)
            VALUES (%s, %s, 1, %s, %s, %s, 'test', %s)
            """,
            (rev_id, art_id, hashlib.sha256(rev_id.encode()).hexdigest()[:16], title,
             extraction_scope, rights_mode),
        )
        for ordinal, text in enumerate(segments, start=1):
            add_segment(c, rev_id, ordinal, text)
    return art_id, rev_id


def add_segment(c, rev_id: str, ordinal: int, text: str, kind="p") -> str:
    seg_id = f"{rev_id}:s{ordinal}"
    c.execute(
        "INSERT INTO source_segments (id, revision_id, ordinal, kind, text, text_hash) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (seg_id, rev_id, ordinal, kind, text, hashlib.sha256(text.encode()).hexdigest()[:16]),
    )
    return seg_id


def add_run(stage="summarize", *, model=SUMMARY_MODEL, resolved=None, article_id=None,
            revision_id=None, artifacts=()) -> str:
    run_id = new_id("run")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO processing_runs (id, stage, article_id, revision_id, input_artifact_ids,
                                         provider, requested_model, resolved_model, prompt_id,
                                         started_at, completed_at, outcome)
            VALUES (%s, %s, %s, %s, %s, 'fake', %s, %s, %s, %s, %s, 'ok')
            """,
            (run_id, stage, article_id, revision_id, list(artifacts), model, resolved,
             f"{stage}@1", _now(minutes=40), _now(minutes=39)),
        )
    return run_id


def add_summary(rev_id: str, *, version=1, status="passed", input_scope="full_text",
                title_en="Example Lab releases its sample open-weight model",
                claims=(CLAIM_TEXT,), claim_segments=(("s1",),), thesis="Sample thesis: cheaper inference.",
                model=None,
                resolved=None, reviewer=MODEL_B, review: dict[str, Any] | None = None) -> str:
    run_id = add_run("summarize", model=model or SUMMARY_MODEL, resolved=resolved, revision_id=rev_id)
    sum_id = new_id("sum")
    data = {
        "title_en": title_en, "input_scope": input_scope,
        "tldr": [{"text": text, "claim_type": "reported_fact", "speaker": SPEAKER,
                  "segment_ids": list(segs)} for text, segs in zip(claims, claim_segments, strict=True)],
        "thesis": thesis, "caveats": ["Sample fixture data; figures are synthetic."],
    }
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en,
                                          data, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (sum_id, rev_id, run_id, version, input_scope, title_en, Jsonb(data), status),
        )
        if review is None and status in ("passed", "passed_minor"):
            _add_review(c, "summary", sum_id, reviewer=reviewer)
        elif isinstance(review, dict):
            _add_review(c, "summary", sum_id, **review)
    return sum_id


def _add_review(c, target_type: str, target_id: str, *, reviewer=MODEL_B, reviewer_kind="model",
                independent=True, result="passed", scope="full", findings=(), run_id=None):
    return c.execute(
        """
        INSERT INTO review_versions (id, target_type, target_id, run_id, reviewer_kind, reviewer,
                                     independent, scope, covered_segment_ids, result, findings)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '{s1}', %s, %s)
        RETURNING id
        """,
        (new_id("rvw"), target_type, target_id, run_id, reviewer_kind, reviewer, independent,
         scope, result, Jsonb(list(findings))),
    ).fetchone()["id"]


def add_review(target_type, target_id, **kw) -> str:
    with db.conn() as c:
        return _add_review(c, target_type, target_id, **kw)


#: default: attach a passing review to the new translation version
DEFAULT_REVIEW = object()


def add_translation(rev_id: str, *, version=1, status="passed", complete=True, scope="full",
                    model=MODEL_A, segments=None, review=DEFAULT_REVIEW, warnings=()) -> str:
    """Translation version + (by default) a passing review tied to *this exact* id (VER-06).

    A passing review (reviewer ``MODEL_B``) is attached by default; a dict overrides the defaults
    passed to :func:`_add_review`, and ``review=None`` attaches none — an unreviewed version.
    """
    run_id = add_run("translate", model=model, resolved=None, revision_id=rev_id)
    trn_id = new_id("trn")
    if segments is None:
        segments = [{"id": f"t{n}", "source_segment_ids": [f"s{n}"], "text": SEG_EN[n]}
                    for n in sorted(SEG_EN)]
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO translation_versions (id, revision_id, run_id, version, scope, source_lang,
                                             target_lang, segments, complete, warnings, status)
            VALUES (%s, %s, %s, %s, %s, 'zh-Hans', 'en', %s, %s, %s, %s)
            """,
            (trn_id, rev_id, run_id, version, scope, Jsonb(segments), complete, Jsonb(list(warnings)),
             status),
        )
        if review is not None and status in ("passed", "passed_minor", "human_corrected"):
            kwargs: dict[str, Any] = {"reviewer": MODEL_B,
                                      "result": "passed_minor" if status == "passed_minor" else "passed"}
            if isinstance(review, dict):
                kwargs.update(review)
            _add_review(c, "translation", trn_id, **kwargs)
    return trn_id


def add_classification(rev_id: str, *, relevant=True, spam=False, forms=("news",),
                       section="models_research", topics=("open_weights",), override=None) -> str:
    cls_id = new_id("cls")
    with db.conn() as c:
        c.execute(
            "INSERT INTO classifications (id, revision_id, forms, section, topics, relevant, spam, "
            "override) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (cls_id, rev_id, list(forms), section, list(topics), relevant, spam,
             Jsonb(override) if override else None),
        )
    return cls_id


def add_score(rev_id: str, *, score=0.72, rationale="Strong cross-cultural signal in the sample.") -> str:
    score_id = new_id("sco")
    with db.conn() as c:
        c.execute(
            "INSERT INTO article_scores (id, revision_id, policy_version, dimensions, rationale, score) "
            "VALUES (%s, %s, 'rank-1', '{}', %s, %s)",
            (score_id, rev_id, rationale, score),
        )
    return score_id


def add_annotation(rev_id: str, *, artifact_type, artifact_id, segment_id, text, surface=None,
                   start=None, kind="term", glossary_id=None, sense_id=None, entity_id=None,
                   note="Sample note.", valid=True, learning_only=False, uncertain=False) -> str:
    surface = text if surface is None else surface
    start = text.find(surface) if start is None else start
    ann_id = new_id("ann")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO annotation_occurrences (id, revision_id, artifact_type, artifact_id, segment_id,
                                                start_cp, end_cp, surface, surface_hash, kind,
                                                glossary_entry_id, sense_id, entity_id, contextual_note,
                                                uncertain, learning_only, valid)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (ann_id, rev_id, artifact_type, artifact_id, segment_id, start, start + len(surface),
             surface, hashlib.sha256(surface.encode()).hexdigest(), kind, glossary_id, sense_id,
             entity_id, note, uncertain, learning_only, valid),
        )
    return ann_id


def add_glossary(simplified="内卷", *, pinyin="nèijuǎn", english="involution", category="vocab",
                 note="Sample usage note.") -> tuple[str, str]:
    entry_id, sense_id = new_id("gls"), new_id("sen")
    with db.conn() as c:
        c.execute(
            "INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category) "
            "VALUES (%s, %s, %s, %s, %s)",
            (entry_id, simplified, pinyin, "neijuan", category),
        )
        c.execute(
            "INSERT INTO glossary_senses (id, entry_id, ordinal, english, note) VALUES (%s, %s, 1, %s, %s)",
            (sense_id, entry_id, english, note),
        )
    return entry_id, sense_id


def _add_entity_to(c, rev_id: str, surface: str, *, kind="person", name_en=None, name_zh=None,
                   roles=None, status="approved", resolve=True, background=None):
    entity_id = None
    if resolve:
        entity_id = new_id("ent")
        profile: dict[str, Any] = {"roles": list(roles or [])}
        if background:
            profile["background"] = background
        c.execute(
            "INSERT INTO entities (id, kind, name_en, name_zh, profile, status) VALUES (%s, %s, %s, %s, %s, %s)",
            (entity_id, kind, name_en, name_zh, Jsonb(profile), status),
        )
    c.execute(
        "INSERT INTO article_entities (id, revision_id, entity_id, surface, role, context_note) "
        "VALUES (%s, %s, %s, %s, 'quoted', %s)",
        (new_id("ae"), rev_id, entity_id, surface,
         "Quoted in the sample article; no verified profile." if not resolve else "Sample context note."),
    )
    return entity_id


def current_doc(article_id: str) -> dict[str, Any]:
    with db.conn() as c:
        row = c.execute(
            """
            SELECT s.public_doc AS doc, s.id AS snap_id, s.mode, s.search_text, s.search_tsv AS tsv,
                   s.supersedes, s.summary_id, s.translation_id, s.withdrawn_at
              FROM publication_snapshots s JOIN articles a ON a.current_snapshot_id = s.id
             WHERE a.id = %s
            """,
            (article_id,),
        ).fetchone()
    assert row is not None, "article has no current snapshot"
    return row


def snapshot_count(article_id: str) -> int:
    with db.conn() as c:
        return c.execute("SELECT count(*) AS n FROM publication_snapshots WHERE article_id = %s",
                         (article_id,)).fetchone()["n"]


def article_row(article_id: str) -> dict[str, Any]:
    with db.conn() as c:
        return c.execute("SELECT * FROM articles WHERE id = %s", (article_id,)).fetchone()


# ─────────────── summary_only: RIGHTS-02 / AC-20 ───────────────

def test_summary_only_snapshot_has_no_source_text():
    src = add_source("summary_only")
    art, rev = add_article(src, rights_mode="summary_only", segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_classification(rev)
    add_score(rev)

    result = snapshot.publish(art)
    assert result["published"] is True and result["mode"] == "summary_only"

    row = current_doc(art)
    doc = row["doc"]
    assert doc["mode"] == "summary_only"
    assert doc["reading"]["segments"] == []           # no source text at all
    assert doc["teaser"] == [CLAIM_TEXT]
    assert doc["tldr"]["claims"][0]["text"] == CLAIM_TEXT
    assert doc["title_en"] == "Example Lab releases its sample open-weight model"
    assert doc["title_zh"] == TITLE_ZH                # original title is metadata, allowed
    assert doc["original_url"].startswith("https://example.org/")
    assert doc["why_selected"] == "Strong cross-cultural signal in the sample."
    assert doc["score"] == pytest.approx(0.72)
    assert doc["dither_seed"] == projection.dither_seed(art)
    assert row["tsv"] is not None
    assert SEG_ZH[1] not in row["search_text"]
    # the exact segments must not appear anywhere in the shipped JSON (AC-20)
    projection.assert_no_forbidden(doc, {"mode": "summary_only", "revision_id": rev})
    assert article_row(art)["status"] == "published"
    assert article_row(art)["current_snapshot_id"] == row["snap_id"]


def test_summary_only_source_with_full_translation_still_hides_text():
    """VER-05: a passing translation never grants redistribution rights."""
    src = add_source("summary_only")
    art, rev = add_article(src, rights_mode="summary_only", segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_translation(rev)
    add_classification(rev)
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    assert doc["mode"] == "summary_only"
    assert doc["reading"]["segments"] == []
    assert doc["provenance"]["translation"] is None
    projection.assert_no_forbidden(doc, {"mode": "summary_only", "revision_id": rev})


def test_screened_out_article_is_held_not_published():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()), status="enriching")
    add_summary(rev)
    add_classification(rev, spam=True, relevant=False)
    result = snapshot.publish(art)
    assert result["published"] is False and result["code"] == "screened_out"
    assert snapshot_count(art) == 0
    assert article_row(art)["status"] == "review_required"


def test_editor_override_clears_the_spam_screen():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()), status="enriching")
    add_summary(rev)
    add_classification(rev, spam=True, relevant=False,
                       override={"spam": False, "relevant": True, "section": "voices"})
    assert snapshot.publish(art)["published"] is True
    assert current_doc(art)["doc"]["section"] == "voices"


# ─────────────── full / excerpt ───────────────

def _full_article(**kw):
    """Owned-fixture source: full rights, so bilingual text may be published with a passing review."""
    sid = kw.pop("sid", None) or add_source("full", rights_basis="owned_fixture")
    art, rev = add_article(sid, rights_mode="full", segments=list(SEG_ZH.values()), **kw)
    add_summary(rev)
    add_classification(rev)
    add_score(rev)
    return sid, art, rev


def test_full_rights_shows_bilingual_segments():
    _src, art, rev = _full_article()
    trn = add_translation(rev)
    result = snapshot.publish(art)
    assert result["published"] and result["mode"] == "full"

    doc = current_doc(art)["doc"]
    segments = doc["reading"]["segments"]
    assert [s["id"] for s in segments] == ["s1", "s2", "s3"]
    assert segments[0]["zh"] == SEG_ZH[1] and segments[0]["en"] == SEG_EN[1]
    assert doc["mode"] == "full"
    row = current_doc(art)
    assert row["search_text"] and SEG_ZH[2] in row["search_text"] and SEG_EN[2] in row["search_text"]
    assert row["translation_id"] == trn
    assert doc["provenance"]["translation"]["version"] == 1
    assert doc["provenance"]["translation"]["source_revision"] == 1
    assert doc["provenance"]["translation"]["status"] == "passed"
    assert doc["provenance"]["summary"]["review"]["result"] == "passed"


def test_translation_covering_several_segments_attaches_text_to_the_first():
    _src, art, rev = _full_article()
    add_translation(rev, segments=[
        {"id": "t1", "source_segment_ids": ["s1", "s2"], "text": SEG_EN[1]},
        {"id": "t2", "source_segment_ids": [f"{rev}:s3"], "text": SEG_EN[3]},
    ])
    snapshot.publish(art)
    segments = current_doc(art)["doc"]["reading"]["segments"]
    assert segments[0]["en"] == SEG_EN[1]
    assert segments[1]["en"] == ""          # continuation segment: no text of its own
    assert segments[2]["en"] == SEG_EN[3]


def test_excerpt_only_ships_segments_within_the_budget():
    src = add_source("excerpt", max_excerpt_chars=len(SEG_ZH[1]) + len(SEG_ZH[2]) - 1)
    art, rev = add_article(src, rights_mode="excerpt", segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_translation(rev, scope="excerpt")
    add_classification(rev)
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    shipped = doc["reading"]["segments"]
    assert [s["id"] for s in shipped] == ["s1"]         # s2 would overflow the budget
    assert sum(len(s["zh"]) for s in shipped) <= src_max_excerpt(src)
    projection.assert_no_forbidden(doc, {"mode": "excerpt", "revision_id": rev,
                                         "displayed_ids": ["s1"],
                                         "max_excerpt_chars": src_max_excerpt(src)})


def src_max_excerpt(source_id: str) -> int:
    with db.conn() as c:
        return c.execute("SELECT max_excerpt_chars AS n FROM sources WHERE id = %s",
                         (source_id,)).fetchone()["n"]


def test_excerpt_budget_of_zero_falls_back_to_summary_only():
    src = add_source("excerpt", max_excerpt_chars=0)
    art, rev = add_article(src, rights_mode="excerpt", segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_translation(rev, scope="excerpt")
    add_classification(rev)
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    assert doc["mode"] == "summary_only" and doc["reading"]["segments"] == []


# ─────────────── VER-06 / AC-07 ───────────────

def test_ac07_newer_unreviewed_translation_does_not_steal_the_old_approval():
    _src, art, rev = _full_article()
    trn_v1 = add_translation(rev, version=1)
    add_translation(rev, version=2, status="pending_review", review=None)

    snapshot.publish(art)
    row = current_doc(art)
    doc = row["doc"]
    # the displayed artifact is the reviewed one, and the review points at exactly that id
    assert doc["mode"] == "full"
    assert doc["provenance"]["translation"]["version"] == 1
    assert row["translation_id"] == trn_v1
    with db.conn() as c:
        reviews = c.execute(
            "SELECT target_id, reviewer, result FROM review_versions WHERE target_type = 'translation'"
        ).fetchall()
    assert {r["target_id"] for r in reviews} == {trn_v1}      # v2 has no review to carry over
    assert doc["provenance"]["translation"]["review"]["reviewer"] == MODEL_B
    assert doc["provenance"]["translation"]["run"]["requested_model"] == MODEL_A
    assert doc["provenance"]["translation"]["run"]["resolved_model"] is None  # verbatim null

    # withdraw v1's approval (a human flagged it): v2 is still unreviewed → summary only
    with db.conn() as c:
        c.execute("UPDATE translation_versions SET status = 'issues' WHERE id = %s", (trn_v1,))
    snapshot.publish(art)
    doc2 = current_doc(art)["doc"]
    assert doc2["mode"] == "summary_only"
    assert doc2["reading"]["segments"] == []
    assert doc2["reading"]["reason"] == "Translation not yet reviewed."


def test_a_later_issues_review_revokes_the_displayed_approval():
    """VER-05/06: the current verdict on the exact version governs, not the older pass."""
    _src, art, rev = _full_article()
    trn = add_translation(rev)
    sum_id = current_summary_id(rev)
    assert snapshot.publish(art)["mode"] == "full"

    add_review("translation", trn, reviewer=MODEL_B, result="issues",
               findings=[{"severity": "major", "explanation": "Sample term error."}])
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    assert doc["mode"] == "summary_only" and doc["reading"]["segments"] == []
    assert doc["provenance"]["translation"] is None

    add_review("summary", sum_id, reviewer=MODEL_B, result="issues")
    snapshot.publish(art)
    doc2 = current_doc(art)["doc"]
    assert doc2["mode"] == "link_only" and doc2["tldr"] is None and doc2["teaser"] == []
    assert doc2["reading"]["reason"] == "Summary pending review."
    projection.assert_no_forbidden(doc2, {"mode": "link_only", "revision_id": rev})


def current_summary_id(rev_id: str) -> str:
    with db.conn() as c:
        return c.execute("SELECT id FROM summary_versions WHERE revision_id = %s "
                         "ORDER BY version DESC LIMIT 1", (rev_id,)).fetchone()["id"]


def test_incomplete_full_translation_falls_back_to_summary():
    _src, art, rev = _full_article()
    add_translation(rev, complete=False)
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    assert doc["mode"] == "summary_only"
    assert doc["reading"]["reason"] == "Translation not yet reviewed."


def test_same_model_review_is_not_reported_as_independent():
    """AC-07: a review by the authoring model must disclose the lack of independence."""
    _src, art, rev = _full_article()
    add_translation(rev, model=MODEL_A, review={"reviewer": MODEL_A, "independent": True})
    snapshot.publish(art)
    review = current_doc(art)["doc"]["provenance"]["translation"]["review"]
    assert review["reviewer"] == MODEL_A
    assert review["independent"] is False
    assert review["minor_findings"] == 0


def test_minor_findings_are_counted_and_minor_allowed_by_config():
    _src, art, rev = _full_article()
    trn = add_translation(rev, status="passed_minor", review=None)
    add_review("translation", trn, reviewer=MODEL_B, result="passed_minor",
               findings=[{"severity": "minor", "explanation": "Sample style nit."},
                         {"severity": "minor", "explanation": "Second sample nit."},
                         {"severity": "major", "explanation": "Not counted as minor."}])
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    assert doc["mode"] == "full"
    assert doc["provenance"]["translation"]["review"]["result"] == "passed_minor"
    assert doc["provenance"]["translation"]["review"]["minor_findings"] == 2


def current_translation_id(rev_id: str) -> str:
    with db.conn() as c:
        return c.execute("SELECT id FROM translation_versions WHERE revision_id = %s "
                         "ORDER BY version DESC LIMIT 1", (rev_id,)).fetchone()["id"]


# ─────────────── link_only ───────────────

def test_link_only_title_only_publishes_a_metadata_card():
    src = add_source("link_only")
    art, rev = add_article(src, rights_mode="link_only", extraction_scope="title_only",
                           segments=[], status="screened")
    add_classification(rev)
    result = snapshot.publish(art)
    assert result["published"] is True and result["mode"] == "link_only"

    doc = current_doc(art)["doc"]
    assert doc["teaser"] == [] and doc["tldr"] is None
    assert doc["original_url"].startswith("https://example.org/")
    assert doc["title_zh"] == TITLE_ZH
    assert doc["reading"]["mode"] == "link_only" and doc["reading"]["segments"] == []
    assert doc["provenance"]["summary"] is None
    projection.assert_no_forbidden(doc, {"mode": "link_only", "segments": [
        {"id": "s1", "text": "示例文章正文不应该出现在链接模式里，这里是足够的长度以被检测到。"}]})


def test_link_only_source_does_not_publish_a_summary_even_when_reviewed():
    src = add_source("link_only")
    art, rev = add_article(src, rights_mode="link_only", extraction_scope="title_only",
                           segments=list(SEG_ZH.values()))
    add_summary(rev)
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    assert doc["mode"] == "link_only" and doc["tldr"] is None and doc["teaser"] == []


def test_unrelated_article_is_screened_out_even_with_a_good_summary():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()), status="enriching")
    add_summary(rev)
    add_classification(rev, relevant=False)
    assert evaluate(None, art).publishable is False


# ─────────────── annotations (ANN-02) ───────────────

def test_summary_annotation_offsets_are_revalidated():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    sum_id = add_summary(rev)
    add_classification(rev)
    entry_id, sense_id = add_glossary()
    add_annotation(rev, artifact_type="summary", artifact_id=sum_id, segment_id="c0",
                   text=CLAIM_TEXT, surface="inference cost", glossary_id=entry_id, sense_id=sense_id)
    add_annotation(rev, artifact_type="summary", artifact_id=sum_id, segment_id="c0",
                   text=CLAIM_TEXT, surface="inference cost", start=3, kind="vocab")   # wrong offsets
    add_annotation(rev, artifact_type="summary", artifact_id=sum_id, segment_id="c9",
                   text=CLAIM_TEXT, surface="inference cost")                          # no such claim
    add_annotation(rev, artifact_type="summary", artifact_id=new_id("sum"), segment_id="c0",
                   text=CLAIM_TEXT, surface="inference cost")                          # other artifact
    snapshot.publish(art)
    annotations = current_doc(art)["doc"]["annotations"]
    assert len(annotations) == 1
    ann = annotations[0]
    assert ann["segment_id"] == "c0" and ann["layer"] == "summary"
    assert ann["glossary"]["id"] == entry_id
    assert ann["glossary"]["senses"][0]["english"] == "involution"
    assert ann["sense_id"] == sense_id


def test_summary_annotation_keyed_by_evidence_segment_lands_on_that_claim():
    """The builder may key a summary note by the evidence segment it cites; the reader shows claims
    as ``c<i>``, so the projection re-keys it (and still validates offsets against that claim)."""
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    sum_id = add_summary(rev, claims=(CLAIM_TEXT, "A sample cluster still needs more checks."),
                         claim_segments=(("s1",), ("s2",)))
    add_annotation(rev, artifact_type="summary", artifact_id=sum_id, segment_id="s2",
                   text="A sample cluster still needs more checks.", surface="sample cluster")
    snapshot.publish(art)
    annotations = current_doc(art)["doc"]["annotations"]
    assert [(a["segment_id"], a["layer"]) for a in annotations] == [("c1", "summary")]


def test_segment_annotations_only_ship_with_their_segment():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_classification(rev)
    seg_id = segment_id(rev, 1)
    add_annotation(rev, artifact_type="source_segment", artifact_id=seg_id, segment_id="s1",
                   text=SEG_ZH[1], surface="示例实验室")
    snapshot.publish(art)
    assert current_doc(art)["doc"]["annotations"] == []   # no zh text displayed → no zh annotation

    # the same annotation appears once the segment is actually displayed (full rights)
    src_full = add_source("full", rights_basis="owned_fixture")
    art2, rev2 = add_article(src_full, rights_mode="full", segments=list(SEG_ZH.values()))
    add_summary(rev2)
    add_classification(rev2)
    add_translation(rev2)
    trn = current_translation_id(rev2)
    seg2 = segment_id(rev2, 2)
    add_annotation(rev2, artifact_type="source_segment", artifact_id=seg2, segment_id="s2",
                   text=SEG_ZH[2], surface="注意力缓存")
    add_annotation(rev2, artifact_type="translation", artifact_id=trn, segment_id="s1",
                   text=SEG_EN[1], surface="inference cost", kind="term")
    add_annotation(rev2, artifact_type="translation", artifact_id=new_id("trn"), segment_id="s1",
                   text=SEG_EN[1], surface="inference cost")   # a different translation version
    snapshot.publish(art2)
    doc = current_doc(art2)["doc"]
    layers = {(a["layer"], a["segment_id"]) for a in doc["annotations"]}
    assert layers == {("zh", "s2"), ("en", "s1")}


def segment_id(rev_id: str, ordinal: int) -> str:
    with db.conn() as c:
        return c.execute("SELECT id FROM source_segments WHERE revision_id = %s AND ordinal = %s",
                         (rev_id, ordinal)).fetchone()["id"]


# ─────────────── idempotency & supersession (PIPE-06) ───────────────

def test_publish_twice_makes_one_snapshot_and_a_new_summary_supersedes_it():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_classification(rev)

    first = snapshot.publish(art)
    second = snapshot.publish(art)
    assert first["changed"] is True and second["changed"] is False
    assert second["snapshot_id"] == first["snapshot_id"]
    assert snapshot_count(art) == 1

    add_summary(rev, version=2, title_en="Example Lab updates its sample release notes")
    third = snapshot.publish(art)
    assert third["changed"] is True and third["supersedes"] == first["snapshot_id"]
    assert snapshot_count(art) == 2
    assert article_row(art)["current_snapshot_id"] == third["snapshot_id"]
    assert current_doc(art)["doc"]["title_en"] == "Example Lab updates its sample release notes"
    with db.conn() as c:
        old = c.execute("SELECT withdrawn_at, supersedes FROM publication_snapshots WHERE id = %s",
                        (first["snapshot_id"],)).fetchone()
    assert old["withdrawn_at"] is None and old["supersedes"] is None  # superseded = pointer moved


def test_no_new_snapshot_when_only_provenance_timestamp_would_move():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    add_summary(rev)
    first = snapshot.publish(art)
    assert snapshot.publish(art)["changed"] is False
    assert snapshot.publish(art)["snapshot_id"] == first["snapshot_id"]


# ─────────────── withdrawal & rights revocation (AC-21) ───────────────

def test_withdraw_clears_snapshots_and_blocks_republish():
    _src, art, rev = _full_article()
    add_translation(rev)
    snapshot.publish(art)
    assert snapshot_count(art) == 1

    withdraw.withdraw(art, actor="editor@example", reason="Author revoked permission.")
    row = article_row(art)
    assert row["current_snapshot_id"] is None and row["status"] == "withdrawn"
    with db.conn() as c:
        snaps = c.execute("SELECT withdrawn_at, withdrawn_reason FROM publication_snapshots "
                          "WHERE article_id = %s", (art,)).fetchall()
        actions = c.execute("SELECT action, actor, reason FROM editorial_actions WHERE target_id = %s",
                           (art,)).fetchall()
    assert len(snaps) == 1 and snaps[0]["withdrawn_at"] is not None
    assert snaps[0]["withdrawn_reason"] == "Author revoked permission."
    assert [a["action"] for a in actions] == ["withdraw"] and actions[0]["actor"] == "editor@example"

    # republishing a withdrawn story creates nothing until an editor restores it
    result = snapshot.publish(art)
    assert result["published"] is False and result["code"] == "withdrawn"
    assert snapshot_count(art) == 1

    with db.conn() as c:
        c.execute("UPDATE articles SET status = 'eligible' WHERE id = %s", (art,))
    assert snapshot.publish(art)["published"] is True
    assert article_row(art)["status"] == "published"


def test_revoke_source_rights_downgrades_every_article():
    src, art, rev = _full_article()
    add_translation(rev)
    assert snapshot.publish(art)["mode"] == "full"

    result = withdraw.revoke_source_rights(src, "summary_only", actor="editor@example",
                                          reason="Publisher withdrew redistribution permission.")
    assert result["to"] == "summary_only" and result["articles"] >= 1
    row = current_doc(art)
    assert row["mode"] == "summary_only"
    assert row["doc"]["reading"]["segments"] == []
    projection.assert_no_forbidden(row["doc"], {"mode": "summary_only", "revision_id": rev})
    assert row["supersedes"] is not None
    with db.conn() as c:
        action = c.execute("SELECT action, before, after FROM editorial_actions WHERE target_type = 'source'"
                           " AND target_id = %s", (src,)).fetchone()
        jobs = c.execute("SELECT kind, idempotency_key FROM jobs WHERE kind = 'trends'").fetchall()
        rights = c.execute("SELECT rights_mode FROM sources WHERE id = %s", (src,)).fetchone()["rights_mode"]
    assert action["action"] == "rights_change" and action["before"] == {"rights_mode": "full"}
    assert rights == "summary_only"
    assert len(jobs) == 1 and jobs[0]["idempotency_key"].startswith("trends:rights:")


def test_revoke_to_link_only_withdraws_the_story():
    src, art, rev = _full_article()
    add_translation(rev)
    snapshot.publish(art)

    withdraw.revoke_source_rights(src, "link_only", actor="editor", reason="All rights revoked.")
    # still a metadata card while the source is enabled…
    assert current_doc(art)["mode"] == "link_only"

    with db.conn() as c:  # …withdrawn once the source is switched off too (AC-21)
        c.execute("UPDATE sources SET enabled = false WHERE id = %s", (src,))
    result = snapshot.publish(art)
    assert result["withdrawn"] is True
    row = article_row(art)
    assert row["status"] == "withdrawn" and row["current_snapshot_id"] is None
    with db.conn() as c:
        live = c.execute("SELECT count(*) AS n FROM publication_snapshots WHERE article_id = %s "
                         "AND withdrawn_at IS NULL", (art,)).fetchone()["n"]
    assert live == 0


# ─────────────── entities, corrections, related ───────────────

def test_entities_are_cards_never_merged_profiles():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_classification(rev)
    with db.conn() as c:
        _add_entity_to(c, rev, "林一", kind="person", name_en="Lin Yi", name_zh="林一",
                       roles=[{"role": "研究负责人", "org": "Example Lab", "as_of": "2026-11-01",
                               "source_url": "https://example.org/about"}])
        _add_entity_to(c, rev, "某示例作者", resolve=False)
    snapshot.publish(art)
    cards = current_doc(art)["doc"]["entities"]
    assert len(cards) == 2
    resolved = next(card for card in cards if card["id"])
    unresolved = next(card for card in cards if card["id"] is None)
    assert resolved["name_en"] == "Lin Yi" and resolved["roles"][0]["org"] == "Example Lab"
    assert "profile" not in resolved and "aliases" not in resolved
    assert unresolved["status"] == "unresolved"
    assert unresolved["context_note"] == "Quoted in the sample article; no verified profile."


def test_only_fixed_corrections_with_public_notes_are_shown():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    add_summary(rev)
    with db.conn() as c:
        c.execute("INSERT INTO corrections (id, target_type, target_id, category, message, status, "
                  "public_note, resolved_at) VALUES (%s, 'article', %s, 'mistranslation', "
                  "'sample report', 'fixed', 'Corrected the sample figure on 2026-11-28.', now())",
                  (new_id("cor"), art))
        c.execute("INSERT INTO corrections (id, target_type, target_id, category, message, status) "
                  "VALUES (%s, 'article', %s, 'other', 'still open', 'open')", (new_id("cor"), art))
    snapshot.publish(art)
    corrections = current_doc(art)["doc"]["corrections"]
    assert len(corrections) == 1
    assert corrections[0]["public_note"].startswith("Corrected the sample figure")


def test_related_cards_are_stripped_to_story_fields():
    src = add_source("summary_only")
    first, rev1 = add_article(src, segments=list(SEG_ZH.values()), published_at=_now(days=1))
    add_summary(rev1)
    add_classification(rev1)
    snapshot.publish(first)

    second, rev2 = add_article(src, segments=list(SEG_ZH.values()), published_at=_now(hours=1))
    add_summary(rev2)
    add_classification(rev2)
    snapshot.publish(second)

    related = current_doc(second)["doc"]["related"]
    assert [card["id"] for card in related] == [first]
    assert set(related[0]) <= set(projection.STORY_CARD_KEYS)
    assert "tldr" not in related[0] and "reading" not in related[0]
    assert related[0]["teaser"] == [CLAIM_TEXT]      # teaser is a StoryCard field


def test_related_uses_event_clusters_beyond_seven_days():
    src = add_source("summary_only")
    old, rev_old = add_article(src, segments=list(SEG_ZH.values()), published_at=_now(days=30),
                               url="https://example.org/old-sample")
    add_summary(rev_old)
    add_classification(rev_old)
    snapshot.publish(old)

    fresh, rev_fresh = add_article(src, segments=list(SEG_ZH.values()), url="https://example.org/new-sample")
    add_summary(rev_fresh)
    add_classification(rev_fresh)
    snapshot.publish(fresh)
    assert current_doc(fresh)["doc"]["related"] == []   # too old for the section window

    with db.conn() as c:
        cluster = new_id("clu")
        c.execute("INSERT INTO event_clusters (id, kind, label_en) VALUES (%s, 'event', 'Sample event')",
                  (cluster,))
        for art in (old, fresh):
            c.execute("INSERT INTO cluster_memberships (cluster_id, article_id, independent_group) "
                      "VALUES (%s, %s, 'example-lab')", (cluster, art))
    snapshot.publish(fresh)
    assert [card["id"] for card in current_doc(fresh)["doc"]["related"]] == [old]


def test_suppressed_story_still_publishes_but_leaves_the_feed():
    from cain.api import feeds

    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()), suppressed=True)
    add_summary(rev)
    add_classification(rev)
    assert snapshot.publish(art)["published"] is True
    ids = [card.id for card in feeds.latest().items]
    assert art not in ids


# ─────────────── provenance details (PROV-01..03) ───────────────

def test_provenance_keeps_unknown_models_null_and_events_distinct():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()), published_at=_now(days=2))
    add_summary(rev, model=SUMMARY_MODEL, resolved=None)
    snapshot.publish(art)
    prov = current_doc(art)["doc"]["provenance"]
    run = prov["summary"]["run"]
    assert run["requested_model"] == SUMMARY_MODEL
    assert run["resolved_model"] is None and run["provider"] == "fake"
    assert run["prompt_id"] == "summarize@1"
    # PROV-03: the three events stay distinct; processing time never fakes recency
    assert prov["source_published_at"] < prov["discovered_at"] <= prov["last_updated_at"]


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")

# ─────────────── search index (AC-27 data level) ───────────────

def test_search_only_sees_the_rights_safe_search_text():
    from cain.api import feeds

    src_a = add_source("summary_only")
    art_a, rev_a = add_article(src_a, segments=list(SEG_ZH.values()))
    add_summary(rev_a)
    snapshot.publish(art_a)

    src_b = add_source("full", rights_basis="owned_fixture")
    art_b, rev_b = add_article(src_b, rights_mode="full", segments=list(SEG_ZH.values()))
    add_summary(rev_b)
    add_translation(rev_b)
    snapshot.publish(art_b)

    assert {hit.id for hit in feeds.search("inference")[0].items} == {art_a, art_b}
    # the Chinese phrase exists only in B's displayed text; A must not be findable by it (AC-20)
    assert {hit.id for hit in feeds.search("注意力缓存")[0].items} == {art_b}

    withdraw.withdraw(art_b, actor="editor", reason="Sample removal for the test.")
    assert feeds.search("注意力缓存")[0].items == []


# ─────────────── the §8 contract ───────────────

def test_projected_document_is_a_valid_articleview_and_serves_the_api():
    """API-01: public_doc must satisfy ARCHITECTURE §8 ArticleView as stored, with no extra keys."""
    from fastapi.testclient import TestClient

    from cain.api import schemas
    from cain.api.app import create_app

    src = add_source("full", rights_basis="owned_fixture")
    art, rev = add_article(src, rights_mode="full", segments=list(SEG_ZH.values()))
    sum_id = add_summary(rev)
    add_classification(rev)
    add_score(rev)
    trn = add_translation(rev)
    entry_id, sense_id = add_glossary(simplified="注意力缓存")
    add_annotation(rev, artifact_type="translation", artifact_id=trn, segment_id="s1",
                   text=SEG_EN[1], surface="inference cost", glossary_id=entry_id, sense_id=sense_id)
    with db.conn() as c:
        # D-034: an underlined organization needs a profiled background, not just a mention.
        lab = _add_entity_to(c, rev, "示例实验室", kind="organization", name_en="Example Lab",
                             name_zh="示例实验室",
                             background={"text_en": "Example Lab is a fictional sample laboratory that "
                                                     "publishes synthetic reports.",
                                         "source_title": "Example Lab (sample page)",
                                         "source_url": "https://example.org/about",
                                         "source_lang": "en", "summarized_by": "collective/model-profile"})
        _add_entity_to(c, rev, "林一", kind="person", name_en="Lin Yi", name_zh="林一",
                       roles=[{"role": "研究负责人", "org": "Example Lab", "as_of": "2026-11-01",
                               "source_url": "https://example.org/about"}])
    add_annotation(rev, artifact_type="summary", artifact_id=sum_id, segment_id="c0",
                   text=CLAIM_TEXT, surface="Example Lab", kind="organization", entity_id=lab)
    snapshot.publish(art)
    doc = current_doc(art)["doc"]

    view = schemas.ArticleView.model_validate(doc)
    assert view.id == art and view.mode == "full"
    assert view.reading.mode == "full" and len(view.reading.segments) == 3
    assert view.provenance.summary is not None and view.provenance.translation is not None
    assert view.provenance.translation.review.reviewer == MODEL_B
    assert {a.layer for a in view.annotations} == {"en", "summary"}  # §8 layer names
    assert view.entities[0].roles[0].org == "Example Lab"
    # D-034: the card says how the Chinese name is said, tone marks included.
    assert next(c for c in view.entities if c.name_zh == "林一").name_pinyin == "Lín Yī"
    # nothing outside the §8 shape is stored
    assert set(doc) == set(schemas.ArticleView.model_fields)
    assert {a["sense_id"] for a in doc["annotations"]} == {sense_id, None}

    client = TestClient(create_app())
    resp = client.get(f"/api/articles/{art}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "full" and body["reading"]["segments"][0]["zh"] == SEG_ZH[1]
    assert body["provenance"]["translation"]["run"]["requested_model"] == MODEL_A
    assert body["annotations"][0]["surface"] in {"inference cost", "Example Lab"}

    withdraw.withdraw(art, actor="editor", reason="Sample withdrawal for the test.")
    gone = client.get(f"/api/articles/{art}")
    assert gone.status_code == 410 and gone.json().get("withdrawn") is True


# ─────────────── job handler ───────────────
def test_publish_job_handler_publishes_through_the_queue():
    from cain.jobs import queue, runner
    from cain.pipeline import registry

    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    add_summary(rev)
    add_classification(rev)
    registry.load_all()
    assert "publish" in runner.HANDLERS
    job_id = queue.enqueue("publish", {"article_id": art}, key=f"publish:{art}", priority=10)
    assert job_id is not None
    assert runner.run_one("test-worker", {}, 600) is True
    with db.conn() as c:
        job = c.execute("SELECT state, result FROM jobs WHERE id = %s", (job_id,)).fetchone()
    assert job["state"] == "succeeded" and job["result"]["published"] is True
    assert current_doc(art)["doc"]["mode"] == "summary_only"


def test_publish_job_without_article_is_dead():
    from cain.jobs import queue, runner
    from cain.pipeline import registry

    registry.load_all()
    job_id = queue.enqueue("publish", {}, key=f"publish:empty:{new_id('x')}", priority=10)
    runner.run_one("test-worker", {}, 600)
    with db.conn() as c:
        state = c.execute("SELECT state, error_class FROM jobs WHERE id = %s", (job_id,)).fetchone()
    assert state["state"] == "dead" and state["error_class"] == "permanent"


# ─────────────── the rights guard itself ───────────────

def test_assert_no_forbidden_catches_a_leaked_segment():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    add_summary(rev)
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    leaked = json.loads(json.dumps(doc))
    leaked["title_en"] = SEG_ZH[1]          # simulate a projection bug that copied source text
    with pytest.raises(AssertionError, match="rights leak"):
        projection.assert_no_forbidden(leaked, {"mode": "summary_only", "segments": [
            {"id": "s1", "text": SEG_ZH[1]}]})
    # short fragments below the guard length are not flagged (they are ordinary words)
    projection.assert_no_forbidden({"mode": "summary_only", "title_en": "示例"}, {
        "mode": "summary_only", "segments": [{"id": "s1", "text": "示例"}]})


def test_gate_evaluate_standalone_reports_mode_and_reason():
    src = add_source("summary_only")
    art, rev = add_article(src, segments=list(SEG_ZH.values()))
    sum_id = add_summary(rev)
    add_classification(rev)
    add_score(rev)
    decision = evaluate(None, art)
    assert decision.publishable and decision.mode == "summary_only"
    assert decision.summary_id == sum_id
    assert decision.translation_id is None
    assert decision.rights_mode == "summary_only"
    assert "don't allow republishing the full text" in decision.reason


def test_missing_article_is_not_publishable():
    decision = evaluate(None, new_id("art"))
    assert decision.publishable is False and decision.code == "missing"
