"""Screen / summarize / review_summary stages and the content-aware fake generators.

Covers SUM-01..05, CLS-01, RNK-01/02, OPN-03 and AC-04/05/08/09/10 at fixture level.
DB + fake provider only (no network); every article is obviously synthetic (示例/Example,
https://example.test). Handlers are invoked directly with synthetic Job objects.
"""
from __future__ import annotations

import copy
import pathlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import yaml
from publication_policy import legacy_publication  # noqa: F401  (fixture, used via pytestmark)

from cain import db
from cain.config import pipeline_config
from cain.ids import new_id
from cain.jobs import runner
from cain.jobs.queue import Job
from cain.jobs.runner import TransientError
from cain.pipeline import article_text, ranking, registry, review_summary, screen, summarize
from cain.prompts import load as load_prompt
from cain.providers import fake_generators, router

#: D-038 changed what happens *after* these stages (only complete articles publish). The routing
#: asserted here is the post-review route; the completeness policy itself is covered in
#: test_full_publish.py.
pytestmark = pytest.mark.usefixtures("legacy_publication")

FIXTURE_DIR = pathlib.Path(__file__).resolve().parents[2] / "fixtures" / "articles"

RANK_WEIGHTS = {"depth": 0.25, "originality": 0.25, "relevance": 0.20,
                "cross_cultural": 0.15, "evidence": 0.10, "freshness": 0.05}


# --------------------------------------------------------------------------- plumbing


@pytest.fixture(autouse=True)
def _stage_handlers():
    registry.load_all()


@pytest.fixture(autouse=True)
def _fresh_fake():
    fake = router.fake_provider()
    fake.reset()
    fake_generators.install()
    yield fake
    fake.reset()


@pytest.fixture(autouse=True)
def _clean(_fresh_fake, clean_db):
    """Every test starts from an empty database."""


def load_fixture(name: str) -> dict[str, Any]:
    return yaml.safe_load((FIXTURE_DIR / f"{name}.yaml").read_text(encoding="utf-8"))


def _published(fx: dict[str, Any]) -> datetime | None:
    raw = str(fx.get("published") or "")
    m = re.match(r"^-(\d+)d$", raw)
    if m:
        return datetime.now(UTC) - timedelta(days=int(m.group(1)))
    if raw:
        return datetime.fromisoformat(raw)
    return None


def seed(fx: dict[str, Any], *, status: str = "extracted", rights: str = "full",
         scope: str = "full_text", section_hint: str | None = None,
         duplicate_of: str | None = None, published: datetime | None = ...,
         source_id: str | None = None) -> tuple[str, str]:
    """Create source + article + revision + segments from a fixture dict; returns (art, rev)."""
    sid = source_id or f"src-{fx['id']}"
    art_id, rev_id = new_id("art"), new_id("rev")
    pub = _published(fx) if published is ... else published
    segments = fx.get("segments") or [] if scope != "title_only" else []
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, rights_mode, "
            "rights_basis, section_hint) VALUES (%s, %s, %s, %s, 'rss', %s, 'owned_fixture', %s)",
            (sid, f"Example {fx['id']}", f"https://example.test/{sid}", fx["source_type"],
             rights, section_hint),
        )
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, "
            "author_name, published_at, status, duplicate_of, language) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (art_id, sid, f"https://example.test/{sid}/a1", f"fp-{art_id}", fx["title"],
             fx.get("author"), pub, status, duplicate_of, fx.get("language")),
        )
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, "
            "extraction_scope, parser_version, rights_mode) "
            "VALUES (%s, %s, 1, %s, %s, %s, 'test-1', %s)",
            (rev_id, art_id, f"hash-{rev_id}", fx["title"], scope, rights),
        )
        for idx, seg in enumerate(segments, start=1):
            c.execute(
                "INSERT INTO source_segments (id, revision_id, ordinal, kind, text, text_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (f"{rev_id}:s{idx}", rev_id, idx, seg.get("kind", "p"), seg["text"], f"h{idx}"),
            )
    return art_id, rev_id


