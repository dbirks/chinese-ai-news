"""ADR 0005 + D-038: publish only complete articles, and find the published date instead of missing it.

Four behaviours, all owner decisions (``docs/adr/0005-full-translation-publishing.md``, D-038 in
``docs/DECISIONS.md``):

* the gate refuses a half-processed article (``code='incomplete'``) — there is no summary, excerpt
  or link card to fall back to — and the publisher takes a live snapshot down quietly when it
  notices one;
* routing no longer offers link cards for screened-out/over-long items, and an article whose rights
  are not ``full`` is not enriched for a reader it will never reach;
* ``[publication].max_chars`` stops a huge post from eating the shared translation queue;
* ``extract`` digs out the page's own publication date (meta → ``<time>`` → JSON-LD → trafilatura)
  and records which rule worked; unknown stays NULL (ING-05).

Rows are built directly or through the shared stage harness; content is synthetic ("Example Lab",
示例…). The policy is pinned through :mod:`publication_policy`, never by editing the TOML file.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from publication_policy import LOOSE, set_publication
from test_enrich_summary import (  # shared stage harness (fake provider, seeds, fixtures)
    full_pipeline,
    load_fixture,
    run_screen,
    seed,
)
from test_publish import (  # row builders from the publication test suite
    MODEL_A,
    SEG_ZH,
    add_article,
    add_classification,
    add_score,
    add_source,
    add_summary,
    add_translation,
    article_row,
    current_doc,
    snapshot_count,
)

from cain import db
from cain.config import pipeline_config
from cain.extract.extract import ExtractResult
from cain.ids import new_id
from cain.jobs.queue import Job
from cain.pipeline import extract, registry, review_summary
from cain.providers import router
from cain.publish import gate, snapshot
from cain.sources import registry as source_registry

INCOMPLETE_REASON = "Still being translated and checked."
#: Terms that forbid what the site does (republication / derivatives); owner decision 2026-12-02 (ADR 0005).
FORBIDDING_TERMS = ("禁止转载", "不得以任何形式转载", "BY-NC-ND", "BY-ND", "no republication", "forbid republication",
                    "forbids bulk training and republication", "no reprint")


@pytest.fixture(autouse=True)
def _stage_handlers():
    registry.load_all()


@pytest.fixture(autouse=True)
def _fake_models():
    from cain.providers import fake_generators

    fake = router.fake_provider()
    fake.reset()
    fake_generators.install()
    yield fake
    fake.reset()


@pytest.fixture(autouse=True)
def _clean(_fake_models, clean_db):
    yield


@pytest.fixture
def full_only(monkeypatch):
    """The shipped policy: an approved summary is required, and the queue keeps its length guard."""
    return set_publication(monkeypatch, require_summary=True, max_chars=20000)


@pytest.fixture
def legacy(monkeypatch):
    return set_publication(monkeypatch, **LOOSE)


def _job(kind: str, payload: dict[str, Any]) -> Job:
    return Job(id=0, kind=kind, payload=payload, resource=None, priority=50, attempts=1,
               max_attempts=5, idempotency_key=f"test-{kind}-{new_id('x')}", lease_owner="test")


def _forget_date(article_id: str) -> None:
    """Drop the fixture's discovery date: the tests below start from 'the source said nothing'."""
    with db.conn() as c:
        c.execute("UPDATE articles SET published_at = NULL, published_at_raw = NULL WHERE id = %s",
                  (article_id,))


def _jobs(kind: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM jobs WHERE kind = %s ORDER BY id",
                                           (kind,)).fetchall()]


def _row(table: str, **where: Any) -> dict[str, Any] | None:
    with db.conn() as c:
        clause = " AND ".join(f"{k} = %s" for k in where) or "TRUE"
        row = c.execute(f"SELECT * FROM {table} WHERE {clause} ORDER BY id",
                        tuple(where.values())).fetchone()
    return dict(row) if row else None


def ready_article(rights: str = "full", *, status: str = "eligible") -> tuple[str, str]:
    """A full-text article of the sample length, nothing derived yet."""
    src = add_source(rights)
    art, rev = add_article(src, rights_mode=rights, status=status, segments=list(SEG_ZH.values()))
    add_classification(rev)
    add_score(rev)
    return art, rev


# ─────────────────────────── the shipped configuration ───────────────────────────
def test_shipped_config_requires_an_approved_summary_and_a_length_guard():
    publication = pipeline_config()["publication"]
    assert "require_full_translation" not in publication, \
        "D-038: publishing a complete translation is the rule, not a switch"
    assert publication["require_summary"] is True
    assert int(publication["max_chars"]) > 0, "the queue needs a length guard to stay moving"


