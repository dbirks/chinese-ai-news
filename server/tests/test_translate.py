"""``translate`` / ``review_translation``: rights gate, chunking, versioning, fidelity review.

Covers TRN-01..07, VER-01..06 and AC-06/07/08 at fixture level, plus AC-20 support (refused
content never becomes a translation row). DB + fake provider only — no network; the only article
text is the obviously synthetic fixture (示例 / SampleOne / example.test). Handlers are invoked
directly with synthetic Job objects and the fake provider is scripted per test.
"""
from __future__ import annotations

import copy
import pathlib
from typing import Any

import pytest
import yaml

from cain import db
from cain.config import pipeline_config
from cain.glossary import lookup as glossary_lookup
from cain.ids import new_id
from cain.jobs import runner
from cain.jobs.queue import Job
from cain.jobs.runner import RightsDenied, TransientError
from cain.pipeline import registry, review_translation, translate
from cain.providers import fake_generators, router

FIXTURE_DIR = pathlib.Path(__file__).resolve().parents[2] / "fixtures" / "articles"
NEGATION = "这并不意味着模型已经超过了所有竞争对手"


# --------------------------------------------------------------------------- plumbing


@pytest.fixture(autouse=True)
def _stage_handlers():
    registry.load_all()


@pytest.fixture(autouse=True)
def _clean(clean_db):
    """Empty database, fresh fake provider (scripts + generators), fresh glossary cache."""
    fake = router.fake_provider()
    fake.reset()
    fake_generators.install()
    glossary_lookup.invalidate_cache()
    yield fake
    fake.reset()
    glossary_lookup.invalidate_cache()


@pytest.fixture
def fake(_clean):
    return _clean


@pytest.fixture
def calls(fake, monkeypatch) -> list[dict[str, Any]]:
    """Every provider call in this test: {model, system, user, schema, ...}."""
    recorded: list[dict[str, Any]] = []
    real = fake.generate_structured

    def wrapped(**kwargs: Any):
        recorded.append(dict(kwargs))
        return real(**kwargs)

    monkeypatch.setattr(fake, "generate_structured", wrapped)
    return recorded


def load_fixture(name: str) -> dict[str, Any]:
    return yaml.safe_load((FIXTURE_DIR / f"{name}.yaml").read_text(encoding="utf-8"))


def eval_fixture() -> dict[str, Any]:
    return load_fixture("translation_eval")


def seed(fx: dict[str, Any], *, rights: str = "full", allow_model: bool = True,
         max_excerpt: int = 0, status: str = "enriching", source_id: str | None = None,
         segments: list[dict[str, str]] | None = None) -> tuple[str, str]:
    """Create source + article + revision + segments from a fixture dict; returns (art, rev)."""
    sid = source_id or f"src-{fx['id']}"
    art_id, rev_id = new_id("art"), new_id("rev")
    segs = fx["segments"] if segments is None else segments
    with db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, rights_mode, rights_basis, "
            "allow_model_processing, max_excerpt_chars) "
            "VALUES (%s, %s, %s, %s, 'rss', %s, 'owned_fixture', %s, %s)",
            (sid, f"Example {fx['id']}", f"https://example.test/{sid}", fx["source_type"], rights,
             allow_model, max_excerpt),
        )
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, "
            "author_name, status, language) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (art_id, sid, f"https://example.test/{sid}/a1", f"fp-{art_id}", fx["title"],
             fx.get("author"), status, fx.get("language")),
        )
        c.execute(
            "INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, "
            "extraction_scope, parser_version, rights_mode) "
            "VALUES (%s, %s, 1, %s, %s, 'full_text', 'test-1', %s)",
            (rev_id, art_id, f"hash-{rev_id}", fx["title"], rights),
        )
        for idx, seg in enumerate(segs, start=1):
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
        return [dict(r) for r in c.execute(
            f"SELECT * FROM {table} WHERE {clause} ORDER BY id", tuple(where.values())).fetchall()]


def _row(table: str, **where: Any) -> dict[str, Any] | None:
    rows = _rows(table, **where)
    return rows[-1] if rows else None


def _jobs(kind: str) -> list[dict[str, Any]]:
    return _rows("jobs", kind=kind)


def run_translate(art: str, rev: str, **extra: Any) -> dict:
    return translate.handle(_job("translate", {"article_id": art, "revision_id": rev, **extra}))


def run_review(translation_id: str) -> dict:
    return review_translation.handle(_job("review_translation", {"translation_id": translation_id}))


def latest_translation(rev: str) -> dict[str, Any]:
    rows = _rows("translation_versions", revision_id=rev)
    assert rows, "expected a translation_versions row"
    return rows[-1]


