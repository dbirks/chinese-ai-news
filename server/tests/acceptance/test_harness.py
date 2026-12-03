"""Smoke test for the acceptance harness itself."""
from datetime import UTC, datetime, timedelta

from .conftest import rfc822, scalar

PARAS = [
    "示例实验室的工程师认为，长上下文推理的瓶颈正在从算力转向显存带宽。" * 2,
    "作者在文中说明，这只是基于示例集群的初步测量，并不意味着结论适用于所有模型。" * 2,
    "文章还提到，团队把注意力内核开源，但服务权重仍然保留在内部。" * 2,
]
PARAS_B = [
    "另一位示例开发者写道，独立开发者在出海时最难的不是技术，而是支付和合规。" * 2,
    "他认为国内的价格战让很多小团队转向海外市场，但也承认这条路并不轻松。" * 2,
    "文末列出了几个示例工具，并提醒读者这些数字来自个人经验。" * 2,
]


def test_harness_publishes_articles(pipe, client):
    now = datetime.now(UTC)
    pipe.source("acc_blog", items=[
        {"slug": "a1", "title": "示例：长上下文推理的瓶颈", "paragraphs": PARAS, "date": rfc822(now - timedelta(hours=3))},
        {"slug": "a2", "title": "示例：开源内核与内部权重", "paragraphs": PARAS_B, "date": rfc822(now - timedelta(hours=5))},
    ])
    out = pipe.drain()
    assert out["by_state"].get("dead", 0) == 0, out
    assert scalar("SELECT count(*) FROM articles WHERE status = 'published'") == 2
    latest = client.get("/api/latest").json()
    assert len(latest["items"]) == 2
    art = client.get(f"/api/articles/{latest['items'][0]['id']}").json()
    assert art["mode"] == "full" and art["reading"]["segments"]  # D-038: complete articles only
    assert art["provenance"]["summary"]["run"]["requested_model"]