# ─────────────────────────── gate: incomplete is not publishable ───────────────────────────
def test_article_without_a_translation_is_not_publishable(full_only):
    art, rev = ready_article()
    add_summary(rev)

    result = snapshot.publish(art)
    assert result["published"] is False
    assert result["code"] == gate.INCOMPLETE
    assert result["reason"] == INCOMPLETE_REASON
    assert snapshot_count(art) == 0, "a half-processed story must not appear on the site"

    decision = gate.evaluate(None, art)
    assert decision.publishable is False and decision.incomplete_cause == gate.CAUSE_TRANSLATION
    row = article_row(art)
    assert row["status"] == "eligible", "not an editorial hold: the work simply is not finished"
    assert row["status_reason"] == f"{gate.INCOMPLETE}: {INCOMPLETE_REASON}"


def test_unreviewed_or_incomplete_translation_is_not_publishable(full_only):
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev, review=None)  # translated, but nobody has checked it yet (VER-06)
    assert snapshot.publish(art)["code"] == gate.INCOMPLETE
    assert snapshot_count(art) == 0

    with db.conn() as c:  # a truncated translation is not a complete one (TRN-01)
        c.execute("UPDATE translation_versions SET complete = FALSE")
    assert snapshot.publish(art)["code"] == gate.INCOMPLETE
    assert gate.evaluate(None, art).incomplete_cause == gate.CAUSE_TRANSLATION


def test_translation_reviewed_with_issues_is_not_publishable(full_only):
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev, review={"result": "issues"})
    assert snapshot.publish(art)["code"] == gate.INCOMPLETE


def test_one_failed_translation_review_is_still_work_in_progress(full_only):
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev, status="issues")  # the retry is on its way
    assert snapshot.publish(art)["reason"] == INCOMPLETE_REASON
    assert gate.evaluate(None, art).review_exhausted is False


def test_used_up_review_attempts_are_stated_and_the_story_is_skipped(full_only):
    """D-036: two failed translation reviews end the route; the reason must say so, not "still being
    translated", and a story the pipeline had published leaves `enriching` for `skipped`."""
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev, version=1)
    assert snapshot.publish(art)["published"] is True  # live first, as in production
    with db.conn() as c:  # a later reviewer flagged it, and the retry failed too
        c.execute("UPDATE translation_versions SET status = 'issues' WHERE revision_id = %s", (rev,))
        c.execute("INSERT INTO translation_versions (id, revision_id, run_id, version, scope, "
                  "source_lang, segments, complete, status) "
                  "SELECT %s, revision_id, run_id, 2, scope, source_lang, segments, complete, "
                  "'issues' FROM translation_versions WHERE revision_id = %s AND version = 1",
                  (new_id("trn"), rev))

    result = snapshot.publish(art)
    assert result["published"] is False and result["code"] == gate.INCOMPLETE
    assert result["reason"] == "The translation did not pass review after 2 attempts."
    row = article_row(art)
    assert row["status"] == "skipped" and row["current_snapshot_id"] is None
    assert row["status_reason"] == "review_failed: The translation did not pass review after 2 attempts."

    # a third version under review means work in progress again
    add_translation(rev, version=3, review=None, status="pending_review")
    assert gate.evaluate(None, art).review_exhausted is False


def test_a_skipped_story_keeps_its_skip_reason_when_the_gate_holds_it(full_only):
    """A daily_cap story later re-run by hand is held while its translation is pending: the reason
    it was skipped stays, rather than becoming "still being translated" (D-036)."""
    art, rev = ready_article(status="skipped")
    with db.conn() as c:
        c.execute("UPDATE articles SET status_reason = 'daily_cap' WHERE id = %s", (art,))
    add_summary(rev)
    assert snapshot.publish(art)["code"] == gate.INCOMPLETE
    assert article_row(art)["status_reason"] == "daily_cap"


def test_complete_and_reviewed_article_publishes_in_full(full_only):
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev)

    result = snapshot.publish(art)
    assert result["published"] is True and result["mode"] == "full"
    doc = current_doc(art)["doc"]
    assert doc["tldr"]["claims"], "the summary the owner asked for is there"
    assert len(doc["reading"]["segments"]) == 3
    assert doc["reading"]["segments"][0]["en"].startswith("Example Lab said")
    assert doc["provenance"]["translation"]["review"]["result"] in ("passed", "passed_minor")