def source_ids(rev: str) -> list[str]:
    return [s["id"] for s in _rows("source_segments", revision_id=rev)]


def short_ids(rev: str) -> list[str]:
    return [s.rsplit(":", 1)[1] for s in source_ids(rev)]


def covered_ids(translation: dict[str, Any]) -> list[str]:
    return [sid for seg in translation["segments"] for sid in seg["source_segment_ids"]]


def scripted_translation(fx: dict[str, Any], *, overrides: dict[str, str] | None = None,
                        drop: list[str] | None = None) -> dict[str, Any]:
    """A TranslationOutput payload aligned to the fixture: one English segment per source segment.

    Code segments are left out on purpose — the stage must never send them to a model (TRN-03), so
    an output that claims one is rejected as unusable and is tested separately.
    """
    overrides = overrides or {}
    drop = set(drop or [])
    out: list[dict[str, Any]] = []
    for idx, seg in enumerate(fx["segments"], start=1):
        sid = f"s{idx}"
        if sid in drop or seg.get("kind") == "code":
            continue
        out.append({"id": f"t{len(out) + 1}", "source_segment_ids": [sid],
                    "text": overrides.get(sid) or f"EN: {seg['text'][:60]}"})
    return {"segments": out, "warnings": []}


def scripted_review(*, cover: list[str], findings: list[dict[str, Any]] | None = None,
                   result: str = "passed") -> dict[str, Any]:
    return {"result": result, "covered_segment_ids": list(cover), "findings": findings or []}


def major_finding(sid: str, tid: str = "t3") -> dict[str, Any]:
    return {"severity": "major", "category": "negation", "segment_ids": [sid],
            "translation_segment_ids": [tid],
            "explanation": "The negation was dropped: the source says this does NOT mean that.",
            "suggestion": "Restore 'does not mean' and keep the qualification."}


def long_segments(n: int, size: int) -> list[dict[str, str]]:
    return [{"kind": "p", "text": "示" * (size - len(f"[s{i}] (p) ")) + f" 第{i}段"}
            for i in range(1, n + 1)]


def add_summary(rev: str, status: str = "passed") -> str:
    run_id = new_id("run")
    summary_id = new_id("sum")
    with db.conn() as c:
        c.execute("INSERT INTO processing_runs (id, stage, provider, requested_model, started_at, "
                  "outcome) VALUES (%s, 'summarize', 'fake', 'm', now(), 'ok')", (run_id,))
        c.execute("INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, "
                  "title_en, data, status) VALUES (%s, %s, %s, 1, 'full_text', 'sample', "
                  "'{}'::jsonb, %s)", (summary_id, rev, run_id, status))
    return summary_id


def exhaust_translation_loop(fake, art: str, rev: str) -> dict[str, Any]:
    """Two failing reviews (``max_revision_attempts``): returns the second review's result."""
    out = run_translate(art, rev)
    fake.script["ReviewOutput"] = [scripted_review(cover=short_ids(rev), result="issues",
                                                  findings=[major_finding("s3")])]
    run_review(out["translation_id"])
    retry = [j for j in _jobs("translate") if "retry" in j["idempotency_key"]][-1]
    translate.handle(_job("translate", retry["payload"]))
    v2 = latest_translation(rev)
    fake.script["ReviewOutput"] = [scripted_review(cover=short_ids(rev), result="issues",
                                                  findings=[major_finding("s3")])]
    return run_review(v2["id"])


# --------------------------------------------------------------------------- rights gate (AC-20 support)


def test_handlers_are_registered():
    assert "translate" in runner.HANDLERS and "review_translation" in runner.HANDLERS


@pytest.mark.parametrize("rights", ["summary_only", "link_only"])
def test_translate_refuses_without_translation_rights(rights: str):  # AC-20, VER-05
    art, rev = seed(eval_fixture(), rights=rights)
    with pytest.raises(RightsDenied):
        run_translate(art, rev)
    assert _rows("translation_versions", revision_id=rev) == []
    assert _rows("processing_runs", stage="translate") == []  # refused before any model call
    assert _jobs("review_translation") == []


def test_translate_refuses_when_the_source_forbids_model_processing():  # TRN-07, RIGHTS-02
    art, rev = seed(eval_fixture(), rights="full", allow_model=False)
    with pytest.raises(RightsDenied):
        run_translate(art, rev)
    assert _rows("translation_versions", revision_id=rev) == []
    assert _rows("processing_runs", stage="translate") == []


def test_translate_refuses_an_excerpt_budget_that_fits_nothing():
    art, rev = seed(eval_fixture(), rights="excerpt", max_excerpt=4)
    with pytest.raises(RightsDenied):
        run_translate(art, rev)
    assert _rows("translation_versions", revision_id=rev) == []