def _job(kind: str, payload: dict[str, Any]) -> Job:
    return Job(id=0, kind=kind, payload=payload, resource=None, priority=50, attempts=1,
               max_attempts=5, idempotency_key=f"test-{kind}-{new_id('x')}", lease_owner="test")


def _rows(table: str, **where: Any) -> list[dict[str, Any]]:
    with db.conn() as c:
        clause = " AND ".join(f"{k} = %s" for k in where) or "TRUE"
        vals = tuple(where.values())
        return [dict(r) for r in c.execute(
            f"SELECT * FROM {table} WHERE {clause} ORDER BY id", vals).fetchall()]


def _row(table: str, **where: Any) -> dict[str, Any] | None:
    rows = _rows(table, **where)
    return rows[-1] if rows else None


def _jobs(kind: str) -> list[dict[str, Any]]:
    return _rows("jobs", kind=kind)


def _status(article_id: str) -> tuple[str, str | None]:
    row = _row("articles", id=article_id)
    return row["status"], row["status_reason"]


def run_screen(art: str, rev: str) -> dict:
    return screen.handle(_job("screen", {"article_id": art, "revision_id": rev}))


def run_summarize(art: str, rev: str, **extra: Any) -> dict:
    return summarize.handle(_job("summarize", {"article_id": art, "revision_id": rev, **extra}))


def run_review(summary_id: str) -> dict:
    return review_summary.handle(_job("review_summary", {"summary_id": summary_id}))


def latest_summary(rev: str) -> dict[str, Any]:
    row = _row("summary_versions", revision_id=rev)
    assert row is not None, "expected a summary_versions row"
    return row


def full_pipeline(art: str, rev: str) -> dict[str, Any]:
    run_screen(art, rev)
    run_summarize(art, rev)
    s = latest_summary(rev)
    out = run_review(s["id"])
    return {"summary": s, "review": out}


# --------------------------------------------------------------------------- article_text


def test_segments_block_bounds_and_ids():
    segs = [{"id": f"rev_1:s{i}", "ordinal": i, "kind": "p", "text": "x" * 40} for i in range(1, 6)]
    block = article_text.segments_block(segs, 500, article_id="art_1")
    assert not block.truncated and len(block.included_ids) == 5
    assert "[s1] (p)" in block.text and block.text.startswith("<<<ARTICLE id=art_1>>>")
    small = article_text.segments_block(segs, 120, article_id="art_1")
    assert small.truncated and len(small.included_ids) < 5
    assert "[s" in small.text  # short ids only (SUM-02 addressing)


def test_full_id_maps_only_short_segment_ids():
    assert article_text.full_id("s12", "rev_1") == "rev_1:s12"
    assert article_text.full_id("rev_1:s12", "rev_1") is None
    assert article_text.full_id("t1", "rev_1") is None


# --------------------------------------------------------------------------- ranking (RNK-01)


def test_compute_score_renormalizes_known_dimensions():
    dims = {"depth": 0.4, "originality": 0.4, "relevance": 0.4, "cross_cultural": None,
            "evidence": None, "freshness": None}
    assert ranking.compute_score(dims, RANK_WEIGHTS) == pytest.approx(0.4)
    assert ranking.compute_score({**dims, "depth": None}, RANK_WEIGHTS) is None  # only 2 known
    assert ranking.compute_score(dict.fromkeys(RANK_WEIGHTS), RANK_WEIGHTS) is None


def test_freshness_dimension_shape():
    now = datetime(2026, 1, 20, 12, tzinfo=UTC)
    assert ranking.freshness_dimension(now - timedelta(hours=12), now=now) == 1.0
    week = ranking.freshness_dimension(now - timedelta(days=7), now=now)
    assert week is not None and 0.2 < week < 1.0
    assert ranking.freshness_dimension(now - timedelta(days=30), now=now) == ranking.FRESHNESS_FLOOR
    assert ranking.freshness_dimension(None, now=now) is None  # unknown ≠ zero (ING-05)
    old = now - timedelta(days=100)
    assert ranking.freshness_dimension(old, is_archival=True, now=now) is None  # no penalty (AC-05)


# --------------------------------------------------------------------------- screen