def test_self_reviewed_translation_publishes_with_the_disclosure(full_only):
    """ADR 0005 allows a same-model review; PROV-02 requires saying it was not independent."""
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev, model=MODEL_A, review={"reviewer": MODEL_A, "independent": False})

    result = snapshot.publish(art)
    assert result["published"] is True and result["mode"] == "full"
    review = current_doc(art)["doc"]["provenance"]["translation"]["review"]
    assert review["independent"] is False and review["result"] == "passed"


def test_missing_summary_blocks_even_a_finished_translation(full_only):
    art, rev = ready_article()
    add_translation(rev)
    result = snapshot.publish(art)
    assert result["code"] == gate.INCOMPLETE
    assert gate.evaluate(None, art).incomplete_cause == gate.CAUSE_SUMMARY


def test_link_only_source_can_never_publish_under_the_policy(full_only):
    src = add_source("link_only")
    art, rev = add_article(src, rights_mode="link_only", extraction_scope="title_only",
                           segments=[])
    add_classification(rev)
    add_score(rev)
    result = snapshot.publish(art)
    assert result["published"] is False and result["code"] == gate.INCOMPLETE
    assert gate.evaluate(None, art).incomplete_cause == gate.CAUSE_RIGHTS
    assert snapshot_count(art) == 0


def test_rights_below_full_logs_once_per_article(full_only, caplog):
    art, rev = ready_article("link_only")
    add_summary(rev)
    add_translation(rev)  # a complete reviewed translation exists; rights still say no

    with caplog.at_level(logging.INFO, logger="cain.publish.snapshot"):
        snapshot.publish(art)
        snapshot.publish(art)
        snapshot.publish(art)

    held = [r for r in caplog.records if "publication held" in r.getMessage()]
    assert len(held) == 1, "one article must not fill the log on every re-run"
    assert held[0].cause == gate.CAUSE_RIGHTS and held[0].rights_mode == "link_only"


def test_screened_out_still_reports_its_own_reason(full_only):
    art, rev = ready_article()
    add_summary(rev)
    with db.conn() as c:
        c.execute("UPDATE classifications SET spam = TRUE")
    decision = gate.evaluate(None, art)
    assert decision.code == gate.REASON_SPAM and decision.hold is True


def test_no_flag_brings_the_summary_card_back(legacy):
    """D-038: with every switch off, a story without a translation is still not publishable."""
    art, rev = ready_article()
    add_summary(rev)
    result = snapshot.publish(art)
    assert result["published"] is False and result["code"] == gate.INCOMPLETE
    assert gate.evaluate(None, art).incomplete_cause == gate.CAUSE_TRANSLATION
    assert snapshot_count(art) == 0


def test_a_complete_translation_may_publish_without_a_summary(legacy):
    """What ``require_summary = false`` still means: the TL;DR is optional, the translation is not."""
    art, rev = ready_article()
    add_translation(rev)
    result = snapshot.publish(art)
    assert result["published"] is True and result["mode"] == "full"
    doc = current_doc(art)["doc"]
    assert doc["tldr"] is None and doc["teaser"] == []
    assert len(doc["reading"]["segments"]) == 3


# ─────────────────────────── quiet withdrawal ───────────────────────────
def test_live_story_is_withdrawn_quietly_when_its_summary_is_rebutted():
    """The owner's site lists complete articles with an approved summary — a story that loses one
    of those comes down by itself, with no editorial hold."""
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev)
    assert snapshot.publish(art)["mode"] == "full"
    live = current_doc(art)

    with db.conn() as c:  # a later review rebuts the displayed summary (VER-06)
        c.execute("INSERT INTO review_versions (id, target_type, target_id, reviewer_kind, reviewer, "
                  "independent, scope, covered_segment_ids, result, findings) "
                  "VALUES (%s, 'summary', %s, 'model', 'collective/model-b-review', true, 'full', "
                  "'{s1}', 'issues', '[]'::jsonb)", (new_id("rvw"), live["summary_id"]))
    result = snapshot.publish(art)
    assert result["published"] is False and result["withdrawn"] is True
    assert result["quietly"] is True and result["code"] == gate.INCOMPLETE

    row = article_row(art)
    assert row["current_snapshot_id"] is None
    assert row["status"] == "enriching", "back to work in progress, not withdrawn by an editor"
    with db.conn() as c:
        snap = c.execute("SELECT withdrawn_at, withdrawn_reason FROM publication_snapshots WHERE id = %s",
                         (live["snap_id"],)).fetchone()
        action = c.execute("SELECT action, actor, reason FROM editorial_actions WHERE target_id = %s",
                           (art,)).fetchone()
    assert snap["withdrawn_at"] is not None and snap["withdrawn_reason"] == gate.INCOMPLETE
    assert action["action"] == "withdraw" and action["reason"] == INCOMPLETE_REASON

    # idempotent: a second pass changes nothing and creates no second audit row
    again = snapshot.publish(art)
    assert again["published"] is False and again.get("withdrawn") is not True


