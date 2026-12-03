"""Acceptance: ingest identity, source health, revisions, attribution, ranking, gate, crash safety.

Covers spec §16 rows AC-01 (identity + idempotency + empty polls), AC-02 (429/403/healthy peer),
AC-03 (unknown date, truncated source, corrected revision), AC-04 (attributed interview),
AC-05 (rubric ranking without viewpoint or recency abuse), AC-09 (a lab claim stays a claim),
AC-10 (an unsupported summary never goes public) and AC-23 (expired lease reclaimed).

Everything runs through the real queue and stages against the local synthetic web
(``conftest.web``/``pipe``) with the deterministic FakeProvider; no network, no real text.
"""
from __future__ import annotations

import itertools
import json
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from cain import db
from cain.jobs import queue, runner, scheduler
from cain.providers import fake_generators

from .conftest import admin, rfc822, rows, scalar

# ─────────────────────────────── synthetic content ───────────────────────────────
# Distinct Chinese paragraphs per article: identical or reordered text is *correctly* treated as
# a near-duplicate copy (ING-04), which would hide the behaviour these tests look at.

CACHE_TITLE = "示例笔记：向量检索的缓存策略"
CACHE_PARAS = [
    "这篇笔记记录了一个小团队在示例向量库里调整缓存策略的过程，重点是把热数据留在内存里。" * 2,
    "作者比较了两种淘汰方式，认为在示例工作负载下按访问频率淘汰更稳定，而按插入时间淘汰会造成抖动。" * 2,
    "文末给出了示例配置，并提醒读者这些结论依赖具体的机器和查询分布，不一定适用于其他场景。" * 2,
]
CACHE_SUMMARY = "示例笔记：作者记录向量库缓存策略的调整过程与两种淘汰方式的比较。"

LICENCE_TITLE = "示例观察：数据集授权的三种写法"
LICENCE_PARAS = [
    "文章梳理了三个示例数据集的授权条款，指出同名许可在不同版本里的差别很大。" * 2,
    "作者认为研究者常常误读了非商业条款，导致论文里的复现步骤其实并不合规。" * 2,
    "他建议项目在发布时把数据清单与许可变更一起归档，方便后来者核对。" * 2,
]

NO_DATE_TITLE = "示例随笔：端侧推理的现实边界"
NO_DATE_PARAS = [
    "作者长期在手机芯片上做示例推理实验，他发现真正限制体验的是内存拷贝而不是浮点算力。" * 2,
    "他把一个量化后的示例模型跑在开发板上，记录了功耗与延迟的波动区间。" * 2,
    "文章最后讨论了两种类比方案的取舍，并承认样本量还太小，暂时给不出结论。" * 2,
]

ROADMAP_TITLE = "示例快报：某实验室的路线图"
ROADMAP_BODY = ["示例实验室开了一场小会，公布了下一步的示例计划。"]
ROADMAP_SUMMARY = (
    "示例实验室在沟通会上公布了路线图：下季度开源评测脚本与数据说明，随后再讨论权重开放的范围。"
    "负责人强调目前公开的只是单次内部实验结果，外部复现仍在安排。" * 2
)

INTERVIEW_TITLE = "示例访谈：开源模型的两种立场"
INTERVIEW_PARAS = [
    "主持人王青：先把问题放回具体场景，今天请两位聊示例模型的部署成本。",
    "工程师陈默认为，长上下文推理的瓶颈已经从算力转到显存带宽，所以堆卡数量意义有限。" * 2,
    "研究员李然表示，她更担心评测集污染，认为很多刷新纪录的成绩并没有说明数据清洗过程。" * 2,
    "王青追问两人是否支持无条件开放权重；陈默回答要看风险等级，李然说他反对的是不做评估就公开。" * 2,
    "主持人王青：访谈记录仅作交流使用。",
]

ESSAY_TITLE = "示例长文：从编译器视角看推理栈"
ESSAY_PARAS = [
    "这篇长文从编译器的角度重新梳理了推理栈，指出算子融合的本质是把调度决策提前到离线阶段。" * 3,
    "作者用示例图解释了为什么图编译与逐算子执行在延迟分布上不同，并给出了可复现的测量口径。" * 3,
    "他还讨论了国内团队在工具链上的重复投入，认为缺少共享的中间表示让优化难以沉淀。" * 3,
    "文章末尾列出了三项可验证的假设，并邀请读者用同一套示例数据去反驳它们。" * 3,
]

SPAM_TITLE = "示例推广：限时优惠码领取"
SPAM_PARAS = [
    "点击链接即可领取优惠码，限时三天，抽奖活动同步开启。" * 2,
    "转发推广文案就有机会获得奖品，详情请点击链接。" * 2,
]

OPINION_A_TITLE = "示例观点：权重应该默认开放"
OPINION_A_PARAS = [
    "作者主张把模型权重默认开放，理由是中小团队没有能力从零训练，封闭只会让研究变成黑箱。" * 2,
    "他承认开放权重会增加滥用面，但认为审计与水印同样可以在开放生态里推进。" * 2,
    "文中用两个示例项目说明社区复现速度依赖于权重可得性。" * 2,
]

OPINION_B_TITLE = "示例观点：先评估再公开"
OPINION_B_PARAS = [
    "另一位作者反驳了默认开放的立场，她认为在没有统一评估之前就公开权重是不负责任的做法。" * 2,
    "她建议设立最低门槛：能力测试、红队记录与投诉渠道，三者齐备才谈发布。" * 2,
    "她也承认自己担心评估被当作拖延的借口，因此要求评估周期设定明确的截止期限。" * 2,
]