def test_handlers_are_registered():
    for kind in ("screen", "summarize", "review_summary"):
        assert kind in runner.HANDLERS


def test_screen_stores_classification_and_score_with_policy_version():
    fx = load_fixture("interview-sample")
    art, rev = seed(fx)
    out = run_screen(art, rev)

    cls = _row("classifications", revision_id=rev)
    assert cls is not None and out["screened"]
    assert "interview" in cls["forms"] and "opinion" in cls["forms"]  # CLS-01: not exclusive
    assert cls["section"] == "voices" and cls["relevant"] and not cls["spam"]
    assert cls["evidence"]["rationale"] and cls["evidence"]["prompt_id"] == load_prompt("screen").id

    score = _row("article_scores", revision_id=rev)
    assert score["policy_version"] == str(pipeline_config()["ranking"]["policy_version"])
    dims = score["dimensions"]
    assert set(dims) == {"depth", "originality", "relevance", "cross_cultural", "evidence",
                         "freshness", "lead_appeal"}
    assert dims["freshness"] is not None and 0.2 <= dims["freshness"] <= 1.0
    assert score["score"] is not None and 0.0 < score["score"] <= 1.0
    assert score["run_id"] == _row("processing_runs", article_id=art, stage="screen")["id"]

    assert _status(art) == ("enriching", "screen passed threshold")
    jobs = _jobs("summarize")
    assert len(jobs) == 1
    assert jobs[0]["idempotency_key"].startswith(f"summarize:{art}:{rev}:")
    assert jobs[0]["resource"] == "model:flash"


def test_screen_spam_skipped_without_enrichment_or_publish():
    art, rev = seed(load_fixture("release-spam"))
    out = run_screen(art, rev)
    assert out.get("skipped") == "spam"
    assert _row("classifications", revision_id=rev)["spam"] is True
    assert _status(art) == ("skipped", "spam")
    assert _jobs("summarize") == [] and _jobs("publish") == []


def test_screen_low_score_skips_and_offers_nothing_to_publish():
    fake = router.fake_provider()
    fake.script["ScreenOutput"] = [{
        "title_en": "Sample: low", "forms": ["news"], "section": "industry_society",
        "relevant": True, "spam": False, "depth": 0.1, "originality": 0.1, "relevance": 0.1,
        "cross_cultural": 0.1, "evidence": 0.1, "rationale": "sample below threshold",
    }]
    art, rev = seed(load_fixture("opinion-with-caveats"))
    out = run_screen(art, rev)
    assert out.get("skipped") == "below_threshold"
    assert _status(art) == ("skipped", "below_threshold")
    assert _row("article_scores", revision_id=rev)["score"] < 0.35
    assert _jobs("summarize") == []
    # D-038: the site lists complete articles only, so a skipped item is not offered to the publisher
    assert _jobs("publish") == []


def test_screen_is_idempotent_per_revision_and_config():
    art, rev = seed(load_fixture("benchmark-claim-lab"))
    run_screen(art, rev)
    again = run_screen(art, rev)
    assert "already_screened" in again
    assert len(_rows("classifications", revision_id=rev)) == 1
    assert len(_rows("article_scores", revision_id=rev)) == 1


def test_screen_duplicate_copy_skipped_without_model_call():
    other, _ = seed(load_fixture("opinion-with-caveats"))
    art, rev = seed(load_fixture("opinion-with-caveats"), duplicate_of=other, source_id="src-synd")
    out = run_screen(art, rev)
    assert out.get("skipped") == "duplicate"
    assert _status(art) == ("skipped", f"duplicate_of:{other}")
    assert _rows("processing_runs", stage="screen") == []


def test_screen_title_only_uses_the_source_hint_without_a_model_call():
    art, rev = seed(load_fixture("old-technical-essay"), scope="title_only",
                    rights="link_only", section_hint="open_source")
    out = run_screen(art, rev)
    assert out.get("skipped_model") == "title_only"
    assert _rows("processing_runs", stage="screen") == []
    cls = _row("classifications", revision_id=rev)
    assert cls["section"] == "open_source" and cls["run_id"] is None
    assert cls["evidence"]["basis"] == "source_default"
    assert cls["evidence"]["prompt_id"] == load_prompt("screen").id
    assert _jobs("publish") == []  # D-038: a link_only title never becomes a story on the site