def test_missing_revision_id_is_permanent():
    with pytest.raises(runner.PermanentError):
        translate.handle(_job("translate", {"article_id": "art_x"}))


# --------------------------------------------------------------------------- translate (TRN-01..05)


def test_full_rights_translation_covers_every_segment_exactly_once():  # TRN-01/03
    fx = eval_fixture()
    art, rev = seed(fx, rights="full")
    out = run_translate(art, rev)
    trn = latest_translation(rev)
    assert trn["id"] == out["translation_id"] and trn["version"] == 1
    assert trn["status"] == "pending_review" and trn["supersedes"] is None
    assert trn["scope"] == "full" and trn["source_lang"] == "zh-Hans" and trn["target_lang"] == "en"
    assert trn["complete"] is True and out["complete"] is True
    covered = covered_ids(trn)
    assert sorted(covered) == sorted(source_ids(rev))  # every segment aligned, none lost
    assert len(covered) == len(set(covered))  # ... and none claimed twice
    assert [seg["id"] for seg in trn["segments"]] == [f"t{i}" for i in range(1, len(fx["segments"]) + 1)]
    jobs = _jobs("review_translation")
    assert len(jobs) == 1 and jobs[0]["payload"] == {"translation_id": trn["id"]}
    assert jobs[0]["idempotency_key"].startswith(f"review_translation:{trn['id']}:")
    assert jobs[0]["resource"] == "model:" + pipeline_config()["roles"]["review_translation"]


def test_code_segments_are_copied_verbatim_and_never_sent_to_model(calls):  # TRN-03
    fx = eval_fixture()
    code_index = next(i for i, s in enumerate(fx["segments"], start=1) if s.get("kind") == "code")
    art, rev = seed(fx, rights="full", source_id="src-code")
    run_translate(art, rev)
    trn = latest_translation(rev)
    piece = next(s for s in trn["segments"] if s["source_segment_ids"] == [f"{rev}:s{code_index}"])
    assert piece["text"] == fx["segments"][code_index - 1]["text"]  # byte-identical
    assert "vram_gb" not in "".join(c["user"] for c in calls)  # no model ever saw the code


def test_glossary_hints_from_approved_entries_reach_the_system_prompt(calls):  # TRN-04
    art, rev = seed(eval_fixture(), rights="full", source_id="src-hints")
    with db.conn() as c:
        for surface, pinyin, english in (("推理", "tuī lǐ", "inference"),
                                        ("算力", "suàn lì", "compute")):
            gid = new_id("gls")
            c.execute("INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category) "
                      "VALUES (%s, %s, %s, %s, 'technical')", (gid, surface, pinyin, pinyin))
            for ordinal, text in enumerate((english, "second sense"), start=1):
                c.execute("INSERT INTO glossary_senses (id, entry_id, ordinal, english) "
                          "VALUES (%s, %s, %s, %s)", (new_id("gse"), gid, ordinal, text))
    glossary_lookup.invalidate_cache()
    run_translate(art, rev)
    system = calls[0]["system"]
    assert "推理 = inference" in system and "算力 = compute" in system  # first sense per entry
    assert "second sense" not in system
    assert "{glossary_hints}" not in system  # never ship an unfilled template to a model


def test_an_excerpt_of_only_code_calls_no_model_and_moves_on(fake, calls):  # TRN-03/07
    art, rev = seed(eval_fixture(), rights="excerpt", max_excerpt=400, source_id="src-codeonly",
                    segments=[{"kind": "code", "text": "print(1)  # 示例输出"},
                              {"kind": "code", "text": "echo 示例"}])
    out = run_translate(art, rev)
    assert out.get("skipped") == "nothing_to_translate"
    assert calls == [] and _rows("processing_runs", stage="translate") == []
    assert _rows("translation_versions", revision_id=rev) == []
    assert len(_jobs("annotate")) == 1


def test_translation_versions_increment_and_never_overwrite(fake):  # TRN-05
    fx = eval_fixture()
    art, rev = seed(fx, rights="full", source_id="src-versions")
    add_summary(rev)
    first = run_translate(art, rev)["translation_id"]
    v1 = _row("translation_versions", id=first)
    snapshot = dict(v1)
    fake.script["TranslationOutput"] = [scripted_translation(
        fx, overrides={"s3": "EN: This means the model has beaten every competitor."})]
    second = run_translate(art, rev)["translation_id"]

    versions = _rows("translation_versions", revision_id=rev)
    assert [v["version"] for v in versions] == [1, 2]
    assert second != first and versions[1]["supersedes"] == first
    assert versions[1]["status"] == "pending_review"
    assert dict(_row("translation_versions", id=first)) == snapshot  # append-only artifact
    assert len(_jobs("review_translation")) == 2  # one review job per version, never shared