LAB_TITLE = "示例实验室称在基准上刷新纪录"
LAB_PARAS = [
    "示例实验室发布博客称，其新模型在示例基准上刷新了公开纪录，并列出了具体分数。" * 2,
    "博客同时宣布下季度会公开评测脚本与数据说明，但目前不接受外部审计。" * 2,
    "几位研究者回应说，尚未看到原始输出与采样设置，暂时无法判断结论是否稳健。" * 2,
]

NOTES_TITLE = "示例训练日志：数据清洗的三十天"
NOTES_PARAS = [
    "一家示例创业公司公开了三十天的数据清洗日志，记录了去重与过滤的具体步骤。" * 2,
    "日志里写明大部分清洗规则针对重复网页，并给出了清洗前后的样本对比。" * 2,
    "作者提到他们还没有做能力评测，只能说数据分布更干净。" * 2,
]

EVAL_TITLE = "示例工具：把评测跑在自己的机器上"
EVAL_PARAS = [
    "这篇工具介绍讲了一个示例评测器，它把配置、题库和报告都放在本地目录里。" * 2,
    "作者演示了如何替换题库，并提醒默认题库存在污染风险。" * 2,
    "仓库还附带了示例脚本，用于生成可比较的延迟报告。" * 2,
]

# ─────────────────────────────── helpers ───────────────────────────────


@contextmanager
def _only(*kinds: str):
    """Temporarily restrict which job kinds the worker may claim (partial drain for AC-10/23)."""
    saved = dict(runner.HANDLERS)
    runner.HANDLERS.clear()
    runner.HANDLERS.update({k: saved[k] for k in kinds if k in saved})
    try:
        yield
    finally:
        runner.HANDLERS.clear()
        runner.HANDLERS.update(saved)


#: model stages that belong to one article's enrichment (trend synthesis is a separate cadence job)
_ENRICH_STAGES = ("screen", "summarize", "review_summary", "translate", "review_translation", "annotate")


def stage_run_counts() -> dict[str, int]:
    """Per-stage model-call counts for article enrichment; unchanged counts prove no re-enrichment."""
    counts = {r["stage"]: int(r["n"]) for r in rows(
        "SELECT stage, count(*) AS n FROM processing_runs GROUP BY stage")}
    return {stage: n for stage, n in counts.items() if stage in _ENRICH_STAGES}


def ids_in(client, path: str, params: dict[str, Any] | None = None) -> list[str]:
    r = client.get(path, params=params or {})
    assert r.status_code == 200, f"{path} -> {r.status_code}"
    return [item["id"] for item in r.json()["items"]]


def all_public_ids(client) -> set[str]:
    """Every article id the public API currently lists anywhere."""
    found: set[str] = set(ids_in(client, "/api/latest")) | set(ids_in(client, "/api/ranked"))
    found |= set(ids_in(client, "/api/voices"))
    home = client.get("/api/home").json()
    if home.get("top_pick"):
        found.add(home["top_pick"]["id"])
    for block in home["sections"]:
        found |= {item["id"] for item in block["items"]}
    return found


def article_id_for(client, title: str) -> str:
    art_id = scalar("SELECT id FROM articles WHERE original_title = %s", title)
    assert art_id is not None, f"no article row for {title!r}"
    return art_id


def script_screen(fake, cases: dict[str, dict[str, Any]]) -> None:
    """Route the cheap screen by article title: each case overrides the sample generator output.

    Overriding (instead of queueing ``fake.script["ScreenOutput"]``) keeps the payload attached to
    the article it belongs to, whatever order the queue happens to claim the screen jobs in.
    """
    base = fake_generators.screen_output

    def gen(user, rng):
        for marker, override in cases.items():
            if marker in user:
                return {**base(user, rng), **override}
        return base(user, rng)

    fake.generators["ScreenOutput"] = gen


def script_summary(fake, cases: dict[str, dict[str, Any]]) -> None:
    """Per-article TL;DR payloads (same routing rule as :func:`script_screen`)."""
    base = fake_generators.summary_output

    def gen(user, rng):
        for marker, payload in cases.items():
            if marker in user:
                return {**base(user, rng), **payload}
        return base(user, rng)

    fake.generators["StructuredSummary"] = gen


#: a controlled dispatcher clock: a distinct past due slot per repoll(), always behind wall-clock
#: now() so a source parked by Retry-After stays parked
_slot_step = itertools.count()


def repoll(pipe, *source_ids: str) -> dict:
    """Ask the dispatcher for another poll of these sources (past due + a fresh due slot → new key).

    Returns the tick's counters plus the drain stats, so a test can assert that a source in backoff
    was *not* re-enqueued.
    """
    with db.conn() as c:
        for sid in source_ids:
            c.execute("UPDATE sources SET poll_interval_s = 1, "
                      "next_due_at = now() - interval '1 hour' WHERE id = %s", (sid,))
    moment = datetime.now(UTC) - timedelta(minutes=30) + timedelta(seconds=10 * next(_slot_step))
    counts = scheduler.tick(now=moment)
    return {"tick": counts, **pipe.drain(tick=False)}


# ─────────────────────────────── AC-01 ───────────────────────────────


