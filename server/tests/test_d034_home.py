"""D-034 front-page and rail rules (docs/DECISIONS.md D-034).

Three behaviours are checked here:
* the home top pick is an AI-*development* story when one exists (``[ranking].top_pick_sections`` /
  ``top_pick_topics``), with an honest fallback ladder;
* Voices is personal writing from personal blogs (``sources.source_type = 'independent_blog'`` plus
  the opinion/interview form or the voices section), so an outlet's opinion column stays in its own
  section;
* a trend is a theme with enough independent articles behind it — two sources **and** ≥3 articles,
  never one product launch repeated, and an empty rail (never a padded one) when nothing qualifies.

DB + fake provider only (no network). Every fixture story is obviously synthetic ("Example Lab",
"Example Wire", "Sample …") and dated relative to now(). Row builders are borrowed from the trend
suite (precedent: test_final_gaps imports test_publish's).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_trends import add_source as add_snapshot_source
from test_trends import publish_article, summary_data

from cain import db
from cain.api import feeds
from cain.db import Jsonb
from cain.ids import new_id
from cain.trends import cluster as clustering
from cain.trends import snapshot as snapshots


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _ago(**kw: float) -> datetime:
    return datetime.now(UTC) - timedelta(**kw)


def add_source(sid: str, *, name: str = "Example Source", source_type: str = "independent_blog",
               affiliation: str | None = None) -> str:
    return add_snapshot_source(sid, name=name, source_type=source_type, affiliation=affiliation)


def add_doc(source: str, *, doc_id: str, section: str | None = "models_research",
            topics: tuple[str, ...] = (), forms: tuple[str, ...] = ("news",), score: float = 0.5,
            published: datetime | None = None, mode: str = "summary_only",
            title_en: str = "A synthetic story", lead_appeal: float | None = 0.8,
            body_chars: int | None = 3000) -> str:
    """A current publication snapshot holding just the public_doc fields the feeds read."""
    published = published or _ago(hours=2)
    doc = {
        "id": doc_id,
        "title_en": title_en,
        "title_zh": None,
        "source": {"id": source, "name": source.title(), "name_zh": None,
                   "source_type": "independent_blog", "homepage": "https://example.test"},
        "author": None,
        "forms": list(forms),
        "section": section,
        "topics": list(topics),
        "published_at": _iso(published),
        "discovered_at": _iso(published),
        "is_archival": False,
        "teaser": ["Sample bullet."],
        "mode": mode,
        "original_url": f"https://example.test/{doc_id}",
        "why_selected": None,
        "score": score,
        "lead_appeal": lead_appeal,
        "body_chars": body_chars,
        "dither_seed": 1,
        "tldr": None,
        "reading": {"mode": mode, "reason": "fixture", "segments": []},
        "annotations": [],
        "entities": [],
        "provenance": {},
        "corrections": [],
        "related": [],
    }
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                  published_at, discovered_at, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'published')
            """,
            (doc_id, source, f"https://example.test/{doc_id}", new_id("fp"), title_en,
             published, published),
        )
        rev_id = new_id("rev")
        c.execute(
            """
            INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title,
                                           extraction_scope, parser_version, rights_mode)
            VALUES (%s, %s, 1, %s, %s, 'full_text', 'fixture', 'summary_only')
            """,
            (rev_id, doc_id, new_id("h"), title_en),
        )
        snap_id = new_id("pub")
        c.execute(
            """
            INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason,
                                               public_doc, search_text)
            VALUES (%s, %s, %s, %s, 'fixture', %s, %s)
            """,
            (snap_id, doc_id, rev_id, mode, Jsonb(doc), title_en),
        )
        c.execute("UPDATE articles SET current_snapshot_id = %s WHERE id = %s", (snap_id, doc_id))
    return doc_id


@pytest.fixture
def client(clean_db) -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app())


def columns_of(body: dict[str, Any]) -> dict[str, list[str]]:
    return {block["key"]: [item["id"] for item in block["items"]] for block in body["sections"]}


def ids_of(client: TestClient, url: str) -> set[str]:
    return {item["id"] for item in client.get(url).json()["items"]}


# ───────────────────────────── 1. top pick = AI development ─────────────────────────────


def test_top_pick_config_names_the_development_vocabulary():
    """The knobs exist and name topics the screener (screen.v2) actually produces."""
    assert feeds._top_pick_sections() == ["models_research", "open_source"]
    assert {"policy", "labor", "censorship", "technology_culture"} <= set(feeds._top_pick_blocking_topics())
    topics = feeds._top_pick_topics()
    assert {"model_releases", "research", "training", "inference", "agents", "open_weights",
            "hardware_compute", "developer_tools", "benchmarks"} <= set(topics)
    for society in ("policy", "labor", "censorship", "technology_culture", "business", "safety"):
        assert society not in topics, f"{society} is not an AI-development topic"