def test_republish_after_the_translation_lands(full_only):
    art, rev = ready_article()
    add_summary(rev)
    assert snapshot.publish(art)["code"] == gate.INCOMPLETE
    add_translation(rev)
    assert snapshot.publish(art)["mode"] == "full"
    assert article_row(art)["status"] == "published"


# ─────────────────────────── routing (screen / review_summary) ───────────────────────────
def test_link_only_item_is_not_enriched_for_nobody(full_only):
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="link_only")
    full_pipeline(art, rev)
    assert _jobs("translate") == [] and _jobs("annotate") == [] and _jobs("publish") == []


def test_full_rights_item_routes_through_translation(full_only):
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="full")
    full_pipeline(art, rev)
    assert len(_jobs("translate")) == 1 and _jobs("annotate") == []


def test_link_only_item_is_never_translated(full_only):
    """D-038: only `full` rights translate, so anything else is a wasted GPU hour."""
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="link_only")
    stage = review_summary._enqueue_next_stage(  # the routing decision is the unit under test
        art, rev, "link_only", segments=[{"text": "示例段落"}], source_rights_mode="link_only")
    assert stage == "held" and _row("articles", id=art)["current_snapshot_id"] is None
    assert _jobs("translate") == [] and _jobs("annotate") == [] and _jobs("publish") == []


def test_a_re_summary_after_translation_goes_back_to_the_publisher(full_only):
    """D-036: a second summary for an already-translated revision must reach the live snapshot.

    The translate key is per revision, so the enqueue is a no-op; without a publish the new (faithful)
    headline passed review and was never shown.
    """
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="full")
    seg = [{"text": "示例段落"}]
    assert review_summary._enqueue_next_stage(art, rev, "full", segments=seg, source_rights_mode="full",
                                              summary_id="sum_first") == "translate"
    # While the first translate is still queued its own path ends in a publish: nothing extra.
    assert review_summary._enqueue_next_stage(art, rev, "full", segments=seg, source_rights_mode="full",
                                              summary_id="sum_second") == "translate"
    assert _jobs("publish") == []
    with db.conn() as c:
        c.execute("UPDATE jobs SET state = 'succeeded' WHERE kind = 'translate'")
    assert review_summary._enqueue_next_stage(art, rev, "full", segments=seg, source_rights_mode="full",
                                              summary_id="sum_second") == "publish"
    assert len(_jobs("publish")) == 1 and len(_jobs("translate")) == 1


def test_a_live_story_is_still_offered_to_the_publisher_when_routing_stops(monkeypatch, full_only):
    """Rights lowered to link_only after publication: the route stops, but the live story must not
    strand — it is offered to the publisher, which takes it down."""
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev)
    assert snapshot.publish(art)["mode"] == "full"
    assert article_row(art)["status"] == "published"

    with db.conn() as c:  # the source's terms were revoked since (AC-21)
        c.execute("UPDATE sources SET rights_mode = 'link_only' "
                  "WHERE id = (SELECT source_id FROM articles WHERE id = %s)", (art,))
        c.execute("DELETE FROM jobs")
    review_summary._enqueue_next_stage(
        art, rev, "link_only", segments=[{"text": "示例段落"}], source_rights_mode="link_only")
    assert len(_jobs("publish")) == 1, "so the publisher can withdraw the story that may no longer run"
    assert _jobs("annotate") == [] and _jobs("translate") == []


def test_screen_skips_an_over_long_article_without_publishing_it(full_only, monkeypatch):
    set_publication(monkeypatch, require_summary=True,
                    max_chars=20)
    router.fake_provider().script["ScreenOutput"] = [{
        "title_en": "Sample: long", "forms": ["research"], "section": "models_research",
        "relevant": True, "spam": False, "depth": 0.9, "originality": 0.9, "relevance": 0.9,
        "cross_cultural": 0.9, "evidence": 0.9, "rationale": "sample long article",
    }]
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="full")
    out = run_screen(art, rev)
    assert out.get("skipped") == "too_long" and out["publish_enqueued"] is False
    assert out["chars"] > 20
    row = article_row(art)
    assert row["status"] == "skipped" and row["status_reason"] == "too_long"
    assert _jobs("summarize") == [] and _jobs("publish") == []