def test_ac01_repeated_feed_and_tracking_variant_stay_one_article_with_one_revision(pipe, web, client):
    """AC-01: same item served twice, plus a utm_source variant, is one identity and no re-enrichment."""
    pipe.source("ac01_blog", items=[{"slug": "cache", "title": CACHE_TITLE,
                                     "paragraphs": CACHE_PARAS, "date": rfc822(
                                         datetime.now(UTC) - timedelta(hours=6)),
                                     "author": "示例作者", "summary": CACHE_SUMMARY}])
    pipe.drain()
    assert scalar("SELECT count(*) FROM jobs WHERE state = 'dead'") == 0

    art = scalar("SELECT id FROM articles")
    canonical = scalar("SELECT canonical_url FROM articles")
    assert scalar("SELECT count(*) FROM article_revisions") == 1
    runs_after_first = stage_run_counts()
    assert runs_after_first["summarize"] >= 1, "the item should have been enriched"
    assert client.get(f"/api/articles/{art}").status_code == 200

    # delivery two: the identical entry plus a tracking-parameter copy of the same link
    link = web.url("/ac01_blog/cache.html")
    web.feed("/ac01_blog/feed.xml", [
        {"title": CACHE_TITLE, "link": link, "date": rfc822(datetime.now(UTC) - timedelta(hours=6))},
        {"title": CACHE_TITLE, "link": f"{link}?utm_source=newsletter&utm_campaign=ac01",
         "date": rfc822(datetime.now(UTC) - timedelta(hours=6))},
    ])
    repoll(pipe, "ac01_blog")

    assert scalar("SELECT count(*) FROM articles") == 1, "tracking params must not mint an identity (ING-04)"
    assert canonical == link, "the canonical url is the tracking-free one"
    assert scalar("SELECT count(*) FROM article_revisions") == 1, "same content → one revision (AC-01)"
    assert stage_run_counts() == runs_after_first, "no duplicate enrichment for the same revision (PIPE-02)"

    polls = rows("SELECT outcome, discovered, new_items FROM source_polls WHERE source_id = 'ac01_blog' "
                 "ORDER BY started_at, id")
    assert [p["outcome"] for p in polls[:2]] == ["ok", "ok"]
    assert polls[1]["new_items"] == 0 and polls[1]["discovered"] == 2, "both entries matched one article"
    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'extract'") == 1

    # delivery three: a clean, successful feed with nothing in it → recorded as 'empty', not a failure
    web.feed("/ac01_blog/feed.xml", [])
    repoll(pipe, "ac01_blog")
    last = rows("SELECT outcome, discovered, new_items FROM source_polls WHERE source_id = 'ac01_blog' "
                "ORDER BY started_at, id")[-1]
    assert last == {"outcome": "empty", "discovered": 0, "new_items": 0}
    assert scalar("SELECT count(*) FROM articles") == 1
    assert stage_run_counts() == runs_after_first


def test_ac01_two_sources_same_paragraph_is_one_enrichment(pipe, client):
    """AC-01/ING-04: the same text published by a second source is linked as a copy, not re-enriched."""
    pipe.source("ac01_origin", items=[{"slug": "lic", "title": LICENCE_TITLE,
                                       "paragraphs": LICENCE_PARAS,
                                       "date": rfc822(datetime.now(UTC) - timedelta(hours=9))}])
    pipe.drain()
    runs1 = stage_run_counts()

    # an aggregator republishes the identical article (different URL, same body)
    pipe.source("ac01_agg", items=[{"slug": "lic-copy", "title": LICENCE_TITLE,
                                    "paragraphs": LICENCE_PARAS,
                                    "date": rfc822(datetime.now(UTC) - timedelta(hours=2))}])
    pipe.drain()
    runs2 = stage_run_counts()

    copy = scalar("SELECT id FROM articles WHERE source_id = 'ac01_agg'")
    assert scalar("SELECT duplicate_of IS NOT NULL FROM articles WHERE id = %s", copy) is True
    assert runs2 == runs1, "the copy is never enriched a second time"
    assert scalar("SELECT count(*) FROM summary_versions sv JOIN article_revisions r ON r.id = sv.revision_id"
                  " JOIN articles a ON a.id = r.article_id WHERE a.source_id = 'ac01_agg'") == 0
    assert copy not in all_public_ids(client), "a syndicated copy is not published twice (RNK-02)"


# ─────────────────────────────── AC-02 ───────────────────────────────