def test_top_pick_prefers_a_weaker_development_story(client):
    add_source("src-wire", name="Example Wire", source_type="journalism")
    add_source("src-lab", name="Example Lab", source_type="lab")
    policy = add_doc("src-wire", doc_id="art_policy", section="industry_society",
                     topics=("policy", "censorship"), score=0.9,
                     title_en="Petition asks for harsher deepfake punishment (synthetic)")
    dev = add_doc("src-lab", doc_id="art_dev", section="models_research", topics=("model_releases",),
                  score=0.4, title_en="Example Lab ships a small open model (synthetic)")

    body = client.get("/api/home").json()
    assert body["top_pick"]["id"] == dev, "a policy/society story must not lead on score alone"
    columns = columns_of(body)
    assert policy in columns["industry_society"], "the policy story keeps its own column"
    # /api/ranked is untouched: only the front-page lead changed its mind
    assert next(item["id"] for item in client.get("/api/ranked").json()["items"]) == policy


def test_top_pick_never_leads_with_voices(client):
    add_source("src-blog", name="Example Blogger")
    add_source("src-news", name="Example News", source_type="journalism")
    add_doc("src-blog", doc_id="art_essay", section="voices", topics=("research",), score=0.95,
            forms=("opinion",), title_en="A synthetic essay about benchmarks")
    dev = add_doc("src-news", doc_id="art_news", section="models_research", topics=("training",),
                  score=0.5, title_en="Example Lab publishes training notes (synthetic)")

    body = client.get("/api/home").json()
    assert body["top_pick"]["id"] == dev
    assert "art_essay" in columns_of(body)["voices"]


def test_top_pick_accepts_a_development_topic_in_any_column(client):
    """With no development-column story, an industry story *about* inference may lead."""
    add_source("src-wire", name="Example Wire", source_type="journalism")
    add_doc("src-wire", doc_id="art_cost", section="industry_society",
            topics=("business", "inference"), score=0.9,
            title_en="Provinces race to subsidise inference clusters (synthetic)")
    add_doc("src-wire", doc_id="art_culture", section="industry_society", topics=("technology_culture",),
            score=0.95, title_en="A synthetic culture column")

    assert client.get("/api/home").json()["top_pick"]["id"] == "art_cost"


def test_top_pick_development_column_beats_an_industry_story(client):
    add_source("src-wire", name="Example Wire", source_type="journalism")
    add_doc("src-wire", doc_id="art_cost", section="industry_society", topics=("business", "inference"),
            score=0.9, title_en="Provinces race to subsidise inference clusters (synthetic)")
    add_doc("src-wire", doc_id="art_research", section="models_research", topics=("research",),
            score=0.6, title_en="A synthetic paper on attention")

    assert client.get("/api/home").json()["top_pick"]["id"] == "art_research"


def test_top_pick_society_story_tagged_agents_does_not_lead(client):
    """The live case: a labour story about AI customer service carried the `agents` tag."""
    add_source("src-wire", name="Example Wire", source_type="journalism")
    add_doc("src-wire", doc_id="art_labour", section="industry_society",
            topics=("labor", "agents", "business", "policy"), score=0.9,
            title_en="Customers struggle to reach human agents (synthetic)")
    dev = add_doc("src-wire", doc_id="art_dev", section="open_source", topics=("developer_tools",),
                  score=0.2, published=_ago(days=4), title_en="A synthetic tooling release")

    assert client.get("/api/home").json()["top_pick"]["id"] == dev


def test_top_pick_untagged_story_in_a_development_column_leads(client):
    add_source("src-wire", name="Example Wire", source_type="journalism")
    add_doc("src-wire", doc_id="art_untagged", section="models_research", topics=(), score=0.4,
            title_en="Example Lab release note without tags (synthetic)")
    add_doc("src-wire", doc_id="art_policy", section="industry_society", topics=("policy",),
            score=0.9, title_en="A synthetic regulation column")

    assert client.get("/api/home").json()["top_pick"]["id"] == "art_untagged"