def test_translation_is_skipped_for_an_over_long_article(full_only, monkeypatch):
    set_publication(monkeypatch, require_summary=True,
                    max_chars=200)
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="full")
    stage = review_summary._enqueue_next_stage(
        art, rev, "full", segments=[{"text": "示例" * 200}], source_rights_mode="full")
    assert stage == "skipped:too_long"
    assert _jobs("translate") == []
    assert article_row(art)["status"] == "skipped"
    assert article_row(art)["status_reason"] == "too_long"


def test_no_length_guard_without_the_key(legacy):
    art, rev = seed(load_fixture("benchmark-claim-lab"), rights="full")
    assert review_summary._enqueue_next_stage(
        art, rev, "full", segments=[{"text": "示例" * 2000}], source_rights_mode="full") == "translate"


# ─────────────────────────── published dates (ING-05) ───────────────────────────
BODY = ("<p>示例实验室发布新的开放权重模型，以下是合成的正文内容，用来让页面看起来像一篇文章。"
        "全部数字与机构名称都是虚构的，不代表任何真实模型或事件。</p>") * 3


def page(head_extra: str = "", body: str = BODY, *, container: str = "article",
         decoy_nav: bool = True) -> str:
    inner = f"<{container}><h1>示例实验室发布新模型（合成示例）</h1>{body}</{container}>"
    nav = ("<div class='nav'><time datetime='2000-01-01T00:00:00Z'>归档</time></div>"
           if decoy_nav else "")
    return (f"<html><head><title>示例实验室发布新模型</title>{head_extra}</head>"
            f"<body>{inner}{nav}</body></html>")


def resolve(html: str, *, article: dict | None = None,
            extracted: ExtractResult | None = None):
    return extract.resolve_published_at(html, article or {}, extracted)


def test_meta_article_published_time_is_used():
    html = page("<meta property='article:published_time' content='2026-05-01T09:30:00+08:00'>")
    when, raw, source = resolve(html)
    assert when == datetime(2026, 5, 1, 1, 30, tzinfo=UTC)
    assert raw == "2026-05-01T09:30:00+08:00"
    assert source == extract.DATE_META_PUBLISHED_TIME


@pytest.mark.parametrize("name", ["pubdate", "publishdate", "date", "publication-date"])
def test_named_date_meta_is_used(name):
    html = page(f"<meta name='{name}' content='2026-05-02T11:00:00+08:00'>")
    when, _, source = resolve(html)
    assert when == datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    assert source == extract.DATE_META_NAMED


def test_time_element_inside_the_article_is_used_and_nav_noise_is_not():
    html = ("<html><body><article><time datetime='2026-05-03T08:15:00+08:00'>3月5日</time>"
            "<p>示例实验室的发布时间标记。</p></article>"
            "<div class='sidebar'><time datetime='2019-01-01T00:00:00Z'>旧归档</time></div>"
            "</body></html>")
    when, _, source = resolve(html)
    assert when == datetime(2026, 5, 3, 0, 15, tzinfo=UTC)
    assert source == extract.DATE_TIME_ELEMENT

    outside = ("<html><body><main><p>示例正文没有任何日期标记，只是需要足够长的中文文本内容而已。"
               "第二段继续说明这个页面完全由测试数据构成。</p></main>"
               "<footer><time datetime='2019-01-01T00:00:00Z'>页脚</time></footer></body></html>")
    assert resolve(outside) == (None, None, None)


def test_main_container_counts_as_the_article():
    html = ("<html><body><main><time datetime='2026-05-04T12:00:00Z'>日期</time>"
            "<p>示例正文内容，位于 main 容器内。</p></main></body></html>")
    when, _, source = resolve(html)
    assert when == datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    assert source == extract.DATE_TIME_ELEMENT


def test_json_ld_date_published_is_used_graph_and_single():
    single = page("<script type='application/ld+json'>{\"@type\": \"NewsArticle\","
                  "\"headline\": \"示例实验室发布新模型\","
                  "\"datePublished\": \"2026-05-05T07:45:00+08:00\"}</script>")
    when, raw, source = resolve(single)
    assert when == datetime(2026, 5, 4, 23, 45, tzinfo=UTC)
    assert raw == "2026-05-05T07:45:00+08:00" and source == extract.DATE_JSON_LD

    graph = page("<script type='application/ld+json'>{\"@graph\":["
                 "{\"@type\": \"Organization\", \"name\": \"Example Lab\"},"
                 "{\"@type\": \"BlogPosting\", \"datePublished\": \"2026-05-06T10:00:00Z\"}"
                 "]}</script>")
    assert resolve(graph)[2] == extract.DATE_JSON_LD
    assert resolve(graph)[0] == datetime(2026, 5, 6, 10, 0, tzinfo=UTC)

    broken = page("<script type='application/ld+json'>{not json at all</script>")
    assert resolve(broken) == (None, None, None)