def test_excerpt_rights_translates_only_what_the_excerpt_may_show():  # AC-20, VER-05
    art, rev = seed(eval_fixture(), rights="excerpt", max_excerpt=150, source_id="src-excerpt")
    run_translate(art, rev)
    trn = latest_translation(rev)
    assert trn["scope"] == "excerpt" and trn["complete"] is True
    segs = sorted(_rows("source_segments", revision_id=rev), key=lambda s: s["ordinal"])
    shown = [s for s in segs if s["id"] in set(covered_ids(trn))]
    excluded = [s for s in segs if s["id"] not in set(covered_ids(trn))]
    assert shown and excluded, "an excerpt must translate a prefix, not everything or nothing"
    assert [s["ordinal"] for s in shown] == list(range(1, len(shown) + 1))
    used = sum(len(s["text"]) for s in shown)
    assert used <= 150 and used + len(excluded[0]["text"]) > 150  # budget honoured, not arbitrary


def test_merged_segments_keep_every_source_id_and_are_emitted_once(fake):  # TRN-03
    fx = eval_fixture()
    art, rev = seed(fx, rights="full", source_id="src-merge")
    merged = scripted_translation(fx)
    merged["segments"] = [s for s in merged["segments"] if s["source_segment_ids"] != ["s1"]]
    for seg in merged["segments"]:
        if seg["source_segment_ids"] == ["s2"]:
            seg["source_segment_ids"] = ["s1", "s2"]
            seg["text"] = "EN: merged heading and sample notice"
    fake.script["TranslationOutput"] = [merged]
    run_translate(art, rev)
    trn = latest_translation(rev)
    assert trn["complete"] is True
    assert sorted(covered_ids(trn)) == sorted(source_ids(rev))
    ids = [seg["id"] for seg in trn["segments"]]
    assert len(ids) == len(set(ids)) == len(fx["segments"]) - 1


    merged_piece = next(s for s in trn["segments"] if len(s["source_segment_ids"]) == 2)
    assert merged_piece["source_segment_ids"] == [f"{rev}:s1", f"{rev}:s2"]


def test_a_missing_segment_is_recorded_incomplete_with_a_warning(fake):  # TRN-07, VER-01
    fx = eval_fixture()
    art, rev = seed(fx, rights="full", source_id="src-omit")
    last = f"s{len(fx['segments'])}"
    fake.script["TranslationOutput"] = [scripted_translation(fx, drop=[last])]
    out = run_translate(art, rev)
    trn = latest_translation(rev)
    assert trn["complete"] is False and out["complete"] is False
    assert last not in covered_ids(trn)
    assert f"{last} missing from translation" in " | ".join(trn["warnings"])


def test_duplicated_or_invented_source_ids_are_transient_and_store_nothing(fake):  # TRN-07
    fx = eval_fixture()
    art, rev = seed(fx, rights="full", source_id="src-dup")
    duplicated = scripted_translation(fx)
    duplicated["segments"].append({"id": "tx", "source_segment_ids": ["s3"], "text": "EN: twice"})
    fake.script["TranslationOutput"] = [duplicated]
    with pytest.raises(TransientError):
        run_translate(art, rev)
    assert _rows("translation_versions", revision_id=rev) == []

    invented = scripted_translation(fx)
    invented["segments"][0]["source_segment_ids"] = ["s99"]
    fake.script["TranslationOutput"] = [invented]
    with pytest.raises(TransientError):
        run_translate(art, rev)
    assert _rows("translation_versions", revision_id=rev) == []

    # Claiming the code segment it was never given is just as unusable (TRN-03/07).
    code_id = f"s{next(i for i, s in enumerate(fx['segments'], start=1) if s.get('kind') == 'code')}"
    overreaching = scripted_translation(fx)
    overreaching["segments"][0]["source_segment_ids"] = [code_id]
    fake.script["TranslationOutput"] = [overreaching]
    with pytest.raises(TransientError):
        run_translate(art, rev)
    assert _rows("translation_versions", revision_id=rev) == []


def test_a_lost_number_is_a_warning_and_not_a_failure(fake, calls):  # TRN-02, VER-01
    fx = eval_fixture()
    art, rev = seed(fx, rights="full", source_id="src-numbers")
    out = run_translate(art, rev)  # the fake keeps source text, so numbers survive
    assert out["warnings"] == [] and latest_translation(rev)["complete"] is True
    assert "4.5" in calls[0]["user"]  # the number really was in the prompt

    fake.script["TranslationOutput"] = [scripted_translation(
        fx, overrides={"s5": "EN: Throughput improved several times over."})]
    run_translate(art, rev)
    trn2 = latest_translation(rev)
    assert trn2["version"] == 2 and trn2["complete"] is True  # not fatal...
    assert any("4.5" in w for w in trn2["warnings"])  # ...but it is recorded