def test_ac02_rate_limited_and_denied_sources_do_not_stop_the_healthy_one(pipe, web, client):
    """AC-02: 429 with Retry-After backs off, 403 dies without endless retry, the third source publishes."""
    now = datetime.now(UTC)
    pipe.source("ac02_limited", items=[])
    pipe.source("ac02_denied", items=[])
    pipe.source("ac02_ok", items=[{"slug": "lic", "title": LICENCE_TITLE, "paragraphs": LICENCE_PARAS,
                                   "date": rfc822(now - timedelta(hours=1))}])
    web.status("/ac02_limited/feed.xml", 429, {"Retry-After": "120"})
    web.status("/ac02_denied/feed.xml", 403)

    out = pipe.drain()
    assert out["by_state"].get("dead", 0) == 1, "only the permanent denial is dead"

    limited = rows("SELECT backoff_until, consecutive_errors, last_error FROM sources WHERE id = 'ac02_limited'")[0]
    gap = (limited["backoff_until"] - datetime.now(UTC)).total_seconds()
    assert 100 < gap < 121, f"Retry-After: 120 not honoured ({gap}s)"
    assert limited["consecutive_errors"] == 1 and "429" in limited["last_error"]
    poll_limited = rows("SELECT state, error_class, attempts FROM jobs WHERE kind = 'poll_source' "
                        "AND payload->>'source_id' = 'ac02_limited'")[0]
    assert poll_limited["state"] == "queued" and poll_limited["error_class"] == "transient"

    denied_job = rows("SELECT state, error_class, attempts FROM jobs WHERE kind = 'poll_source' "
                      "AND payload->>'source_id' = 'ac02_denied'")[0]
    assert denied_job["state"] == "dead" and denied_job["error_class"] == "rights"
    denied = rows("SELECT backoff_until, enabled FROM sources WHERE id = 'ac02_denied'")[0]
    assert denied["enabled"] is True and 23 * 3600 < (denied["backoff_until"] - now).total_seconds() < 24 * 3600 + 600

    ok_polls = rows("SELECT outcome, http_status, retry_after_s FROM source_polls "
                    "WHERE source_id = %s ORDER BY started_at", "ac02_limited")
    assert ok_polls[0]["outcome"] == "rate_limited" and ok_polls[0]["retry_after_s"] == 120
    assert rows("SELECT outcome, http_status FROM source_polls WHERE source_id = 'ac02_denied'")[0] == {
        "outcome": "denied", "http_status": 403}

    ok_art = scalar("SELECT id FROM articles WHERE source_id = 'ac02_ok'")
    assert scalar("SELECT status FROM articles WHERE id = %s", ok_art) == "published"
    assert ok_art in ids_in(client, "/api/latest"), "one broken source must not stall the queue"

    # nothing is retried against the two failing sources on the next drain: the dispatcher parks them
    hits_before = {p: web.hits(p) for p in ("/ac02_limited/feed.xml", "/ac02_denied/feed.xml")}
    polls_before = scalar("SELECT count(*) FROM source_polls")
    out = repoll(pipe, "ac02_limited", "ac02_denied")
    assert out["tick"]["polls_enqueued"] == 0, "a backed-off source is not re-dispatched (SRC-02)"
    assert out["tick"]["polls_skipped"] == 0
    for path, hits in hits_before.items():
        assert web.hits(path) == hits, f"{path} was fetched again while in backoff (ING-02)"
    assert scalar("SELECT count(*) FROM source_polls") == polls_before
    denied_retry = rows("SELECT state, attempts FROM jobs WHERE kind = 'poll_source' "
                        "AND payload->>'source_id' = 'ac02_denied'")[0]
    assert denied_retry["state"] == "dead" and denied_retry["attempts"] == 1, "no endless retry (PIPE-03)"


# ─────────────────────────────── AC-03 ───────────────────────────────


def test_ac03_unknown_date_stays_unknown_and_is_never_invented(pipe, client):
    """AC-03/ING-05: an item with no pubDate publishes with published_at null (not "now")."""
    pipe.source("ac03_nodate", items=[{"slug": "edge", "title": NO_DATE_TITLE,
                                       "paragraphs": NO_DATE_PARAS, "date": None}])
    pipe.drain()
    art = scalar("SELECT id FROM articles")
    assert scalar("SELECT published_at FROM articles") is None
    assert scalar("SELECT published_at_raw FROM articles") is None

    doc = client.get(f"/api/articles/{art}").json()
    assert doc["published_at"] is None, "unknown date is null in the card (API §8)"
    assert doc["provenance"]["source_published_at"] is None
    assert doc["discovered_at"] and doc["mode"] == "full"
    assert doc["provenance"]["source_published_at"] is None, "the source's own unknown date was not invented"
    cards = client.get("/api/latest").json()["items"]
    assert [c["published_at"] for c in cards if c["id"] == art] == [None]
    # freshness is *absent*, not zero: an unknown date must not be scored as if it were worthless
    dims = scalar("SELECT dimensions FROM article_scores WHERE revision_id = ("
                  "SELECT current_revision_id FROM articles WHERE id = %s)", art)
    assert dims["freshness"] is None


def test_ac03_truncated_page_summary_is_not_claimed_as_full_text(pipe, client):
    """AC-03/ING-06: a stub page plus a longer feed excerpt yields feed_excerpt/partial input_scope."""
    pipe.source("ac03_stub", items=[{"slug": "roadmap", "title": ROADMAP_TITLE,
                                     "paragraphs": ROADMAP_BODY, "date": None,
                                     "summary": ROADMAP_SUMMARY}])
    pipe.drain()
    art = scalar("SELECT id FROM articles")
    scope = scalar("SELECT extraction_scope FROM article_revisions")
    assert scope == "feed_excerpt", f"expected the longer feed excerpt to win, got {scope}"

    # D-036 / D-038: a teaser we could not read in full is never translated and never published
    assert client.get(f"/api/articles/{art}").status_code == 404
    assert scalar("SELECT status FROM articles WHERE id = %s", art) == "skipped"
    assert scalar("SELECT count(*) FROM translation_versions") == 0