def test_trafilatura_date_is_the_last_resort():
    extracted = ExtractResult(title=None, author=None, published_at=None,
                              published_at_raw="2026-05-07 06:00", language="zh-Hans",
                              scope="full_text")
    when, raw, source = resolve(page(), extracted=extracted)
    assert source == extract.DATE_TRAFILATURA and raw == "2026-05-07 06:00"
    assert when == datetime(2026, 5, 6, 22, 0, tzinfo=UTC), "naive = the source's own zone"


def test_the_og_declaration_beats_a_later_generic_meta():
    html = page("<meta name='date' content='2026-05-09T00:00:00Z'>"
                "<meta property='article:published_time' content='2026-05-08T00:00:00Z'>")
    when, _, source = resolve(html)
    assert source == extract.DATE_META_PUBLISHED_TIME
    assert when == datetime(2026, 5, 8, 0, 0, tzinfo=UTC)


def test_undateable_page_stays_unknown_never_invented():
    html = ("<html><body><article><h1>无日期示例</h1>"
            "<p>这一页没有任何日期声明，抽取时必须保持未知，而不是用抓取时间代替。</p>"
            "<p>第二段继续用合成内容填满正文，用来证明不是页面太短才没有日期。</p>"
            "</article></body></html>")
    assert resolve(html) == (None, None, None)
    assert resolve("<html><body><p>坏日期</p></body></html>",
                   extracted=ExtractResult(title=None, author=None, published_at=None,
                                          published_at_raw="昨天下午", language="zh-Hans",
                                          scope="full_text")) == (None, None, None)


def test_a_date_the_feed_already_gave_wins():
    feed_date = datetime(2026, 4, 1, 0, 0, tzinfo=UTC)
    html = page("<meta property='article:published_time' content='2026-05-08T00:00:00Z'>")
    when, raw, source = resolve(html, article={"published_at": feed_date,
                                              "published_at_raw": "Fri, 01 Apr 2026 08:00:00 +0800"})
    assert when == feed_date and source == extract.DATE_FEED
    assert raw == "Fri, 01 Apr 2026 08:00:00 +0800"


def test_extract_stores_the_date_and_its_source(monkeypatch, full_only):
    from cain.fetch import robots

    monkeypatch.setattr(robots, "allowed", lambda url: True)
    src = add_source("full")
    art, _rev = add_article(src, rights_mode="full", status="discovered")
    _forget_date(art)
    html = page("<script type='application/ld+json'>{\"@type\": \"NewsArticle\","
                "\"datePublished\": \"2026-05-05T07:45:00+08:00\"}</script>")

    out = extract.handle(_job("extract", {"article_id": art, "content_html": html}))
    assert out["published_at_source"] == extract.DATE_JSON_LD
    row = article_row(art)
    assert row["published_at"] == datetime(2026, 5, 4, 23, 45, tzinfo=UTC)
    assert row["published_at_raw"] == "2026-05-05T07:45:00+08:00"
    revision = _row("article_revisions", id=out["revision_id"])
    assert revision["raw_meta"]["published_at_source"] == extract.DATE_JSON_LD
    assert revision["raw_meta"]["published_at_raw"] == "2026-05-05T07:45:00+08:00"


def test_extract_keeps_an_unknown_date_unknown(monkeypatch, full_only):
    from cain.fetch import robots

    monkeypatch.setattr(robots, "allowed", lambda url: True)
    src = add_source("full")
    art, _rev = add_article(src, rights_mode="full", status="discovered")
    _forget_date(art)
    out = extract.handle(_job("extract", {"article_id": art, "content_html": page(decoy_nav=False)}))
    assert out["published_at"] is None and out["published_at_source"] is None
    row = article_row(art)
    assert row["published_at"] is None and row["published_at_raw"] is None
    raw_meta = _row("article_revisions", id=out["revision_id"])["raw_meta"]
    assert "published_at_source" not in raw_meta and "published_at_raw" not in raw_meta