def test_top_pick_widens_to_a_week_before_it_falls_back(client):
    add_source("src-wire", name="Example Wire", source_type="journalism")
    add_doc("src-wire", doc_id="art_policy_today", section="industry_society", topics=("policy",),
            score=0.9, published=_ago(hours=10), title_en="Today's synthetic policy story")
    dev = add_doc("src-wire", doc_id="art_dev_old", section="open_source", topics=("open_weights",),
                  score=0.1, published=_ago(days=5), title_en="Friday's synthetic open release")

    body = client.get("/api/home").json()
    assert body["top_pick"]["id"] == dev, "the widened eligible window comes before the old rule"


def test_top_pick_falls_back_to_the_old_rule_on_a_policy_only_day(client):
    """Nothing development-published: the lead is still the best story, not an empty masthead."""
    add_source("src-wire", name="Example Wire", source_type="journalism")
    policy = add_doc("src-wire", doc_id="art_policy", section="industry_society", topics=("policy",),
                     score=0.9, title_en="A synthetic regulation story and nothing else")

    assert client.get("/api/home").json()["top_pick"]["id"] == policy


def test_top_pick_link_only_stories_stay_uneligible(client):
    add_source("src-wire", name="Example Wire", source_type="journalism")
    add_doc("src-wire", doc_id="art_link", section="models_research", topics=("model_releases",),
            score=0.9, mode="link_only", title_en="A synthetic link-only card")
    assert client.get("/api/home").json()["top_pick"] is None


def test_top_pick_filter_off_restores_the_old_rule(client, monkeypatch):
    add_source("src-wire", name="Example Wire", source_type="journalism")
    policy = add_doc("src-wire", doc_id="art_policy", section="industry_society", topics=("policy",),
                     score=0.9, title_en="A synthetic policy story")
    add_doc("src-wire", doc_id="art_dev", section="models_research", topics=("model_releases",),
            score=0.2, title_en="A synthetic model note")
    monkeypatch.setattr(feeds, "_top_pick_sections", list)  # config off = the pre-D-034 rule
    monkeypatch.setattr(feeds, "_top_pick_topics", list)

    assert client.get("/api/home").json()["top_pick"]["id"] == policy


# ───────────────────────────── 2. Voices = personal blogs ─────────────────────────────


def test_voices_are_personal_blog_sources_only(client):
    add_source("src-blog", name="Example Blogger", source_type="independent_blog")
    add_source("src-news", name="Example News", source_type="journalism")
    add_source("src-comm", name="Example Community", source_type="community")
    lead = add_doc("src-news", doc_id="art_lead", section="models_research",
                   topics=("model_releases",), score=0.95,
                   title_en="Example Lab ships a synthetic model")  # takes the lead, not a Voice
    essay = add_doc("src-blog", doc_id="art_essay", section="voices", forms=("opinion",),
                    topics=("technology_culture",), score=0.3, title_en="A synthetic blog essay")
    note = add_doc("src-blog", doc_id="art_note", section="models_research", forms=("news",),
                   topics=("model_releases",), score=0.6,
                   title_en="A synthetic blog post reporting a release")
    column = add_doc("src-news", doc_id="art_column", section="industry_society",
                     forms=("opinion",), topics=("policy",), score=0.3,
                     title_en="A synthetic newspaper opinion column")
    interview = add_doc("src-comm", doc_id="art_interview", section="voices", forms=("interview",),
                        topics=("technology_culture",), score=0.3,
                        title_en="A synthetic community interview")

    body = client.get("/api/home").json()
    assert body["top_pick"]["id"] == lead
    # Voices needs both halves of the D-034 rule: a personal-blog source *and* personal writing
    assert ids_of(client, "/api/voices") == {essay}
    assert ids_of(client, "/api/latest?section=voices") == {essay}
    assert set(columns_of(body)["voices"]) == {essay}
    # what left Voices did not vanish: each keeps its own column
    assert column in columns_of(body)["industry_society"], "an outlet's opinion column stays put"
    assert interview not in columns_of(body)["voices"], "a community interview is no longer a Voice"
    assert note in columns_of(body)["models_research"], "a blog's news item stays with the news"


def test_voices_membership_comes_from_the_sources_table_not_the_snapshot(client):
    """public_doc.source is a copy written at publish time; the live source row decides."""
    add_source("src-mislabelled", name="Example Wire", source_type="journalism")
    story = add_doc("src-mislabelled", doc_id="art_mis", section="voices", forms=("opinion",),
                    topics=("policy",), score=0.2, title_en="A synthetic column filed as a voice")

    assert ids_of(client, "/api/voices") == set()
    assert ids_of(client, "/api/latest") == {story}, "the story is published, only not a Voice"


# ───────────────────────────── 3. trends are themes ─────────────────────────────