def test_ac03_corrected_page_supersedes_the_old_summary_and_reaches_the_public_doc(pipe, web, client):
    """AC-03/PROV-04: changed page text → new revision; derived artifacts are superseded, doc shows the new one."""
    pipe.source("ac03_fix", items=[{"slug": "notes", "title": NOTES_TITLE, "paragraphs": NOTES_PARAS,
                                    "date": rfc822(datetime.now(UTC) - timedelta(hours=3))}])
    pipe.drain()
    art = scalar("SELECT id FROM articles")
    rev1 = scalar("SELECT current_revision_id FROM articles")
    old = client.get(f"/api/articles/{art}").json()
    old_summary = scalar("SELECT id FROM summary_versions WHERE revision_id = %s", rev1)
    assert scalar("SELECT status FROM summary_versions WHERE id = %s", old_summary) in ("passed", "passed_minor")

    # the source corrects its own story
    fixed = [
        "一家示例创业公司更正了此前的日志：数据清洗只针对网页重复，并没有覆盖合成数据。" * 3,
        "更正说明写道，先前的表述夸大了效果，团队补充了清洗前后的统计口径。" * 3,
        "日志新增了一节，说明他们准备在下个月补做能力评测。" * 3,
    ]
    web.article("/ac03_fix/notes.html", NOTES_TITLE, fixed)
    repoll(pipe, "ac03_fix")
    assert scalar("SELECT count(*) FROM article_revisions") == 1, "a re-poll alone must not re-extract"

    admin(client)
    r = client.post(f"/api/admin/articles/{art}/reprocess", json={"stage": "extract",
                                                                  "reason": "AC-03 source correction"})
    assert r.status_code == 200, r.text
    pipe.drain()

    assert scalar("SELECT count(*) FROM article_revisions") == 2
    rev2 = scalar("SELECT current_revision_id FROM articles")
    assert rev2 != rev1
    assert scalar("SELECT status FROM summary_versions WHERE id = %s", old_summary) == "superseded"
    new_summary = scalar("SELECT id FROM summary_versions WHERE revision_id = %s", rev2)
    assert new_summary != old_summary

    doc = client.get(f"/api/articles/{art}").json()
    assert doc["provenance"]["summary"]["version"] == 1, "version counting restarts per revision"
    assert scalar("SELECT summary_id FROM publication_snapshots WHERE id = (SELECT current_snapshot_id"
                  " FROM articles WHERE id = %s)", art) == new_summary, "the public doc shows the new summary only"
    assert doc["tldr"] != old["tldr"], "the corrected text changed the summary"
    old_texts = {c["text"] for c in old["tldr"]["claims"]}
    assert old_texts and not (old_texts & {c["text"] for c in doc["tldr"]["claims"]}), \
        "no bullet of the superseded summary is displayed"
    snap = rows("SELECT id, summary_id, supersedes FROM publication_snapshots WHERE article_id = %s"
                " ORDER BY published_at", art)
    assert len(snap) == 2 and snap[1]["supersedes"] == snap[0]["id"], "one public doc, cleanly superseded"
    assert scalar("SELECT current_snapshot_id FROM articles WHERE id = %s", art) == snap[1]["id"]
    assert len(client.get("/api/latest").json()["items"]) == 1, "one article, one card"


# ─────────────────────────────── AC-04 ───────────────────────────────


def test_ac04_interview_keeps_arguments_attributed_and_shows_in_voices(pipe, fake, client):
    """AC-04/OPN-01..03: an interview with two speakers survives with speakers, caveats, and no false endorsement."""
    script_screen(fake, {INTERVIEW_TITLE: {"forms": ["interview", "opinion"], "section": "voices",
                                           "has_stance": True, "relevant": True, "spam": False,
                                           "depth": 0.7, "originality": 0.7, "relevance": 0.8,
                                           "cross_cultural": 0.7, "evidence": 0.6,
                                           "title_en": "Sample interview: two stances on open weights"}})
    script_summary(fake, {INTERVIEW_TITLE: {
        "title_en": "Sample interview: two stances on open weights",
        "input_scope": "full_text",
        "tldr": [
            {"text": "Chen argues memory bandwidth, not raw compute, now bottlenecks long-context "
                     "inference (sample).", "claim_type": "attributed_opinion", "speaker": "陈默",
             "segment_ids": ["s3"]},
            {"text": "Li says record-setting benchmark runs rarely explain how the data was cleaned "
                     "(sample).", "claim_type": "attributed_opinion", "speaker": "李然",
             "segment_ids": ["s4"]},
            {"text": "Both refuse unconditional weight release; they dispute the sequencing of "
                     "evaluation (sample).", "claim_type": "author_claim", "speaker": None,
             "segment_ids": ["s5"]},
        ],
        "thesis": "The interview contrasts two positions on releasing model weights (sample).",
        "caveats": ["Both speakers limit their claims to the sample deployments discussed (sample)."],
    }})
    pipe.source("ac04_show", items=[{"slug": "interview", "title": INTERVIEW_TITLE,
                                     "paragraphs": INTERVIEW_PARAS,
                                     "date": rfc822(datetime.now(UTC) - timedelta(hours=2))}])
    pipe.drain()

    art = article_id_for(client, INTERVIEW_TITLE)
    assert art in ids_in(client, "/api/voices"), "interview/opinion forms must reach the voices list"
    doc = client.get(f"/api/articles/{art}").json()
    assert "interview" in doc["forms"] and "opinion" in doc["forms"] and doc["section"] == "voices"

    claims = doc["tldr"]["claims"]
    attributed = [c for c in claims if c["claim_type"] == "attributed_opinion"]
    assert len(attributed) == 2 and all(c["speaker"] for c in attributed)
    assert {c["speaker"] for c in attributed} == {"陈默", "李然"}, "each argument keeps its own speaker (OPN-02)"
    assert all("王青" != c["speaker"] for c in claims), "the interviewer is never quoted as endorsing (OPN-03)"
    assert doc["tldr"]["caveats"] == [], "D-034: caveats are never shown, so the public doc drops them"
    assert doc["provenance"]["summary"]["review"]["independent"] is True
    segs = {r["id"] for r in rows("SELECT id FROM source_segments WHERE revision_id = ("
                                 "SELECT current_revision_id FROM articles WHERE id = %s)", art)}
    for claim in claims:
        assert claim["segment_ids"], "every bullet keeps its evidence"
        assert set(claim["segment_ids"]) <= segs, f"evidence must be real segments: {claim['segment_ids']}"