def test_unknown_article_language_is_recorded_as_an_assumption(fake):  # PROV-01 honesty
    art, rev = seed(eval_fixture(), rights="full", source_id="src-nolang")
    with db.conn() as c:
        c.execute("UPDATE articles SET language = NULL WHERE id = %s", (art,))
    run_translate(art, rev)
    trn = latest_translation(rev)
    assert trn["source_lang"] == "zh"  # the column cannot be NULL: a visible default, not a silent one
    assert any("language unknown" in w for w in trn["warnings"])


def test_retry_feedback_is_appended_for_the_translator(calls):
    art, rev = seed(eval_fixture(), rights="full", source_id="src-feedback")
    run_translate(art, rev, feedback=["major/negation: s3 dropped the negation"])
    assert "Reviewer feedback to address:" in calls[0]["user"]
    assert "s3 dropped the negation" in calls[0]["user"]


# --------------------------------------------------------------------------- chunking (TRN-07)


def test_long_article_is_translated_in_bounded_chunks_with_shared_context(calls):  # TRN-07
    art, rev = seed(eval_fixture(), rights="full", source_id="src-chunks",
                    segments=long_segments(12, 600))
    out = run_translate(art, rev)
    trn = latest_translation(rev)
    assert out["chunks"] >= 2 and len(calls) >= 2
    assert trn["complete"] is True and len(trn["segments"]) == 12
    assert sorted(covered_ids(trn)) == sorted(source_ids(rev))

    first, second = calls[0]["user"], calls[1]["user"]
    marker = "Context (already translated, do not repeat):"
    assert marker not in first and "EN: " not in first  # chunk 1 had nothing translated yet
    assert marker in second
    context = second.split(marker, 1)[1]
    assert "[s4]" in context and "[s5]" in context and "[s1]" not in context
    assert "EN: " in context  # the previous chunk's translation, and only that
    assert "第11段" in calls[-1]["user"]  # nothing dropped at the end


def test_chunk_runs_link_to_the_first_run():  # PROV-01: one artifact, every run traceable
    art, rev = seed(eval_fixture(), rights="full", source_id="src-runs",
                    segments=long_segments(12, 600))
    out = run_translate(art, rev)
    trn = latest_translation(rev)
    assert trn["run_id"] == out["run_ids"][0]
    runs = _rows("processing_runs", stage="translate")
    assert len(runs) == out["chunks"] == len(out["run_ids"])
    for run in runs:
        linked = trn["run_id"] in run["input_artifact_ids"]
        assert linked != (run["id"] == trn["run_id"])  # later runs point back at the first
        assert run["prompt_id"] == "translate@1" and run["outcome"] == "ok"


def test_plan_chunks_keeps_order_and_never_drops():
    segs = long_segments(7, 1000)
    chunks = translate.plan_chunks(segs, chunk_chars=2200)
    assert [s for c in chunks for s in c] == segs
    assert len(chunks) == 4
    assert all(sum(len(translate.seg_line(s)) + 1 for s in c) <= 2200 for c in chunks)


# --------------------------------------------------------------------------- review (VER-01..06)


def test_clean_review_passes_and_enqueues_annotate():  # VER-03/04
    art, rev = seed(eval_fixture(), rights="full", source_id="src-pass")
    add_summary(rev)
    out = run_translate(art, rev)
    result = run_review(out["translation_id"])
    trn = latest_translation(rev)
    review = _row("review_versions", target_id=trn["id"])
    assert review["target_type"] == "translation" and review["reviewer_kind"] == "model"
    assert review["result"] == "passed" and review["scope"] == "full"
    assert review["independent"] is True and review["reviewer"].startswith("fake/")
    assert sorted(review["covered_segment_ids"]) == sorted(source_ids(rev))
    assert trn["status"] == "passed" and result["status"] == "passed"
    assert result["next_stage"] == "annotate"
    jobs = _jobs("annotate")
    assert len(jobs) == 1 and jobs[0]["idempotency_key"].startswith(f"annotate:{art}:{rev}:")
    assert _row("articles", id=art)["status"] == "enriching"  # VER-05: no gratuitous escalation