def _release_data(tag: str = "Solo", *, topics: tuple[str, ...] = (), **kw: Any) -> dict[str, Any]:
    """One named release with no topic tags: today's "rail item that is one product launch"."""
    return summary_data(
        title=kw.pop("title", f"Example Model {tag} release note (synthetic)"),
        subjects=kw.pop("subjects", ((f"Example Model {tag} release", "model_release"),)),
        modalities=kw.pop("modalities", ("announced",)),
        models=kw.pop("models", (f"Example Model {tag}",)),
        topics=topics,
        **kw,
    )


def test_single_release_only_rule():
    def row(entities: tuple[str, ...], topics: tuple[str, ...]) -> dict[str, Any]:
        return {"entity_keys": list(entities), "topics": list(topics)}

    solo = row(("model:example model solo",), ())
    assert clustering.single_release_only([solo, dict(solo)]) is True
    assert clustering.single_release_only([solo]) is False, "nothing to compare against"
    shared_topic = row(("model:example model solo",), ("open_weights",))
    assert clustering.single_release_only([shared_topic, dict(shared_topic)]) is False, \
        "a topic the sources converge on is a theme"
    two_products = row(("model:example a", "model:example b"), ())
    assert clustering.single_release_only([two_products, dict(two_products)]) is False, \
        "two named products is a field, not one launch"
    unnamed = row((), ())
    assert clustering.single_release_only([unnamed, dict(unnamed)]) is False, \
        "no named product: it cannot be shown to be a single launch"
    lab_and_model = row(("organization:example lab", "model:example solo"), ())
    assert clustering.single_release_only([lab_and_model, dict(lab_and_model)]) is True, \
        "the lab names no second release"


def test_one_source_is_never_a_trend(clean_db):
    add_source("src-lab", name="Example Lab", source_type="lab")
    data = _release_data(topics=("inference",))
    for _ in range(3):
        publish_article("src-lab", data=data, relationship="institutional")

    result = snapshots.compute(72)
    assert result["status"] == "empty" and result["items"] == []
    assert feeds.trending_block(window_hours=72).items == []
    assert feeds.trending_block(window_hours=72).status == "empty", "no trend and no padding"


def test_two_sources_two_articles_is_not_yet_a_trend(clean_db):
    add_source("src-a", name="Example Analyst A")
    add_source("src-b", name="Example Analyst B")
    data = _release_data(topics=("inference",))
    publish_article("src-a", data=data)
    publish_article("src-b", data=data)

    result = snapshots.compute(72)
    assert result["status"] == "empty" and result["items"] == []


def test_two_sources_three_articles_is_a_trend(clean_db):
    add_source("src-a", name="Example Analyst A")
    add_source("src-b", name="Example Analyst B")
    data = _release_data(topics=("inference",))
    publish_article("src-a", data=data)
    publish_article("src-b", data=data)
    publish_article("src-a", data=data, published=_ago(hours=5))

    result = snapshots.compute(72)
    assert result["status"] == "published" and len(result["items"]) == 1
    item = result["items"][0]
    assert item["independent_sources"] == 2 and item["total_mentions"] == 3
    assert feeds.trending_block(window_hours=72).status == "ok"


def test_article_floor_is_a_config_knob(clean_db, monkeypatch):
    from cain.trends import score as scoring

    add_source("src-a", name="Example Analyst A")
    add_source("src-b", name="Example Analyst B")
    publish_article("src-a", data=_release_data(topics=("inference",)))
    publish_article("src-b", data=_release_data(topics=("inference",)))
    assert snapshots.compute(72)["items"] == []

    monkeypatch.setattr(scoring, "min_articles", lambda: 2)
    assert len(snapshots.compute(72)["items"]) == 1, "min_articles is [trends] config, not code"


def test_one_release_repeated_by_several_sources_is_not_a_theme(clean_db):
    """The D-034 rail complaint: two sources and three articles, all one launch → nothing trends."""
    add_source("src-a", name="Example Analyst A")
    add_source("src-b", name="Example Analyst B")
    data = _release_data()  # no topic tags: the only thing these share is the product name
    publish_article("src-a", data=data)
    publish_article("src-b", data=data)
    publish_article("src-a", data=data, published=_ago(hours=5))

    result = snapshots.compute(72)
    assert result["status"] == "empty" and result["items"] == []

    # the same coverage becomes a theme once the sources converge on a shared topic
    with db.conn() as c:
        c.execute("UPDATE summary_versions SET data = jsonb_set(data, '{topics}', %s)",
                  (Jsonb(["inference"]),))
    assert len(snapshots.compute(72)["items"]) == 1