# ─────────────────────────────── AC-05 ───────────────────────────────


def test_ac05_rubric_selects_the_deep_essay_and_keeps_both_viewpoints(pipe, fake, client):
    """AC-05/RNK-01..02: substance wins over recency, spam is filtered out, viewpoints are not scored."""
    now = datetime.now(UTC)
    pipe.source("ac05_journal", items=[{"slug": "essay", "title": ESSAY_TITLE, "paragraphs": ESSAY_PARAS,
                                        "date": rfc822(now - timedelta(days=5))}])
    pipe.source("ac05_press", items=[{"slug": "promo", "title": SPAM_TITLE, "paragraphs": SPAM_PARAS,
                                      "date": rfc822(now - timedelta(minutes=30))}])
    pipe.source("ac05_opinions", items=[
        {"slug": "open", "title": OPINION_A_TITLE, "paragraphs": OPINION_A_PARAS,
         "date": rfc822(now - timedelta(hours=1))},
        {"slug": "eval-first", "title": OPINION_B_TITLE, "paragraphs": OPINION_B_PARAS,
         "date": rfc822(now - timedelta(hours=1))},
    ])
    script_screen(fake, {
        ESSAY_TITLE: {"title_en": "Sample essay: the inference stack through a compiler lens",
                      "forms": ["research"], "section": "models_research",
                      "depth": 0.9, "originality": 0.9, "relevance": 0.7, "cross_cultural": 0.8,
                      "evidence": 0.9},
        SPAM_TITLE: {"title_en": "Sample promo: coupon giveaway", "forms": ["release"],
                     "section": "industry_society", "spam": True, "relevant": False,
                     "depth": 0.95, "originality": 0.95, "relevance": 0.95, "cross_cultural": 0.95,
                     "evidence": 0.95},
        OPINION_A_TITLE: {"title_en": "Sample opinion: weights should default to open",
                          "forms": ["opinion"], "section": "voices", "has_stance": True,
                          "depth": 0.7, "originality": 0.7, "relevance": 0.7, "cross_cultural": 0.7,
                          "evidence": 0.7},
        OPINION_B_TITLE: {"title_en": "Sample opinion: evaluate before releasing",
                          "forms": ["opinion"], "section": "voices", "has_stance": True,
                          "depth": 0.7, "originality": 0.7, "relevance": 0.7, "cross_cultural": 0.7,
                          "evidence": 0.7},
    })
    # the sample summary generator has no per-article headline, so cards would all read
    # "Sample: Sample article"; script one to keep the ranked list identifiable.
    script_summary(fake, {
        ESSAY_TITLE: {"title_en": "Sample essay: the inference stack through a compiler lens"},
        OPINION_A_TITLE: {"title_en": "Sample opinion: weights should default to open"},
        OPINION_B_TITLE: {"title_en": "Sample opinion: evaluate before releasing"},
    })
    pipe.drain()

    spam = scalar("SELECT id FROM articles WHERE original_title = %s", SPAM_TITLE)
    assert scalar("SELECT status FROM articles WHERE id = %s", spam) == "skipped", "spam never enriches (RNK-02)"
    assert scalar("SELECT count(*) FROM summary_versions sv JOIN article_revisions r"
                  " ON r.id = sv.revision_id WHERE r.article_id = %s", spam) == 0
    public = all_public_ids(client)
    assert spam not in public, "release spam is absent from every public list (ED-04)"
    assert spam not in ids_in(client, "/api/search", {"q": "示例推广"}), "spam is not searchable either"

    essay = scalar("SELECT id FROM articles WHERE original_title = %s", ESSAY_TITLE)
    ranked = ids_in(client, "/api/ranked")
    assert essay in ranked, "the older deep essay ranks on substance, not recency (AC-05)"
    assert ranked[0] == essay, "a deep essay outranks a fresher but uniformly-scored opinion"
    dims = scalar("SELECT dimensions FROM article_scores WHERE revision_id = ("
                  "SELECT current_revision_id FROM articles WHERE id = %s)", essay)
    assert dims["freshness"] is not None and dims["freshness"] < 1.0

    a = scalar("SELECT id FROM articles WHERE original_title = %s", OPINION_A_TITLE)
    b = scalar("SELECT id FROM articles WHERE original_title = %s", OPINION_B_TITLE)
    assert {a, b} <= set(ranked), "both viewpoints rank; agreement with either earns nothing (RNK-01)"
    scores = {art: scalar("SELECT score FROM article_scores WHERE revision_id = ("
                          "SELECT current_revision_id FROM articles WHERE id = %s)", art) for art in (a, b)}
    assert scores[a] == scores[b], f"identical rubric answers must give identical scores: {scores}"
    cards = {c["id"]: c for c in client.get("/api/ranked").json()["items"]}
    assert cards[a]["score"] == scores[a] and cards[a]["section"] == "voices"
    assert cards[a]["title_en"] != cards[b]["title_en"]
    # recency labelling stays honest: the newest item leads the recency-ordered list, the essay does not
    latest = ids_in(client, "/api/latest")
    assert latest[0] in {a, b} and latest[-1] == essay

    assert scalar("SELECT count(*) FROM article_relations") == 0, \
        "distinct essays in one debate are never merged as copies (ING-04)"