def test_screen_archival_essay_scores_without_freshness_signal():  # AC-05
    art, rev = seed(load_fixture("old-technical-essay"))
    run_screen(art, rev)
    score = _row("article_scores", revision_id=rev)
    assert score["dimensions"]["freshness"] is None  # old ≠ penalised
    assert score["score"] is not None  # still rankable from the five model dimensions
    assert _row("classifications", revision_id=rev)["section"] == "models_research"


def test_screen_daily_cap_skips_without_publishing():
    art, rev = seed(load_fixture("benchmark-claim-lab"))
    # The cap's worth of summaries already produced for this source today (synthetic filler rows).
    cap = int(pipeline_config()["stages"]["enrich_per_source_daily"])
    other_art, other_rev = seed(load_fixture("benchmark-claim-lab"), source_id=f"src-{art}")
    with db.conn() as c:
        c.execute("UPDATE articles SET source_id = %s WHERE id = %s",
                  (_row("articles", id=art)["source_id"], other_art))
        for v in range(1, cap + 1):
            run_id = new_id("run")
            c.execute(
                "INSERT INTO processing_runs (id, stage, provider, requested_model, started_at, "
                "outcome) VALUES (%s, 'summarize', 'fake', 'm', now(), 'ok')", (run_id,))
            c.execute(
                "INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, "
                "title_en, data, status) VALUES (%s, %s, %s, %s, 'full_text', 'sample', "
                "'{}'::jsonb, 'passed')",
                (new_id("sum"), other_rev, run_id, v),
            )
    out = run_screen(art, rev)
    assert out.get("skipped") == "daily_cap"
    assert _status(art) == ("skipped", "daily_cap")
    assert _jobs("publish") == [] and _jobs("summarize") == []



def test_screen_skips_posts_older_than_the_enrichment_age_limit():
    """A new source's first poll hands over its whole feed; old posts are scored but never enriched."""
    limit = int(pipeline_config()["stages"]["enrich_max_age_days"])
    old_art, old_rev = seed(load_fixture("benchmark-claim-lab"),
                            published=datetime.now(UTC) - timedelta(days=limit + 5))
    out = run_screen(old_art, old_rev)
    assert out.get("skipped") == "too_old"
    assert _status(old_art) == ("skipped", "too_old")
    assert _row("article_scores", revision_id=old_rev)["score"] is not None  # still scored
    assert _jobs("summarize") == []

    new_art, new_rev = seed(load_fixture("benchmark-claim-lab"), source_id="src-age-recent",
                            published=datetime.now(UTC) - timedelta(days=limit - 5))
    assert run_screen(new_art, new_rev).get("skipped") is None
    assert len(_jobs("summarize")) == 1


# --------------------------------------------------------------------------- summarize


def test_summarize_stores_pending_review_with_full_segment_ids():
    art, rev = seed(load_fixture("interview-sample"))
    run_screen(art, rev)
    out = run_summarize(art, rev)

    s = latest_summary(rev)
    assert s["status"] == "pending_review" and s["version"] == 1 and s["id"] == out["summary_id"]
    assert s["input_scope"] == "full_text"
    data = s["data"]
    assert data["tldr"], "fake generator should produce bullets for full text"
    included = {seg["id"] for seg in _rows("source_segments", revision_id=rev)}
    for claim in data["tldr"]:
        assert claim["segment_ids"], "every bullet must carry evidence"
        assert set(claim["segment_ids"]) <= included  # full ids, stored back-mapped
        assert "unsupported" not in claim

    # AC-04/OPN-03 at fixture level: interview arguments stay attributed to their speakers.
    opinions = [c for c in data["tldr"] if c["claim_type"] == "attributed_opinion"]
    assert opinions and all(c["speaker"] for c in opinions)
    assert {c["speaker"] for c in opinions} & {"张明", "李华"}

    jobs = _jobs("review_summary")
    assert len(jobs) == 1 and jobs[0]["idempotency_key"].startswith(f"review_summary:{s['id']}:")
    assert jobs[0]["resource"] == "model:" + pipeline_config()["roles"]["review_summary"]