# ─────────────────────────── source registry rights (ADR 0005) ───────────────────────────
def test_shipped_sources_are_full_rights_with_terms_checked():
    source_registry.sync_from_yaml()
    enabled = source_registry.list_sources(enabled_only=True)
    assert len(enabled) >= 10, "the shipped registry has live sources"
    for source in enabled:
        assert source["rights_mode"] == "full", source["id"]
        assert source["rights_basis"] == "owner_accepted", source["id"]
        assert source["max_excerpt_chars"] == 0, source["id"]
        notes = source["terms_notes"] or ""
        assert notes, source["id"]
        assert not any(term.lower() in notes.lower() for term in FORBIDDING_TERMS), \
            f"{source['id']}: its terms forbid republication or derivatives, so it must not be enabled"


def test_sources_whose_terms_forbid_translation_are_off_and_link_only():
    source_registry.sync_from_yaml()
    for sid in ("kexuefm", "qbitai", "ruanyifeng", "sspai", "diygod", "ithome_tw", "techorange_tw"):
        source = source_registry.get_source(sid)
        assert source is not None, sid
        assert source["enabled"] is False and source["rights_mode"] == "link_only", sid


def test_registry_sync_updates_rights_on_existing_rows(tmp_path):
    """Sync is the operator's lever: rights fields on an existing row must follow the file."""
    first = tmp_path / "sources.yaml"
    first.write_text(
        "sources:\n  - id: src_checked_later\n    name: Example Blog Checked Later\n"
        "    homepage: https://example.test/\n    source_type: independent_blog\n"
        "    adapter: rss\n    adapter_config: {feed_url: 'https://example.test/feed'}\n"
        "    rights_mode: link_only\n    rights_basis: unknown\n"
        "    enabled: true\n", encoding="utf-8")
    assert source_registry.sync_from_yaml(first)["inserted"] == 1
    before = source_registry.get_source("src_checked_later")
    assert before["rights_mode"] == "link_only"

    second = tmp_path / "sources2.yaml"
    second.write_text(first.read_text(encoding="utf-8")
                      .replace("rights_mode: link_only", "rights_mode: full")
                      .replace("rights_basis: unknown",
                               "rights_basis: owner_accepted"), encoding="utf-8")
    assert source_registry.sync_from_yaml(second)["updated"] == 1
    after = source_registry.get_source("src_checked_later")
    assert after["rights_mode"] == "full" and after["rights_basis"] == "owner_accepted"


def test_registry_load_rejects_a_removed_rights_mode(tmp_path):
    """D-038: summary_only/excerpt are gone, and the loader says so instead of the DB."""
    bad = tmp_path / "sources.yaml"
    for mode in ("summary_only", "excerpt"):
        bad.write_text(
            "sources:\n  - id: src_old\n    name: Example Old Blog\n"
            "    homepage: https://example.test/\n    source_type: independent_blog\n"
            "    adapter: rss\n    adapter_config: {feed_url: 'https://example.test/feed'}\n"
            f"    rights_mode: {mode}\n    rights_basis: unknown\n", encoding="utf-8")
        with pytest.raises(ValueError, match="no longer exists"):
            source_registry.sync_from_yaml(bad)
    assert source_registry.get_source("src_old") is None, "the entry must not reach the database"


def test_the_database_rejects_a_removed_rights_mode(clean_db):
    """Migration 0007 replaced the CHECK: the database says no even if a caller forgets to."""
    from cain import db

    with pytest.raises(psycopg.errors.CheckViolation), db.conn() as c:
        c.execute(
            "INSERT INTO sources (id, name, homepage, source_type, adapter, rights_mode) "
            "VALUES ('src_rejected', 'Example Rejected', 'https://example.test', 'blog', 'rss', "
            "'summary_only')")
    with pytest.raises(psycopg.errors.CheckViolation), db.conn() as c:
        c.execute("INSERT INTO sources (id, name, homepage, source_type, adapter, rights_mode) "
                  "VALUES ('src_rejected2', 'Example Rejected', 'https://example.test', 'blog', "
                  "'rss', 'excerpt')")
    with db.conn() as c:  # and the new default is link_only: a source starts off, not summarised
        c.execute("INSERT INTO sources (id, name, homepage, source_type, adapter) "
                  "VALUES ('src_default', 'Example Default', 'https://example.test', 'blog', 'rss')")
        mode = c.execute("SELECT rights_mode AS m FROM sources WHERE id = 'src_default'").fetchone()["m"]
    assert mode == "link_only"


def test_the_feed_headline_wins_over_the_page_title():
    """D-036: OSCHINA's <title> is the site name on every story; the feed item's title is the headline."""
    site = "示例社区 - 开源 × AI · 开发者生态社区"
    assert extract.revision_title("示例实验室开源推理代码", site) == "示例实验室开源推理代码"
    assert extract.revision_title("示例标题", "示例标题 - 示例网") == "示例标题"
    assert extract.revision_title("", "页面标题（合成示例）") == "页面标题（合成示例）"
    assert extract.revision_title(None, None) == ""