# ─────────────────────────────── AC-09 ───────────────────────────────


def test_ac09_lab_record_claim_stays_a_claim_and_is_only_reviewed_not_fact_checked(pipe, fake, client):
    """AC-09/ED-02, SUM-01: a lab's own benchmark claim keeps its attribution; provenance says review, never fact-check."""
    script_screen(fake, {LAB_TITLE: {"title_en": "Sample lab says it set a benchmark record",
                                     "forms": ["announcement", "research"], "section": "models_research",
                                     "source_relationship": "institutional", "has_stance": False,
                                     "depth": 0.6, "originality": 0.6, "relevance": 0.8,
                                     "cross_cultural": 0.6, "evidence": 0.7}})
    script_summary(fake, {LAB_TITLE: {
        "title_en": "Sample lab says it set a benchmark record",
        "input_scope": "full_text",
        "tldr": [
            {"text": "The lab says its new model set a public record on a sample benchmark and "
                     "lists the score (sample).", "claim_type": "research_claim", "speaker": "示例实验室",
             "segment_ids": ["s2"]},
            {"text": "The lab also announced plans to publish its evaluation scripts next quarter, "
                     "with no external audit yet (sample).", "claim_type": "announcement",
             "speaker": "示例实验室", "segment_ids": ["s3"]},
            {"text": "Researchers quoted in the post say the sampling settings were not shown, so the "
                     "result is not yet checkable (sample).", "claim_type": "attributed_opinion",
             "speaker": "几位研究者", "segment_ids": ["s4"]},
        ],
        "thesis": None,
        "caveats": ["No raw outputs or sampling settings were shown (sample)."],
        "event_candidates": [{"kind": "paper", "subject": "示例实验室 sample benchmark record",
                              "event_date": None, "modality": "announced", "segment_ids": ["s2"]}],
    }})
    pipe.source("ac09_lab", source_type="lab", rights_mode="full",
                rights_basis="owned_fixture", items=[{"slug": "record", "title": LAB_TITLE,
                                                      "paragraphs": LAB_PARAS,
                                                      "date": rfc822(datetime.now(UTC) - timedelta(hours=4))}])
    pipe.drain()

    art = article_id_for(client, LAB_TITLE)
    doc = client.get(f"/api/articles/{art}").json()
    claims = doc["tldr"]["claims"]
    assert [c["claim_type"] for c in claims] == ["research_claim", "announcement", "attributed_opinion"], \
        "the API must preserve claim types rather than flattening them to fact"
    assert {c["speaker"] for c in claims[:2]} == {"示例实验室"}, "the lab stays the source of its own claim"
    assert doc["tldr"]["caveats"] == []  # D-034: kept in summary_versions, not in the public doc

    blob = json.dumps(doc, ensure_ascii=False).lower()
    overclaims = ("fact-check", "fact check", "factchecked", "verified as accurate",
                  "independently confirmed", "proven correct")
    for wording in overclaims:
        assert wording not in blob, f"public provenance overclaims: {wording!r}"
    prov = doc["provenance"]
    assert prov["summary"]["review"]["result"] in ("passed", "passed_minor")
    assert prov["summary"]["review"]["independent"] is True
    assert prov["translation"] is not None and prov["translation"]["review"] is not None, \
        "what we can claim is a passed fidelity review of the translation"
    assert prov["translation"]["review"]["result"] in ("passed", "passed_minor")
    assert doc["source"]["source_type"] == "lab"


# ─────────────────────────────── AC-10 ───────────────────────────────


