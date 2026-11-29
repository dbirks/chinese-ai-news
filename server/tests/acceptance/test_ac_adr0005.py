"""AC-20 / AC-06 / AC-08 re-verified under the live publication policy (ADR 0005, D-022).

Live config: only complete articles publish (full translation + passing independent translation review + passing
summary review). A source without full rights never publishes, and nothing from it may leak anywhere public.
"""
import json
from datetime import UTC, datetime

from .conftest import rfc822, rows, scalar

FULL = [
    "示例实验室的工程师认为，长上下文推理的瓶颈正在从算力转向显存带宽，团队为此重写了注意力内核。",
    "作者强调，这并不意味着模型已经超过了所有竞争对手，测量只来自一个示例集群。",
    "文章还提到，团队把注意力内核开源，但服务权重仍然保留在内部。",
]
LIMITED = [
    "受限来源的示例作者写道，独立开发者在出海时最难的不是技术而是支付和合规问题。",
    "他认为国内的价格战让很多小团队转向海外市场，但也承认这条路并不轻松。",
    "文末他列出了几个自己常用的示例工具，并说明这些数字只来自个人经验。",
]


def _live_policy(monkeypatch):
    from publication_policy import set_publication

    set_publication(monkeypatch, require_full_translation=True, require_summary=True)


def test_adr0005_only_complete_full_rights_articles_publish_and_nothing_else_leaks(pipe, client, monkeypatch):
    """AC-20 (ADR 0005): a summary_only source never publishes or leaks; a full source publishes complete articles."""
    _live_policy(monkeypatch)
    now = datetime.now(UTC)
    pipe.source("adr5_full", rights_mode="full", rights_basis="owner_private_tailnet",
                items=[{"slug": "a", "title": "示例：完整翻译的文章", "paragraphs": FULL, "date": rfc822(now)}])
    pipe.source("adr5_limited", rights_mode="summary_only",
                items=[{"slug": "b", "title": "示例：受限来源的文章", "paragraphs": LIMITED, "date": rfc822(now)}])
    pipe.drain()

    ids = {r["source_id"]: r["id"] for r in rows("SELECT id, source_id FROM articles")}
    full = client.get(f"/api/articles/{ids['adr5_full']}")
    assert full.status_code == 200, full.text
    doc = full.json()
    assert doc["mode"] == "full" and doc["reading"]["segments"], "complete article shows the full bilingual text"
    assert all(s["en"] is not None for s in doc["reading"]["segments"] if s["zh"])
    review = doc["provenance"]["translation"]["review"]
    assert review["result"] in ("passed", "passed_minor") and review["independent"] is True
    assert doc["provenance"]["summary"]["review"]["result"] in ("passed", "passed_minor")

    assert client.get(f"/api/articles/{ids['adr5_limited']}").status_code == 404
    for url in ["/api/latest", "/api/home", "/api/voices", "/api/ranked", "/api/trends", "/api/search?q=示例",
                f"/api/articles/{ids['adr5_full']}"]:
        body = client.get(url).text
        for p in LIMITED:
            assert all(p[i:i + 12] not in body for i in range(len(p) - 11)), (url, "summary_only text leaked")
    assert ids["adr5_limited"] not in json.dumps(client.get("/api/latest").json())


def test_adr0005_incomplete_translation_is_never_public(pipe, client, fake, monkeypatch):
    """AC-06/AC-08 (ADR 0005): a translation that fails its independent review keeps the whole article off the site."""
    _live_policy(monkeypatch)
    fake.script["ReviewOutput"] = []  # summary review passes via the generator
    pipe.source("adr5_fail", rights_mode="full", rights_basis="owner_private_tailnet",
                items=[{"slug": "c", "title": "示例：翻译未通过检查", "paragraphs": FULL,
                        "date": rfc822(datetime.now(UTC))}])

    # Every translation review reports a major omission; the summary review (first ReviewOutput) passes.
    from cain.providers import fake_generators  # noqa: F401  (generators installed by the harness)

    original = fake.generators.get("ReviewOutput")

    def review(user, rng):
        out = original(user, rng) if original else {"result": "passed", "covered_segment_ids": [], "findings": []}
        if "TRANSLATION SEGMENTS" in user:
            out = {"result": "issues", "covered_segment_ids": out.get("covered_segment_ids", []),
                   "findings": [{"severity": "major", "category": "omission", "segment_ids": ["s2"],
                                 "translation_segment_ids": [], "explanation": "negation dropped (sample)"}]}
        return out

    fake.generators["ReviewOutput"] = review
    pipe.drain()
    art = scalar("SELECT id FROM articles WHERE source_id = %s", "adr5_fail")
    assert client.get(f"/api/articles/{art}").status_code == 404
    assert art not in json.dumps(client.get("/api/latest").json())
    assert scalar("SELECT count(*) FROM translation_versions t JOIN article_revisions r ON r.id = t.revision_id "
                  "WHERE r.article_id = %s AND t.status = 'issues'", art) >= 1