def test_model_says_no_theme_and_the_cluster_is_dropped(clean_db):
    add_source("src-a", name="Example Analyst A")
    add_source("src-b", name="Example Analyst B")
    alpha = _release_data("Alpha", topics=("benchmarks",),
                          tldr="Sample claim: alpha is a release of one model (fixture).")
    beta = _release_data("Beta", topics=("inference",),
                         tldr="Sample claim: beta keeps getting faster (fixture).")
    for data in (alpha, beta):
        publish_article("src-a", data=data)
        publish_article("src-b", data=data)
        publish_article("src-a", data=data, published=_ago(hours=6))

    from cain.providers import router

    fake = router.fake_provider()
    fake.reset()

    def synth(user: str, rng: Any) -> dict[str, Any]:
        if "alpha" in user.lower():
            return {"title_en": "Example model alpha ships", "title_zh": None,
                    "synthesis": "Sample: these items are one release, not a theme.",
                    "is_trend": False}
        return {"title_en": "Labs race to cut inference costs", "title_zh": None,
                "synthesis": "Sample: two sources keep reporting cheaper inference.",
                "is_trend": True}

    fake.generators["TrendSynthesisOutput"] = synth
    try:
        result = snapshots.compute(72)
    finally:
        fake.reset()

    assert result["eligible"] == 2 and result["rejected"] == 1
    assert len(result["items"]) == 1, "the rejected cluster leaves the rail"
    kept = result["items"][0]
    assert kept["title_en"] == "Labs race to cut inference costs" and kept["rank"] == 1

    with db.conn() as c:
        rows = c.execute(
            "SELECT title_en, rank FROM trend_items WHERE snapshot_id = %s ORDER BY rank",
            (result["snapshot_id"],),
        ).fetchall()
    assert [r["rank"] for r in rows] == [1], "ranks are numbered over what survived"
    assert [i.title_en for i in feeds.trending_block(window_hours=72).items] == [
        "Labs race to cut inference costs"]


def test_trend_synthesis_keeps_the_default_is_trend(clean_db):
    from cain.pipeline.schemas import TrendSynthesisOutput

    parsed = TrendSynthesisOutput.model_validate({"title_en": "Sample", "synthesis": "Sample text."})
    assert parsed.is_trend is True, "a provider that never answers must not empty the rail"



# ───────────────────────────── D-036: what may lead ─────────────────────────────
def test_lead_floors_are_configured():
    appeal, chars = feeds._lead_floors()
    assert 0.5 <= appeal <= 0.8 and chars >= 1000


def test_a_specialist_derivation_does_not_lead_on_depth_alone(client):
    """The GDN2 case: a rigorous math note scored 0.7 and led; lead_appeal is what decides now."""
    add_source("src-math", name="Example Math Blog")
    add_source("src-lab", name="Example Lab", source_type="lab")
    add_doc("src-math", doc_id="art_math", topics=("training", "research"), score=0.9,
            lead_appeal=0.2, title_en="How to make a synthetic optimizer more stable (Part 2)")
    release = add_doc("src-lab", doc_id="art_release", topics=("model_releases",), score=0.6,
                      lead_appeal=0.85, title_en="Example Lab releases an open model (synthetic)")
    assert client.get("/api/home").json()["top_pick"]["id"] == release


def test_a_short_piece_or_a_teaser_does_not_lead(client):
    add_source("src-lab", name="Example Lab", source_type="lab")
    add_doc("src-lab", doc_id="art_brief", topics=("model_releases",), score=0.9, lead_appeal=0.9,
            body_chars=600, title_en="Synthetic brief")
    full = add_doc("src-lab", doc_id="art_full", topics=("model_releases",), score=0.5,
                   lead_appeal=0.7, title_en="Synthetic full story")
    assert client.get("/api/home").json()["top_pick"]["id"] == full


def test_appeal_weighs_against_score_within_a_tier(client):
    add_source("src-lab", name="Example Lab", source_type="lab")
    add_doc("src-lab", doc_id="art_deep", topics=("research",), score=0.8, lead_appeal=0.6)
    broad = add_doc("src-lab", doc_id="art_broad", topics=("research",), score=0.6, lead_appeal=0.95)
    assert client.get("/api/home").json()["top_pick"]["id"] == broad  # 0.57 beats 0.48


def test_unscored_stories_still_give_a_quiet_day_a_lead(client):
    add_source("src-lab", name="Example Lab", source_type="lab")
    old = add_doc("src-lab", doc_id="art_old", topics=("research",), score=0.5, lead_appeal=None,
                  body_chars=None)
    assert client.get("/api/home").json()["top_pick"]["id"] == old