def test_summarize_title_only_never_calls_the_model_and_publishes():  # SUM-02
    fake = router.fake_provider()
    fake.script["StructuredSummary"] = [{"title_en": "unused", "input_scope": "title_only",
                                         "tldr": []}]
    art, rev = seed(load_fixture("old-technical-essay"), scope="title_only", rights="link_only")
    out = run_summarize(art, rev)
    assert out.get("skipped_model") == "title_only"
    assert len(fake.script["StructuredSummary"]) == 1  # generator/script untouched
    assert _rows("summary_versions", revision_id=rev) == []
    assert _rows("processing_runs", stage="summarize") == []
    assert len(_jobs("publish")) == 1


def test_summarize_drops_unknown_evidence_and_flags_unsupported_bullets():
    fake = router.fake_provider()
    fake.script["StructuredSummary"] = [{
        "title_en": "Sample: merged", "input_scope": "full_text",
        "tldr": [
            {"text": "Real bullet.", "claim_type": "reported_fact", "segment_ids": ["s1", "s99"]},
            {"text": "Invented bullet.", "claim_type": "reported_fact", "segment_ids": ["s404"]},
        ],
    }]
    art, rev = seed(load_fixture("benchmark-claim-lab"))
    out = run_summarize(art, rev)
    data = latest_summary(rev)["data"]
    b0, b1 = data["tldr"][0], data["tldr"][1]
    assert b0["segment_ids"] == [f"{rev}:s1"] and "unsupported" not in b0
    assert b1["segment_ids"] == [] and b1["unsupported"] is True
    warnings = " ".join(data["_validation"]["warnings"])
    assert "s404" in warnings and "unsupported" in warnings
    assert out["validation_warnings"] == data["_validation"]["warnings"]


def test_summarize_retry_includes_reviewer_feedback_block():
    art, rev = seed(load_fixture("opinion-with-caveats"))
    run_summarize(art, rev)
    seen: list[str] = []
    fake = router.fake_provider()
    real = fake.generate_structured

    def spy(**kwargs: Any):
        seen.append(kwargs["user"])
        return real(**kwargs)

    fake.generate_structured = spy  # type: ignore[method-assign]
    try:
        run_summarize(art, rev, feedback=["major/unsupported: bullet 2 adds a number"])
    finally:
        fake.generate_structured = real  # type: ignore[method-assign]
    assert len(seen) == 1 and "Reviewer feedback to address:" in seen[0]
    assert "bullet 2 adds a number" in seen[0]
    assert latest_summary(rev)["version"] == 2
    assert latest_summary(rev)["supersedes"]  # points at version 1


# --------------------------------------------------------------------------- review_summary


def test_review_full_pass_sets_passed_and_enqueues_translate():
    art, rev = seed(load_fixture("benchmark-claim-lab"))
    out = full_pipeline(art, rev)
    s = out["summary"]
    review = _row("review_versions", target_id=s["id"])
    assert review["reviewer_kind"] == "model" and review["result"] == "passed"
    assert review["scope"] == "full" and review["independent"] is True
    assert review["reviewer"] == f"fake/{pipeline_config()['models'][pipeline_config()['roles']['review_summary']]}"
    seg_ids = {seg["id"] for seg in _rows("source_segments", revision_id=rev)}
    assert set(review["covered_segment_ids"]) == seg_ids
    assert latest_summary(rev)["status"] == "passed"
    assert out["review"]["next_stage"] == "translate"
    jobs = _jobs("translate")
    assert len(jobs) == 1 and jobs[0]["idempotency_key"].startswith(f"translate:{art}:{rev}:")
    assert _jobs("annotate") == []  # annotation follows the translation, not the summary


def test_review_pass_with_full_rights_enqueues_translate():
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="full")
    full_pipeline(art, rev)
    assert len(_jobs("translate")) == 1
    assert _jobs("translate")[0]["idempotency_key"].startswith(f"translate:{art}:{rev}:")
    assert _jobs("annotate") == []