def test_ac10_summary_without_evidence_never_reaches_the_public_until_it_passes(pipe, fake, client):
    """AC-10/SUM-02,03,05: an unsupported bullet blocked by review is not public and not trend evidence."""
    script_screen(fake, {EVAL_TITLE: {"title_en": "Sample tool: run evaluations locally",
                                      "forms": ["engineering_blog"], "section": "open_source",
                                      "depth": 0.7, "originality": 0.7, "relevance": 0.8,
                                      "cross_cultural": 0.7, "evidence": 0.7}})
    fake.script["StructuredSummary"] = [
        # version 1: one supported bullet and one citing a segment that does not exist
        {"title_en": "Sample tool: run evaluations locally", "input_scope": "full_text",
         "tldr": [
             {"text": "The tool keeps configs, question sets and reports in a local directory "
                      "(sample).", "claim_type": "reported_fact", "segment_ids": ["s2"]},
             {"text": "The author's team also trained a frontier model on a hundred billion tokens.",
              "claim_type": "research_claim", "segment_ids": ["s777"]},
         ],
         "caveats": []},
    ]
    fake.script["ReviewOutput"] = [{
        "result": "issues", "covered_segment_ids": ["s1", "s2", "s3", "s4"],
        "findings": [{"severity": "major", "category": "unsupported",
                      "segment_ids": ["s2"], "translation_segment_ids": [],
                      "explanation": "The second bullet states a training scale absent from the text.",
                      "suggestion": "Drop the unsupported bullet."}],
    }]
    pipe.source("ac10_tool", items=[{"slug": "eval", "title": EVAL_TITLE, "paragraphs": EVAL_PARAS,
                                     "date": rfc822(datetime.now(UTC) - timedelta(hours=5))}])

    with _only("poll_source", "extract", "screen"):
        pipe.drain()
    with _only("summarize"):
        pipe.drain(tick=False)
    with _only("review_summary"):
        pipe.drain(tick=False)
    art = article_id_for(client, EVAL_TITLE)
    rev = scalar("SELECT current_revision_id FROM articles WHERE id = %s", art)
    bad = scalar("SELECT id FROM summary_versions WHERE revision_id = %s ORDER BY version LIMIT 1", rev)
    assert scalar("SELECT status FROM summary_versions WHERE id = %s", bad) == "issues"
    assert scalar("SELECT data FROM summary_versions WHERE id = %s", bad)["tldr"][1]["unsupported"] is True, \
        "the bullet with no valid segment is flagged, not stored as supported (SUM-02)"
    assert scalar("SELECT result FROM review_versions WHERE target_type = 'summary' AND target_id = %s",
                  bad) == "issues"
    assert scalar("SELECT findings[0]['severity'] FROM review_versions WHERE target_id = %s", bad) == "major"
    assert scalar("SELECT summary_id FROM publication_snapshots WHERE article_id = %s", art) is None
    assert scalar("SELECT count(*) FROM publication_snapshots WHERE article_id = %s", art) == 0
    assert client.get(f"/api/articles/{art}").status_code == 404
    assert art not in all_public_ids(client), "a blocked summary version must not go public (SUM-05)"

    with _only("trends"):
        pipe.drain(tick=False)
    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'summarize' AND state = 'queued'") == 1, \
        "the capped retry stays queued while nothing is public"
    assert scalar("SELECT count(*) FROM cluster_memberships WHERE article_id = %s", art) == 0, \
        "a blocked item is not trend evidence (AC-10)"
    assert art not in {a["id"] for item in client.get("/api/trends").json()["items"]
                       for a in item["articles"]}

    # the review loop's retry then writes an honest version, which does pass review
    pipe.drain()
    assert scalar("SELECT count(*) FROM publication_snapshots WHERE summary_id = %s", bad) == 0, \
        "the blocked version never became a public document (SUM-05)"
    good = scalar("SELECT id FROM summary_versions WHERE revision_id = %s ORDER BY version DESC LIMIT 1", rev)
    assert good != bad and scalar("SELECT status FROM summary_versions WHERE id = %s", good) in (
        "passed", "passed_minor")
    assert scalar("SELECT version FROM summary_versions WHERE id = %s", good) == 2
    assert scalar("SELECT supersedes FROM summary_versions WHERE id = %s", good) == bad, \
        "the retry is the next version of the same revision"
    assert art in ids_in(client, "/api/latest"), "the later passing version is what becomes public"
    doc = client.get(f"/api/articles/{art}").json()
    assert scalar("SELECT summary_id FROM publication_snapshots WHERE id = (SELECT current_snapshot_id"
                  " FROM articles WHERE id = %s)", art) == good
    assert not any("hundred billion" in c["text"] for c in doc["tldr"]["claims"]), \
        "the unsupported bullet never resurfaces in the public doc"


# ─────────────────────────────── AC-23 ───────────────────────────────


def test_ac23_expired_lease_is_reaped_and_retried_without_duplicate_artifacts(pipe, client):
    """AC-23/PIPE-01,02,03,06: a stalled lease is reclaimed; the late worker cannot double-complete."""
    pipe.source("ac23_crash", items=[{"slug": "eval", "title": EVAL_TITLE, "paragraphs": EVAL_PARAS,
                                       "date": rfc822(datetime.now(UTC) - timedelta(hours=2))}])
    with _only("poll_source", "extract", "screen"):
        pipe.drain()
    art = scalar("SELECT id FROM articles")
    rev = scalar("SELECT current_revision_id FROM articles")
    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'summarize' AND state = 'queued'") == 1

    stalled = queue.claim("ghost-worker", kinds=["summarize"], limits={}, lease_s=1)
    assert stalled is not None and stalled.kind == "summarize"
    assert queue.heartbeat(stalled.id, "ghost-worker", 1) is True
    time.sleep(1.3)

    out = pipe.drain()  # the tick inside drain() reaps the expired lease first
    assert out["by_state"].get("running", 0) == 0
    assert scalar("SELECT status FROM summary_versions WHERE revision_id = %s", rev) in (
        "passed", "passed_minor")

    job = rows("SELECT state, lease_owner, attempts FROM jobs WHERE id = %s", stalled.id)[0]
    assert job["state"] == "succeeded" and job["lease_owner"] is None and job["attempts"] == 2
    attempts = rows("SELECT attempt, worker, outcome FROM job_attempts WHERE job_id = %s ORDER BY attempt",
                    stalled.id)
    assert [a["outcome"] for a in attempts] == ["lease_expired", "succeeded"], attempts
    assert attempts[0]["worker"] == "ghost-worker" and attempts[1]["worker"] != "ghost-worker"

    # the crashed worker wakes up late: it no longer owns anything
    assert queue.heartbeat(stalled.id, "ghost-worker", 60) is False
    assert queue.complete(stalled.id, "ghost-worker", {"late": True}) is False
    assert queue.fail(stalled.id, "ghost-worker", "late failure", "transient") is False
    assert scalar("SELECT state FROM jobs WHERE id = %s", stalled.id) == "succeeded"

    assert scalar("SELECT count(*) FROM summary_versions WHERE revision_id = %s", rev) == 1
    assert scalar("SELECT count(*) FROM publication_snapshots WHERE article_id = %s", art) == 1
    assert scalar("SELECT count(*) FROM processing_runs WHERE stage = 'summarize' AND article_id = %s",
                  art) == 1
    assert ids_in(client, "/api/latest").count(art) == 1, "the item is not published twice"
    assert scalar("SELECT status FROM articles WHERE id = %s", art) == "published"