# ─────────────────────────── teaser feeds (D-036) ───────────────────────────
TEASER = ("<p>示例博客的这篇合成文章只在订阅源里给出开头一段，用来测试摘要式订阅源。</p>"
          "<p>第二段同样是虚构内容。</p>"
          "<p class=\"more\"><a href=\"https://example.test/post/1\">[...]</a></p>")


def test_a_teaser_feed_body_is_detected_but_a_full_one_is_not():
    from cain.extract.boilerplate import feed_body_truncated

    assert feed_body_truncated(TEASER)
    assert feed_body_truncated("<p>开头。</p><p><a href='u'>阅读全文</a></p>")
    assert not feed_body_truncated("<p>完整正文。</p>" * 3)
    long_post = "<p>" + "这是一篇完整的合成长文。" * 200 + "</p><p><a href='u'>阅读原文</a></p>"
    assert not feed_body_truncated(long_post), "a full post that ends with 阅读原文 is still the post"
    middle = "<p>文中提到“继续阅读”这几个字。</p>" + "<p>后面还有很多合成正文段落。</p>" * 60
    assert not feed_body_truncated(middle)


def test_a_teaser_feed_with_an_unreadable_page_is_kept_as_an_excerpt(monkeypatch, full_only):
    """kexue.fm: the feed ships the opening and a [...] link, the page answers a cookie challenge."""
    from cain.fetch import robots
    from cain.fetch.safe import FetchError

    monkeypatch.setattr(robots, "allowed", lambda url: True)

    def blocked(url, **kw):
        raise FetchError("permanent", "403 cookie challenge")

    monkeypatch.setattr(extract, "fetch", blocked)
    src = add_source("full")
    art, _rev = add_article(src, rights_mode="full", status="discovered")
    out = extract.handle(_job("extract", {"article_id": art, "content_html": TEASER}))
    assert out["scope"] == "feed_excerpt"
    revision = _row("article_revisions", id=out["revision_id"])
    assert revision["extraction_scope"] == "feed_excerpt"
    assert article_row(art)["status"] == "extracted", "screened next, never failed for the page"


def test_a_teaser_feed_reads_the_page_when_it_can(monkeypatch, full_only):
    from types import SimpleNamespace

    from cain.fetch import robots

    monkeypatch.setattr(robots, "allowed", lambda url: True)
    body = page(decoy_nav=False)
    monkeypatch.setattr(extract, "fetch", lambda url, **kw: SimpleNamespace(
        body=body.encode("utf-8"), headers={"content-type": "text/html; charset=utf-8"}, status=200))
    src = add_source("full")
    art, _rev = add_article(src, rights_mode="full", status="discovered")
    out = extract.handle(_job("extract", {"article_id": art, "content_html": TEASER}))
    assert out["scope"] == "full_text"


def test_a_live_teaser_is_taken_down_and_skipped_as_excerpt_only(full_only):
    """A translated-and-reviewed teaser is still not the article (D-036)."""
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev)
    assert snapshot.publish(art)["mode"] == "full"
    with db.conn() as c:
        c.execute("UPDATE article_revisions SET extraction_scope = 'feed_excerpt' WHERE id = %s", (rev,))
    result = snapshot.publish(art)
    assert result["published"] is False and result["withdrawn"] is True
    row = article_row(art)
    assert row["status"] == "skipped" and row["current_snapshot_id"] is None
    assert row["status_reason"] == f"{gate.EXCERPT_ONLY}: {gate.EXCERPT_ONLY_REASON}"
    assert gate.evaluate(None, art).incomplete_cause == gate.CAUSE_TEXT


def test_the_public_card_carries_the_lead_inputs(full_only):
    """D-036: the lead query reads lead_appeal and body_chars from the snapshot (public docs only)."""
    art, rev = ready_article()
    add_summary(rev)
    add_translation(rev)
    with db.conn() as c:
        c.execute("UPDATE article_scores SET dimensions = '{\"lead_appeal\": 0.75}' WHERE revision_id = %s",
                  (rev,))
        chars = c.execute("SELECT sum(char_length(text)) AS n FROM source_segments WHERE revision_id = %s",
                          (rev,)).fetchone()["n"]
    snapshot.publish(art)
    doc = current_doc(art)["doc"]
    assert doc["lead_appeal"] == 0.75 and doc["body_chars"] == chars > 0