def test_review_major_finding_blocks_and_retries_until_attempt_cap():  # AC-10
    fake = router.fake_provider()
    major = {"result": "issues", "covered_segment_ids": ["s1", "s2", "s3", "s4", "s5"],
             "findings": [{"severity": "major", "category": "unsupported",
                           "explanation": "Bullet 2 states a number absent from the text.",
                           "segment_ids": ["s2"]}]}
    art, rev = seed(load_fixture("benchmark-claim-lab"))
    run_screen(art, rev)
    run_summarize(art, rev)
    s1 = latest_summary(rev)
    fake.script["ReviewOutput"] = [major]
    out = run_review(s1["id"])
    assert out["status"] == "issues" and out["retry_enqueued"]
    assert latest_summary(rev)["status"] == "issues"  # cannot pass the gate (AC-10)
    assert _jobs("annotate") == [] and _jobs("translate") == []
    retries = [j for j in _jobs("summarize") if j["idempotency_key"].endswith(":retry1")]
    assert len(retries) == 1
    assert "major/unsupported" in retries[0]["payload"]["feedback"][0]

    # The capped retry loop: version 2 fails review too → no third attempt, pipeline moves on.
    fake.script["ReviewOutput"] = [major]
    summarize.handle(_job("summarize", retries[0]["payload"]))
    s2 = latest_summary(rev)
    assert s2["version"] == 2 and s2["supersedes"] == s1["id"]
    fake.script["ReviewOutput"] = [major]
    out2 = run_review(s2["id"])
    assert out2["status"] == "issues" and "retry_enqueued" not in out2
    assert [j for j in _jobs("summarize") if "retry" in j["idempotency_key"]] == retries  # capped
    # proceeds with the failing status visible to the gate (D-038: the route now runs through translate)
    assert len(_jobs("translate")) == 1


def test_review_invalid_output_raises_transient_and_stores_no_pass():  # AC-08
    fake = router.fake_provider()
    fake.script["ReviewOutput"] = ["invalid"]
    art, rev = seed(load_fixture("interview-sample"))
    run_screen(art, rev)
    run_summarize(art, rev)
    s = latest_summary(rev)
    with pytest.raises(TransientError):
        run_review(s["id"])
    assert _rows("review_versions", target_id=s["id"]) == []
    assert latest_summary(rev)["status"] == "pending_review"
    assert _row("processing_runs", stage="review_summary", outcome="invalid_output") is not None


def test_review_partial_coverage_is_not_a_full_pass():  # AC-08
    fake = router.fake_provider()
    fake.script["ReviewOutput"] = [{"result": "passed", "covered_segment_ids": ["s1"],
                                    "findings": []}]
    art, rev = seed(load_fixture("interview-sample"))
    run_screen(art, rev)
    run_summarize(art, rev)
    s = latest_summary(rev)
    out = run_review(s["id"])
    review = _row("review_versions", target_id=s["id"])
    assert review["scope"] == "partial"
    assert out["status"] == "issues" and out["retry_enqueued"]  # subset check ≠ clean pass


def test_review_same_model_as_author_is_recorded_not_independent(monkeypatch):
    from cain.providers import router as router_module
    cfg = copy.deepcopy(pipeline_config())
    cfg["roles"]["review_summary"] = cfg["roles"]["summarize"]  # both 'flash'
    monkeypatch.setattr(router_module, "pipeline_config", lambda: cfg)
    art, rev = seed(load_fixture("opinion-with-caveats"))
    full_pipeline(art, rev)
    review = _row("review_versions", target_id=latest_summary(rev)["id"])
    assert review["independent"] is False
    assert review["reviewer"] == f"fake/{cfg['models']['flash']}"


