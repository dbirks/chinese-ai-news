"""D-034 trend THEMES (docs/DECISIONS.md D-034): a model pass that finds themes across stories.

Clustering groups articles that share one event or entity, so a week of honest coverage produced
~190 single-article clusters and an empty rail. `cain/trends/themes.py` asks the model for themes
developing across *different* stories instead. Checked here:

* the input (newest first, our own English, one line per article, oldest dropped over budget);
* validation (unknown refs, one-source themes, two-article themes, headline copies and themes that
  are just a shorter list of an earlier theme's articles are all dropped);
* the rail (themes first in model order, an event cluster already inside a theme is skipped, the cap
  counts both, and a model failure costs the rail its themes only — never a fake one);
* the API for items with `cluster_id` NULL (`/api/home`, `/api/trends`, `/api/trends/{id}`).

DB + fake provider only (no network). Every fixture story is obviously synthetic ("Example Lab",
"Sample …", dates relative to now()). Row builders are borrowed from the trend suite (precedent:
test_d034_home imports test_trends's).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_trends import add_source, publish_article, summary_data

from cain import db
from cain.api import feeds
from cain.pipeline.schemas import TrendThemesOutput
from cain.providers import fake_generators, router
from cain.providers.base import TransientProviderError
from cain.trends import score as scoring
from cain.trends import snapshot as snapshots
from cain.trends import themes

# ───────────────────────────── fixtures ─────────────────────────────


@pytest.fixture(autouse=True)
def _fake_with_generators():
    """Content-aware fake outputs (the theme generator included), like the offline demo."""
    provider = router.fake_provider()
    provider.reset()
    fake_generators.install()
    yield provider
    provider.reset()


def _ago(**kw: float) -> datetime:
    return datetime.now(UTC) - timedelta(**kw)


def _row(n: int, *, article_id: str | None = None, group: str | None = None,
         title: str = "", when: datetime | None = None) -> dict[str, Any]:
    """A theme-input row as `validate` sees it (see themes.input_text)."""
    return {
        "ref": f"a{n}",
        "article_id": article_id or f"art_{n}",
        "source_id": f"src-{n}",
        "source_name": f"Example Source {n}",
        "affiliation": None,
        "independent_group": group or f"source:src-{n}",
        "summary_id": f"sum_{n}",
        "title_en": title or f"Example article {n} (synthetic)",
        "effective_at": when or _ago(hours=n),
        "topics": ["inference"],
        "bullet": "Sample point.",
    }


def _rows(count: int, *, group_every: int | None = None, **kw: Any) -> list[dict[str, Any]]:
    return [
        _row(n, group=(f"group-{n % group_every}" if group_every else None), **kw)
        for n in range(1, count + 1)
    ]


def _output(refs: list[str], title: str = "Labs keep cutting inference costs",
            extra: dict[str, Any] | None = None) -> TrendThemesOutput:
    themes_list = [{
        "title_en": title,
        "synthesis": "Sample synthesis naming the theme across these articles.",
        "article_refs": refs,
    }]
    if extra:
        themes_list.append(extra)
    return TrendThemesOutput.model_validate({"themes": themes_list})

def _items(snapshot_id: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        return c.execute(
            "SELECT * FROM trend_items WHERE snapshot_id = %s ORDER BY rank", (snapshot_id,)
        ).fetchall()


def _runs(stage: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        return c.execute("SELECT * FROM processing_runs WHERE stage = %s ORDER BY started_at",
                         (stage,)).fetchall()


# ───────────────────────────── the input ─────────────────────────────


def test_theme_input_lines_are_our_english_newest_first(clean_db):
    add_source("src-a", name="Example Analyst A")
    add_source("src-b", name="Example Analyst B")
    data = summary_data(title="Example model gets cheaper (synthetic)",
                        subjects=(("Example model cheaper", "model_release"),),
                        models=("Example Model",), topics=("inference", "benchmarks"))
    old = publish_article("src-a", data=data, published=_ago(days=2))
    new = publish_article("src-b", data=data, published=_ago(hours=2))

    with db.conn() as c:
        text, rows = themes.theme_input(c, 168, datetime.now(UTC))

    assert [row["article_id"] for row in rows] == [new, old]  # newest first
    assert [row["ref"] for row in rows] == ["a1", "a2"]
    lines = text.splitlines()
    assert lines[0].startswith("[a1] source: Example Analyst B | topics: inference, benchmarks | ")
    assert "Example model gets cheaper" in lines[0]
    assert "Sample claim" in lines[0], "the first TL;DR bullet rides along on the line"
    assert rows[0]["independent_group"] == "source:src-b"


def test_theme_input_drops_the_oldest_lines_over_budget(clean_db, monkeypatch):
    add_source("src-a", name="Example Analyst A")
    data = summary_data(topics=("inference",))
    for i in range(6):
        publish_article("src-a", data=data, published=_ago(hours=i + 1),
                        title=f"示例文章 {i} (synthetic)")
    monkeypatch.setattr(themes, "_max_input_chars", lambda: 700)

    with db.conn() as c:
        text, rows = themes.theme_input(c, 168, datetime.now(UTC))

    assert 1 < len(rows) < 6, "the list was trimmed to fit"
    assert len(text) <= 700
    # the freshest articles are the ones kept
    assert [row["ref"] for row in rows] == [f"a{n}" for n in range(1, len(rows) + 1)]


def test_theme_input_skips_unreviewed_and_withdrawn(clean_db):
    add_source("src-a", name="Example Analyst A")
    good = publish_article("src-a", data=summary_data(topics=("inference",)),
                           published=_ago(hours=1))
    publish_article("src-a", data=summary_data(title="Not reviewed (synthetic)", topics=("inference",)),
                    summary_status="pending_review", published=_ago(hours=1))
    hidden = publish_article("src-a", data=summary_data(title="Withdrawn (synthetic)",
                                                        topics=("inference",)),
                             published=_ago(hours=1))
    with db.conn() as c:
        c.execute("UPDATE articles SET status = 'withdrawn', current_snapshot_id = NULL WHERE id = %s",
                  (hidden,))
        text, rows = themes.theme_input(c, 168, datetime.now(UTC))
    assert [row["article_id"] for row in rows] == [good]
    assert len(text.splitlines()) == 1


def test_theme_window_and_article_cap_are_config_knobs(monkeypatch):
    assert themes.window_hours() == 168      # a week of stories, not the 72 h cluster window
    assert themes.max_articles() == 120
    monkeypatch.setattr(themes, "_cfg", lambda: {"theme_window_hours": "24", "theme_max_articles": 5})
    assert themes.window_hours() == 24 and themes.max_articles() == 5
    monkeypatch.setattr(themes, "_cfg", lambda: {"theme_window_hours": "nonsense"})
    assert themes.window_hours() == 168, "a broken knob falls back, it does not crash the hour"


def test_articles_outside_the_theme_window_are_not_read(clean_db, monkeypatch):
    add_source("src-a", name="Example Analyst A")
    data = summary_data(topics=("inference",))
    recent = publish_article("src-a", data=data, published=_ago(hours=2))
    publish_article("src-a", data=data, published=_ago(days=9))

    with db.conn() as c:
        _text, rows = themes.theme_input(c, 24, datetime.now(UTC))
    assert [row["article_id"] for row in rows] == [recent]

    with db.conn() as c:
        _text, rows = themes.theme_input(c, 24 * 14, datetime.now(UTC))
    assert len(rows) == 2, "the window is a knob, not a constant"

    monkeypatch.setattr(themes, "max_articles", lambda: 1)
    with db.conn() as c:
        _text, rows = themes.theme_input(c, 24 * 14, datetime.now(UTC))
    assert [row["article_id"] for row in rows] == [recent], "and so is the number of articles sent"


def test_rumour_only_coverage_is_not_theme_evidence(clean_db):
    """TREND-05: a theme has no cluster to carry `confirmation: rumor`, so rumours stay out of it."""
    for sid in ("src-r1", "src-r2", "src-r3"):
        add_source(sid, name=f"Example Rumour Mill {sid}", source_type="aggregator")
    rumor = summary_data(title="Example Model 9 rumour (synthetic)",
                         subjects=(("Example Model 9 release", "model_release"),),
                         modalities=("rumored",), models=("Example Model 9",), topics=("inference",))
    for sid in ("src-r1", "src-r2", "src-r3"):
        publish_article(sid, data=rumor)

    with db.conn() as c:
        text, rows = themes.theme_input(c, 168, datetime.now(UTC))
    assert rows == [] and text == "", "the rumour lines never reach the model"

    result = snapshots.compute(72)
    assert result["themes"] == 0
    kinds = [item["kind"] for item in result["items"]]
    assert "topic" not in kinds
    assert any(item["confirmation"] == "rumor" for item in result["items"]), "still marked rumour"


# ───────────────────────────── validation ─────────────────────────────


def test_validation_keeps_a_supported_theme_and_normalises_refs():
    rows = _rows(4)
    data = _output(["[a1]", "a2", "3", " the fourth "])  # last one is not a ref at all
    kept = themes.validate(data, rows)
    assert len(kept) == 1
    theme = kept[0]
    assert theme.title_en == "Labs keep cutting inference costs"
    assert theme.article_ids == ["art_1", "art_2", "art_3"], "the junk ref was dropped"
    assert theme.label(datetime.now(UTC)) == "emerging", "the newest fixture rows are hours old"
    old_rows = _rows(4, when=_ago(days=3))
    older = themes.validate(data, old_rows)[0]
    assert older.label(datetime.now(UTC)) == "established"
    assert theme.score() == round(3 * 3 / themes.SCORE_CEILING, 4)
    row = themes.item_rows(kept, None, datetime.now(UTC))[0]
    assert row["components"] == {}, "a theme claims no I/B/M/F/E it did not compute"
    assert row["cluster_id"] is None and row["kind"] == "topic"
    assert row["independent_sources"] == 3 and row["total_mentions"] == 3


def test_validation_drops_unknown_refs_that_break_the_floor():
    rows = _rows(4)
    kept = themes.validate(_output(["a7", "a8", "a9"]), rows)
    assert kept == [], "no ref resolved, so the theme has no evidence"


def test_validation_drops_a_single_source_theme():
    rows = [_row(n, group="source:src-solo") for n in range(1, 5)]
    assert themes.validate(_output(["a1", "a2", "a3", "a4"]), rows) == []


def test_validation_drops_a_two_article_theme():
    """The same `[trends]` floors as the cluster path: 2 sources **and** 3 articles (D-034)."""
    rows = _rows(2)
    assert themes.validate(_output(["a1", "a2"]), rows) == []
    assert scoring.min_articles() == 3 and scoring.min_independent_sources() == 2


def test_validation_drops_a_theme_that_copies_an_article_title():
    rows = _rows(3, title="Labs keep cutting inference costs")
    assert themes.validate(_output(["a1", "a2", "a3"]), rows) == []


def test_validation_drops_a_theme_that_is_a_subset_of_an_earlier_one():
    rows = _rows(5)
    data = TrendThemesOutput.model_validate({"themes": [
        {"title_en": "Labs keep cutting inference costs", "synthesis": "Sample first.",
         "article_refs": ["a1", "a2", "a3", "a4"]},
        {"title_en": "Cheaper tokens for everyone", "synthesis": "Sample subset.",
         "article_refs": ["a2", "a3"]},
        {"title_en": "Open weights spread to phones", "synthesis": "Sample overlap.",
         "article_refs": ["a1", "a2", "a3", "a5"]},
    ]})
    kept = themes.validate(data, rows)
    assert [t.title_en for t in kept] == ["Labs keep cutting inference costs",
                                          "Open weights spread to phones"], "one article is shared"
    assert set(kept[0].article_ids) & set(kept[1].article_ids), "an article may sit in two themes"


def test_the_schema_is_lenient_about_format_never_about_evidence():
    """A long field is clipped; more than six themes are cut; a titleless theme is dropped."""
    parsed = TrendThemesOutput.model_validate({"themes": [
        {"title_en": "Labs keep cutting inference costs", "title_zh": "示例话题" * 20,
         "synthesis": "Sample. " * 200, "article_refs": [f"a{n}" for n in range(1, 20)]},
        {"title_en": "  ", "synthesis": "Nothing named.", "article_refs": ["a1"]},
        *({"title_en": f"Theme number {n}", "synthesis": "Sample.", "article_refs": ["a1"]}
           for n in range(9)),
    ]})
    assert 0 < len(parsed.themes) <= 6
    assert all(t.title_en.strip() for t in parsed.themes)
    first = parsed.themes[0]
    assert len(first.synthesis) <= 900 and len(first.title_zh or "") <= 40
    assert len(first.article_refs) <= 12


def test_validation_keeps_at_most_six_themes():
    """Six is the contract (schema *and* code), so the rail can never be padded with themes."""
    rows = _rows(18, group_every=3)
    payload = {"themes": [
        {"title_en": f"Theme number {n}", "synthesis": "Sample.",
         "article_refs": [f"a{3 * n + i}" for i in (1, 2, 3)]}
        for n in range(6)
    ]}
    kept = themes.validate(TrendThemesOutput.model_validate(payload), rows)
    assert len(kept) == 6 == themes.MAX_ITEMS
    assert len(TrendThemesOutput.model_validate({"themes": [
        {"title_en": f"Theme number {n}", "synthesis": "Sample.", "article_refs": ["a1", "a2", "a3"]}
        for n in range(9)
    ]}).themes) == themes.MAX_ITEMS


# ───────────────────────────── the rail ─────────────────────────────


def _two_source_coverage(*, topic: str = "inference", count: int = 3) -> list[str]:
    """3 published articles, 2 sources, one shared topic: the minimum a theme needs."""
    add_source("src-ta", name="Example Analyst A")
    add_source("src-tb", name="Example Analyst B")
    data = summary_data(title="Example model gets cheaper (synthetic)",
                        subjects=(("Example model cheaper", "model_release"),),
                        models=("Example Model",), topics=(topic,))
    return [
        publish_article("src-ta" if i % 2 == 0 else "src-tb", data=data,
                        published=_ago(hours=i + 1))
        for i in range(count)
    ]


def test_compute_with_the_fake_finds_a_theme_item_with_no_cluster(clean_db):
    articles = _two_source_coverage()
    result = snapshots.compute(72)

    assert result["status"] == "published" and result["themes"] == 1
    item = result["items"][0]
    assert item["rank"] == 1 and item["kind"] == "topic" and item["cluster_id"] is None
    assert item["label"] in ("emerging", "established")
    assert item["title_en"] == "Sample theme: inference"
    assert item["independent_sources"] == 2 and item["total_mentions"] == 3
    assert set(item["article_ids"]) == set(articles)
    assert item["components"] == {}, "a theme has no I/B/M/F/E to show"

    row = _items(result["snapshot_id"])[0]
    assert row["cluster_id"] is None and row["kind"] == "topic" and row["rank"] == 1
    assert row["synthesis"] and row["synthesis_run_id"]
    assert _runs("trend_themes") and _runs("trend_themes")[0]["outcome"] == "ok"
    assert row["first_seen_at"] <= row["last_seen_at"]


def test_themes_come_first_and_a_cluster_inside_a_theme_is_skipped(clean_db, monkeypatch):
    """One theme over the same articles as the release cluster → the cluster tells it twice."""
    _two_source_coverage()  # one event cluster AND one theme over the very same three articles
    with_clusters = snapshots.compute(72)
    assert [i["kind"] for i in with_clusters["items"]] == ["topic"]
    assert with_clusters["inside_theme"] == 1, "the release cluster is inside the theme"

    # with the theme pass dead the cluster path still runs on its own (below); here: another theme
    monkeypatch.setattr(themes, "compute", lambda *a, **k: {"themes": [], "run_id": None,
                                                           "articles": 0, "note": "off"})
    alone = snapshots.compute(72)
    assert [i["kind"] for i in alone["items"]] == ["event"], "the cluster is a real trend too"


def test_the_theme_and_cluster_caps_share_max_items(clean_db, monkeypatch):
    _two_source_coverage()
    monkeypatch.setattr(snapshots, "max_items", lambda: 1)
    result = snapshots.compute(72)
    assert len(result["items"]) == 1 and result["items"][0]["kind"] == "topic", "themes lead"

    monkeypatch.setattr(themes, "compute", lambda *a, **k: {"themes": [], "run_id": None,
                                                           "articles": 0, "note": "off"})
    assert snapshots.compute(72)["items"][0]["kind"] == "event"


def test_a_model_failure_costs_the_themes_only(clean_db, _fake_with_generators):
    _two_source_coverage()
    _fake_with_generators.script["TrendThemesOutput"] = [
        TransientProviderError("collective exploded (test script)")
    ]
    result = snapshots.compute(72)

    assert result["themes"] == 0 and "collective exploded" in result.get("theme_note", "")
    kinds = [item["kind"] for item in result["items"]]
    assert "topic" not in kinds, "no theme was invented"
    assert "event" in kinds, "the cluster path still works"
    assert _runs("trend_themes")[-1]["outcome"] == "provider_error"


def test_a_budget_pause_in_the_theme_pass_parks_the_whole_run(clean_db, _fake_with_generators):
    from cain.jobs.runner import BudgetPaused

    _two_source_coverage()
    _fake_with_generators.script["TrendThemesOutput"] = [BudgetPaused("daily budget (test)")]
    with pytest.raises(BudgetPaused):
        snapshots.compute(72)
    assert _state("last_trend_run")["status"] == "failed"


def test_a_thin_window_means_no_model_call(clean_db, _fake_with_generators):
    _fake_with_generators.script["TrendThemesOutput"] = ["invalid"]  # would fail loudly if called
    add_source("src-a", name="Example Analyst A")
    publish_article("src-a", data=summary_data(topics=("inference",)))
    result = snapshots.compute(72)

    assert result["themes"] == 0 and _runs("trend_themes") == []
    assert "not enough published coverage" in result.get("theme_note", "")


def test_one_source_many_articles_still_needs_no_call(clean_db, _fake_with_generators):
    """The floors are known before the model speaks: one source can never carry a theme."""
    _fake_with_generators.script["TrendThemesOutput"] = ["invalid"]
    add_source("src-solo", name="Example Solo Lab", source_type="lab")
    data = summary_data(topics=("inference",))
    for i in range(5):
        publish_article("src-solo", data=data, published=_ago(hours=i + 1))

    result = snapshots.compute(72)
    assert result["themes"] == 0 and _runs("trend_themes") == []
    assert "1 source" in result.get("theme_note", "")


def test_status_is_empty_only_when_both_paths_are_empty(clean_db, monkeypatch):
    add_source("src-a", name="Example Analyst A")
    publish_article("src-a", data=summary_data(topics=("inference",)))  # one article: not a trend
    monkeypatch.setattr(themes, "compute", lambda *a, **k: {"themes": [], "run_id": None,
                                                           "articles": 1, "note": "no theme"})
    result = snapshots.compute(72)
    assert result["status"] == "empty" and result["items"] == []


def test_theme_score_grows_with_the_evidence():
    small = themes.Theme(title_en="Sample theme", title_zh=None, synthesis="Sample.",
                         articles=_rows(3))
    big = themes.Theme(title_en="Sample theme", title_zh=None, synthesis="Sample.",
                       articles=_rows(10))
    assert small.score() < big.score()
    assert big.score() <= 1.0


# ───────────────────────────── the public API ─────────────────────────────


@pytest.fixture
def client(clean_db) -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app())


def test_the_api_serves_a_theme_without_a_cluster(clean_db, client):
    articles = _two_source_coverage()
    snapshot_id = snapshots.compute(72)["snapshot_id"]

    block = feeds.trending_block(window_hours=72)
    assert block.status == "ok" and len(block.items) == 1
    item = block.items[0]
    assert item.cluster_id is None and item.kind == "topic"
    assert item.confirmation == "unknown", "there is no cluster to read a confirmation from"
    assert {a.id for a in item.articles} == set(articles)

    home = client.get("/api/home").json()
    assert home["trending"]["items"][0]["id"] == item.id
    assert home["trending"]["items"][0]["cluster_id"] is None
    assert home["trending"]["items"][0]["articles"]

    listed = client.get("/api/trends").json()
    assert listed["items"][0]["title_en"] == "Sample theme: inference"
    detail = client.get(f"/api/trends/{snapshot_id}").json()
    assert detail["items"][0]["id"] == item.id and detail["items"][0]["synthesis"]


def _state(key: str) -> dict[str, Any] | None:
    with db.conn() as c:
        row = c.execute("SELECT value FROM kv_state WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else None


def test_admin_recompute_still_answers_through_the_service(clean_db, monkeypatch):
    """`cain trends recompute` goes through the same compute and reports the theme count."""
    _two_source_coverage()
    from cain.admin import service

    data = service.recompute_trends()
    assert data["status"] == "published" and data["items"] >= 1


def test_a_long_overview_is_cut_at_a_sentence_end_not_mid_word():
    """D-035: live overviews ended "…toward self-im"; the repair now keeps whole sentences."""
    from cain.pipeline.schemas import TrendThemesOutput, _clip_sentences

    first = "Sample Lab and Example Lab both cut inference prices this week. " * 8  # ~520 chars of sentences
    long = first + "A final sentence that runs well past the limit " + "word " * 120
    out = TrendThemesOutput.model_validate({"themes": [{"title_en": "Sample theme", "synthesis": long,
                                                         "article_refs": ["a1"]}]})
    text = out.themes[0].synthesis
    assert len(text) <= 900 and text.endswith(".") and not text.endswith("word")
    assert _clip_sentences("short.", 900) == "short."
    assert _clip_sentences("no sentence end here " * 10, 50).endswith("…")