def test_review_targets_the_exact_version_and_a_new_version_starts_pending():  # AC-07, VER-06
    art, rev = seed(eval_fixture(), rights="full", source_id="src-ac07")
    add_summary(rev)
    v1 = run_translate(art, rev)["translation_id"]
    r1 = run_review(v1)["review_id"]
    assert _row("review_versions", id=r1)["target_id"] == v1

    v2 = run_translate(art, rev)["translation_id"]
    assert v2 != v1
    assert _row("translation_versions", id=v1)["status"] == "passed"  # v1 keeps its own approval
    assert _row("translation_versions", id=v2)["status"] == "pending_review"
    assert _rows("review_versions", target_id=v2) == []  # the old review does not approve C
    assert len(_rows("review_versions", target_id=v1)) == 1
    assert run_review(v1)["already_reviewed"] == r1  # re-reviewing the same version is a no-op


def test_scripted_major_finding_gates_the_translation_and_retries_until_the_cap(fake):  # VER-04
    art, rev = seed(eval_fixture(), rights="full", source_id="src-major")
    add_summary(rev)
    out = run_translate(art, rev)
    fake.script["ReviewOutput"] = [scripted_review(cover=short_ids(rev), result="issues",
                                                  findings=[major_finding("s3")])]
    result = run_review(out["translation_id"])
    trn = latest_translation(rev)
    assert result["status"] == "issues" and trn["status"] == "issues"
    assert _row("review_versions", target_id=trn["id"])["result"] == "issues"
    assert _jobs("annotate") == []
    retries = [j for j in _jobs("translate") if j["idempotency_key"].endswith(":retry1")]
    assert len(retries) == 1 and retries[0]["payload"]["revision_id"] == rev
    feedback = retries[0]["payload"]["feedback"][0]
    assert "major/negation" in feedback and "does not mean" in feedback  # suggestion carried over
    assert "s3" in feedback

    translate.handle(_job("translate", retries[0]["payload"]))
    v2 = latest_translation(rev)
    assert v2["version"] == 2
    fake.script["ReviewOutput"] = [scripted_review(cover=short_ids(rev), result="issues",
                                                  findings=[major_finding("s3")])]
    result2 = run_review(v2["id"])
    assert result2["status"] == "issues" and "retry_enqueued" not in result2
    assert [j for j in _jobs("translate") if "retry" in j["idempotency_key"]] == retries  # capped
    assert len(_jobs("annotate")) == 1  # continues with the failing status visible to the gate


def test_dropped_negation_is_caught_by_the_reviewer(fake):  # AC-06
    fx = eval_fixture()
    art, rev = seed(fx, rights="full", source_id="src-negation")
    add_summary(rev)
    flipped = scripted_translation(fx, overrides={
        "s3": "EN: This means the model has already surpassed all competitors."})
    fake.script["TranslationOutput"] = [flipped]
    out = run_translate(art, rev)
    trn = latest_translation(rev)
    piece = next(s for s in trn["segments"] if s["source_segment_ids"] == [f"{rev}:s3"])
    assert NEGATION not in piece["text"] and "does not" not in piece["text"].lower()
    fake.script["ReviewOutput"] = [scripted_review(
        cover=short_ids(rev), result="issues", findings=[major_finding("s3", tid=piece["id"])])]
    result = run_review(out["translation_id"])
    assert result["status"] == "issues" and latest_translation(rev)["status"] == "issues"
    finding = _row("review_versions", target_id=trn["id"])["findings"][0]
    assert finding["severity"] == "major" and finding["segment_ids"] == [f"{rev}:s3"]
    assert finding["translation_segment_ids"] == [piece["id"]]


def test_partial_coverage_is_never_a_full_pass(fake):  # AC-08, VER-01
    art, rev = seed(eval_fixture(), rights="full", source_id="src-partial")
    add_summary(rev)
    out = run_translate(art, rev)
    fake.script["ReviewOutput"] = [scripted_review(cover=["s1", "s2"])]
    result = run_review(out["translation_id"])
    trn = latest_translation(rev)
    assert _row("review_versions", target_id=trn["id"])["scope"] == "partial"
    assert result["status"] == "issues" and result["scope"] == "partial"
    assert result["retry_enqueued"] is True


def test_coverage_is_only_credited_for_segments_the_chunk_was_shown(fake):  # VER-01
    art, rev = seed(eval_fixture(), rights="full", source_id="src-srcov",
                    segments=long_segments(12, 600))
    add_summary(rev)
    out = run_translate(art, rev)
    chunks = out["chunks"]
    assert chunks >= 2
    # Every chunk's reviewer claims only s12 — a segment just two chunks further on.
    fake.script["ReviewOutput"] = [scripted_review(cover=["s12"]) for _ in range(chunks)]
    result = run_review(out["translation_id"])
    trn = latest_translation(rev)
    review = _row("review_versions", target_id=trn["id"])
    assert result["scope"] == "partial" and result["status"] == "issues"
    assert review["covered_segment_ids"] == [f"{rev}:s12"]  # credited once, where it was shown