def test_review_of_unsupported_bullet_blocks_even_when_model_passes():
    fake = router.fake_provider()
    fake.script["StructuredSummary"] = [{
        "title_en": "Sample: invented", "input_scope": "full_text",
        "tldr": [{"text": "This claim is not in the text.", "claim_type": "reported_fact",
                  "segment_ids": ["s777"]}],
    }]
    art, rev = seed(load_fixture("interview-sample"))
    run_screen(art, rev)
    run_summarize(art, rev)
    s = latest_summary(rev)
    out = run_review(s["id"])  # generator review: passed + full coverage
    assert out["status"] == "issues"  # the unsupported flag is a finding the gate cannot ignore
    assert latest_summary(rev)["status"] == "issues"


def test_review_minor_only_respects_allow_minor_config(monkeypatch):
    fake = router.fake_provider()
    fake.script["ReviewOutput"] = [{"result": "passed_minor",
                                    "covered_segment_ids": ["s1", "s2", "s3", "s4", "s5", "s6"],
                                    "findings": [{"severity": "minor", "category": "note",
                                                  "explanation": "Slightly imprecise wording."}]}]
    art, rev = seed(load_fixture("opinion-with-caveats"))
    allow_cfg = copy.deepcopy(pipeline_config())
    allow_cfg.setdefault("review", {})["allow_minor"] = True
    import cain.pipeline.review_summary as rs
    monkeypatch.setattr(rs, "pipeline_config", lambda: allow_cfg)
    full_pipeline(art, rev)
    assert latest_summary(rev)["status"] == "passed_minor"
    assert len(_jobs("translate")) == 1

    # With allow_minor = false the same minor-only review is gated to issues (VER-04).
    strict_cfg = copy.deepcopy(allow_cfg)
    strict_cfg["review"]["allow_minor"] = False
    monkeypatch.setattr(rs, "pipeline_config", lambda: strict_cfg)
    fake.script["ReviewOutput"] = [{"result": "passed_minor",
                                    "covered_segment_ids": ["s1", "s2", "s3", "s4", "s5", "s6"],
                                    "findings": [{"severity": "minor", "category": "style",
                                                  "explanation": "Wordy bullet."}]}]
    art2, rev2 = seed(load_fixture("interview-sample"), source_id="src-strict-minor")
    full_pipeline(art2, rev2)
    assert latest_summary(rev2)["status"] == "issues"


def test_end_to_end_fixture_sweep_keeps_state_consistent():
    """Every non-spam fixture flows screen→summarize→review to a gated, reviewable state."""
    for name in ("interview-sample", "old-technical-essay", "opinion-with-caveats",
                 "benchmark-claim-lab", "traditional-licence-post"):
        art, rev = seed(load_fixture(name), source_id=f"src-{name}-sweep")
        out = full_pipeline(art, rev)
        status = latest_summary(rev)["status"]
        assert status in ("passed", "passed_minor"), (name, status, out)
        assert out["review"]["next_stage"] in ("annotate", "translate")


def test_screen_v3_stores_lead_appeal_outside_the_score():
    """D-036: lead_appeal only decides the front-page lead; the column score ignores it."""
    base = {"title_en": "Sample: derivation", "forms": ["research"], "section": "models_research",
            "relevant": True, "spam": False, "depth": 0.9, "originality": 0.8, "relevance": 0.7,
            "cross_cultural": 0.6, "evidence": 0.8, "rationale": "sample derivation"}
    fake = router.fake_provider()
    fake.script["ScreenOutput"] = [{**base, "lead_appeal": 0.15}]
    art, rev = seed(load_fixture("benchmark-claim-lab"))
    run_screen(art, rev)
    low = _row("article_scores", revision_id=rev)
    assert low["dimensions"]["lead_appeal"] == 0.15

    fake.script["ScreenOutput"] = [{**base, "lead_appeal": 0.95}]
    art2, rev2 = seed(load_fixture("opinion-with-caveats"))
    run_screen(art2, rev2)
    high = _row("article_scores", revision_id=rev2)
    assert high["dimensions"]["lead_appeal"] == 0.95
    assert high["score"] == pytest.approx(low["score"], abs=0.05), "appeal is not part of the score"


def test_the_screen_prompt_in_use_asks_for_lead_appeal():
    from cain.prompts import load

    prompt = load("screen")
    assert prompt.version >= 3 and "lead_appeal" in prompt.system