def test_invalid_review_is_transient_and_stores_no_review(fake):  # AC-08
    art, rev = seed(eval_fixture(), rights="full", source_id="src-invalid")
    run_translate(art, rev)
    trn = latest_translation(rev)
    fake.script["ReviewOutput"] = ["invalid", "invalid"]
    with pytest.raises(TransientError):
        run_review(trn["id"])
    assert _rows("review_versions", target_id=trn["id"]) == []
    assert _row("translation_versions", id=trn["id"])["status"] == "pending_review"
    with pytest.raises(TransientError):  # the retried attempt: still no partial pass
        run_review(trn["id"])
    assert _rows("review_versions", target_id=trn["id"]) == []
    assert len(_rows("processing_runs", stage="review_translation", outcome="invalid_output")) == 2


def test_a_superseded_translation_is_not_reviewed(fake):  # VER-06
    art, rev = seed(eval_fixture(), rights="full", source_id="src-superseded")
    add_summary(rev)
    out = run_translate(art, rev)
    with db.conn() as c:
        c.execute("UPDATE translation_versions SET status = 'superseded' WHERE id = %s",
                  (out["translation_id"],))
    assert run_review(out["translation_id"]) == {"skipped": "superseded"}
    assert _rows("review_versions", target_id=out["translation_id"]) == []


def test_unknown_or_missing_translation_id_is_permanent():
    with pytest.raises(runner.PermanentError):
        review_translation.handle(_job("review_translation", {}))
    with pytest.raises(runner.PermanentError):
        review_translation.handle(_job("review_translation", {"translation_id": "trn_nope"}))


def test_same_model_for_both_roles_is_recorded_as_not_independent(monkeypatch):  # VER-03, AC-07
    from cain.providers import router as router_module

    cfg = copy.deepcopy(pipeline_config())
    cfg["roles"]["review_translation"] = cfg["roles"]["translate"]  # both aliases point at flash
    monkeypatch.setattr(router_module, "pipeline_config", lambda: cfg)
    art, rev = seed(eval_fixture(), rights="full", source_id="src-samemodel")
    out = run_translate(art, rev)
    result = run_review(out["translation_id"])
    review = _row("review_versions", target_id=out["translation_id"])
    assert review["independent"] is False and result["independent"] is False
    assert review["reviewer"] == f"fake/{cfg['models'][cfg['roles']['translate']]}"


def test_minor_and_note_findings_follow_the_allow_minor_policy(fake, monkeypatch):  # VER-04
    art, rev = seed(eval_fixture(), rights="full", source_id="src-minor")
    add_summary(rev)
    out = run_translate(art, rev)
    fake.script["ReviewOutput"] = [scripted_review(
        cover=short_ids(rev), result="passed_minor",
        findings=[{"severity": "minor", "category": "tone", "segment_ids": ["s7"],
                   "translation_segment_ids": ["t7"],
                   "explanation": "Softened the 996 criticism."}])]
    assert run_review(out["translation_id"])["status"] == "passed_minor"

    strict = copy.deepcopy(pipeline_config())
    strict.setdefault("review", {})["allow_minor"] = False
    monkeypatch.setattr(review_translation, "pipeline_config", lambda: strict)

    art2, rev2 = seed(eval_fixture(), rights="full", source_id="src-strict")
    add_summary(rev2)
    out2 = run_translate(art2, rev2)
    fake.script["ReviewOutput"] = [scripted_review(
        cover=short_ids(rev2),
        findings=[{"severity": "note", "category": "style", "segment_ids": ["s4"],
                   "explanation": "A note on register; nothing to fix."}])]
    assert run_review(out2["translation_id"])["status"] == "passed"  # a note alone does not gate

    out3 = run_translate(art2, rev2)
    fake.script["ReviewOutput"] = [scripted_review(
        cover=short_ids(rev2), result="passed_minor",
        findings=[{"severity": "minor", "category": "tone", "segment_ids": ["s7"],
                   "explanation": "Neutralised the author's criticism."}])]
    assert run_review(out3["translation_id"])["status"] == "issues"  # VER-04: minors need config


def test_long_translation_is_reviewed_in_chunks_and_aggregates_the_weakest(fake, calls):  # VER-02
    art, rev = seed(eval_fixture(), rights="full", source_id="src-revchunks",
                    segments=long_segments(12, 600))
    add_summary(rev)
    out = run_translate(art, rev)
    chunks = out["chunks"]
    n_before = len(calls)
    fake.script["ReviewOutput"] = [
        scripted_review(cover=[f"s{i}" for i in range(1, 6)]),
        scripted_review(cover=[f"s{i}" for i in range(6, 11)]),
        scripted_review(cover=["s11"], result="issues", findings=[major_finding("s11", tid="t11")]),
    ]
    result = run_review(out["translation_id"])
    assert len(calls) - n_before == chunks  # one review call per chunk
    assert result["scope"] == "partial"  # s12 was never compared
    assert result["status"] == "issues"
    trn = latest_translation(rev)
    findings = _row("review_versions", target_id=trn["id"])["findings"]
    assert len(findings) == 1 and findings[0]["segment_ids"] == [f"{rev}:s11"]


def test_escalates_to_the_editorial_queue_only_when_the_summary_also_failed(fake):  # VER-04/05
    art_ok, rev_ok = seed(eval_fixture(), rights="full", source_id="src-esc-ok")
    add_summary(rev_ok, status="passed")
    result_ok = exhaust_translation_loop(fake, art_ok, rev_ok)
    assert result_ok["escalated"] is False and "retry_enqueued" not in result_ok
    assert _row("articles", id=art_ok)["status"] == "enriching"  # the summary can carry the item

    art_bad, rev_bad = seed(eval_fixture(), rights="full", source_id="src-esc-bad")
    add_summary(rev_bad, status="issues")
    result_bad = exhaust_translation_loop(fake, art_bad, rev_bad)
    assert result_bad["escalated"] is True and result_bad["status"] == "issues"
    article = _row("articles", id=art_bad)
    assert article["status"] == "review_required"
    assert "translation review failed" in article["status_reason"]
    assert len(_jobs("annotate")) == 2  # pipeline still continues for both items


@pytest.fixture(autouse=True)
def _review_chunks_mirror_translation(monkeypatch, tmp_path):
    """Most tests here describe review chunks that mirror translation chunks; drop the production override.

    Done through the config file (CAIN_PIPELINE_CONFIG) because stage modules are reloaded between tests.
    """
    from cain.config import settings

    src = pathlib.Path(settings().pipeline_config).read_text()
    cfg_file = tmp_path / "pipeline.toml"
    cfg_file.write_text("\n".join(line for line in src.splitlines() if not line.startswith("review_chunk_chars")))
    monkeypatch.setenv("CAIN_PIPELINE_CONFIG", str(cfg_file))


def test_review_chunk_chars_makes_smaller_review_chunks(fake, calls, monkeypatch, tmp_path):
    """A smaller review_chunk_chars splits the review into more, shorter calls (long reviews ran out of output)."""
    import os

    art, rev = seed(eval_fixture(), rights="full", source_id="src-smallrev", segments=long_segments(12, 600))
    add_summary(rev)
    out = run_translate(art, rev)
    src = pathlib.Path(os.environ["CAIN_PIPELINE_CONFIG"]).read_text()
    small = tmp_path / "small.toml"
    small.write_text(src.replace("[translate]", "[translate]\nreview_chunk_chars = 700", 1))
    monkeypatch.setenv("CAIN_PIPELINE_CONFIG", str(small))
    n_before = len(calls)
    run_review(out["translation_id"])
    review_calls = [c for c in calls[n_before:] if c["schema"].__name__ == "ReviewOutput"]
    assert len(review_calls) > out["chunks"]


def test_empty_reviewer_chunk_falls_back_on_retry_and_is_disclosed_as_not_independent(fake):
    """A chunk the primary reviewer can't answer is reviewed by the fallback role on a retried job (attempts ≥ 2),
    and the stored review is then NOT independent (fallback = translator's model) — VER-03 disclosure."""
    from cain.providers.base import InvalidOutput

    art, rev = seed(eval_fixture(), rights="full", source_id="src-fallback")
    add_summary(rev)
    out = run_translate(art, rev)
    # First job attempt: the primary reviewer returns nothing → transient failure, no review row.
    fake.script["ReviewOutput"] = [InvalidOutput("collective returned empty content", raw="")]
    with pytest.raises(TransientError):
        run_review(out["translation_id"])
    assert not _rows("review_versions", target_id=out["translation_id"])
    # Retried job (attempts=2): primary fails again, fallback answers.
    fake.script["ReviewOutput"] = [InvalidOutput("collective returned empty content", raw="")]
    job = _job("review_translation", {"translation_id": out["translation_id"]})
    job.attempts = 2
    review_translation.handle(job)
    row = _rows("review_versions", target_id=out["translation_id"])[-1]
    assert row["independent"] is False
