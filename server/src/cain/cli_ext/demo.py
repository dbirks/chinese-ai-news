"""`cain demo seed`: fill an EMPTY database with obviously synthetic demo content (for e2e tests and screenshots).

It serves a small generated mini-site (three "(sample)" sources) from a local HTTP server inside this process, then
runs the real pipeline against it with the deterministic fake model provider until the queue is idle. Two sources have
full rights (`demo_lab` as an owned fixture, `demo_notes` on the owner's private-tailnet basis per ADR 0005) and publish;
the third (`demo_limited`, summary_only) can never clear the completeness gate, so its text stays stored-but-unpublished
for the rights e2e spec. It refuses to run against a database that has non-demo sources, so demo content can never mix
with live data.
"""
from __future__ import annotations

import http.server
import json
import random
import threading
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from xml.sax.saxutils import escape

import typer

DEMO_PREFIX = "demo_"

_TOPICS = [
    ("示例：长上下文推理的瓶颈从算力转向显存带宽", [
        "示例实验室的工程师认为，长上下文推理的瓶颈正在从算力转向显存带宽，团队为此重写了注意力内核。",
        "作者强调，这并不意味着模型已经超过了所有竞争对手，测量只来自一个示例集群。",
        "文中提到 VRAM 占用下降了约三成，但批处理延迟仍然受限于调度策略。",
    ]),
    ("示例：开源内核与内部权重之间的取舍", [
        "示例团队把注意力内核开源，但服务权重仍然保留在内部，这在社区里引发了讨论。",
        "有开发者认为开源有助于研究，但也承认存在被滥用的风险。",
        "作者提醒读者，这里的开源只指代码，不包括训练数据和模型权重。",
    ]),
    ("示例：独立开发者出海的第一年", [
        "一位示例独立开发者回顾了出海第一年的经历，他说最难的不是技术而是支付和合规。",
        "他认为国内的价格战和内卷让很多小团队转向海外市场，但这条路并不轻松。",
        "文末他列出了几个自己常用的示例工具，并说明这些数字只来自个人经验。",
    ]),
    ("示例访谈：数据标注员谈工作节奏与 996", [
        "在这篇示例访谈中，一位数据标注员描述了接近 996 的工作节奏和按件计酬的压力。",
        "受访者表示，大厂外包项目的质检标准经常变化，返工没有额外报酬。",
        "采访者追问是否考虑躺平，受访者说她更希望行业建立透明的最低单价。",
    ]),
    ("示例评论：评测榜单为什么越来越不可信", [
        "作者认为刷榜已经让很多公开评测失去参考价值，因为模型会专门针对榜单调参。",
        "他建议读者关注长期使用中的幻觉率和真实任务表现，而不是一次性分数。",
        "文章也承认，完全私有的评测同样难以复现，这是一个没有简单答案的问题。",
    ]),
    ("示例：端侧智能体在手机上的三个限制", [
        "示例研究小组测试了几种端侧智能体方案，发现内存、功耗和上下文长度是主要限制。",
        "他们报告说，在示例手机上运行十亿参数以下的模型时，响应时间可以接受。",
        "研究者说明，这些结论只适用于他们的测试设备，不能推广到所有硬件。",
    ]),
    ("示例：国产芯片适配笔记", [
        "这篇示例笔记记录了把推理服务迁移到国产芯片上的过程，作者说最费时间的是算子适配。",
        "他认为生态成熟度比峰值算力更重要，并列出了几个仍需手工处理的问题。",
        "作者特别说明，文中性能数字来自示例环境，读者不应直接用于采购决策。",
    ]),
    ("示例：小团队如何做低成本的模型微调", [
        "示例团队分享了用少量数据做微调的经验，他们认为数据质量比数量更关键。",
        "文章比较了几种蒸馏和微调方案在示例任务上的成本，并给出了失败案例。",
        "作者提醒，这些经验来自一个示例项目，换一个领域结果可能完全不同。",
    ]),
    # D-034: a trend needs two sources and three articles. These three sample pieces (split across both
    # publishable demo sources by the alternating assignment below) open with the same sample
    # announcement, so the demo corpus carries one honest multi-source theme for the trends rail.
    ("示例：共享评测集的首周反馈", [
        "示例评测联盟发布：共享中文长文本评测集已经开放下载，首周有多家示例团队提交了结果。",
        "作者认为共享评测集能减少各家自建榜单的重复劳动，但样本规模仍然偏小。",
        "文章列出了几个示例团队的初步分数，并说明这些数字只用于演示。",
    ]),
    ("示例：实验室如何使用共享评测集", [
        "示例评测联盟发布：共享中文长文本评测集已经开放下载，示例实验室当天就跑完了全部任务。",
        "实验室工程师说，长文本任务暴露了检索和摘要两类模型的不同弱点。",
        "他们计划把内部评测逐步迁移到这套示例评测集上。",
    ]),
    ("示例：独立开发者眼中的共享评测集", [
        "示例评测联盟发布：共享中文长文本评测集已经开放下载，一位示例独立开发者第一时间做了复现。",
        "他认为评测集的许可写得清楚，小团队也能放心使用。",
        "文末他提醒，评测分数只是参考，真实任务仍需自己测试。",
    ]),
]


# Articles for the third, rights-limited demo source. Under ADR 0005 an item is only published when
# its full translation and summary have passed review, so a summary_only source can never satisfy the
# gate: these two articles keep their stored original text in the database and never appear anywhere
# publicly. Their text is deliberately unique in the corpus so `e2e/tests/rights.spec.ts` can prove
# none of it reaches a page or an /api response.
_LIMITED_TOPICS = [
    ("示例：区域算力调度的试点报告", [
        "示例通讯注意到，某地试点了跨区域算力调度，把夜间空闲的示例集群借给白天的推理任务。",
        "报告作者把这套机制称为“示例调度”，并强调试点只有三家单位参与，数据不能外推。",
        "文中没有出现真实公司或人名，全部角色都是示例角色。",
    ]),
    ("示例：中文语料授权的小范围调查", [
        "这份示例调查访问了五位示例受访者，询问他们如何看待中文语料的授权方式。",
        "多数受访者表示，示例方案至少让授权条件写得更清楚了一些。",
        "调查结尾声明：以上回答只用于端到端测试，不代表任何真实观点。",
    ]),
]


def _rfc822(dt: datetime) -> str:
    return format_datetime(dt.astimezone(UTC), usegmt=True)


def _site(base_hours_ago: int = 1) -> tuple[dict[str, bytes], list[dict]]:
    """Return (path → body) routes and the demo source rows (feed URLs filled in later)."""
    now = datetime.now(UTC)
    routes: dict[str, bytes] = {"/robots.txt": b"User-agent: *\nAllow: /\n"}
    # ADR 0005: both publishable demo sources carry full rights (owned fixture / the owner's private
    # tailnet basis), because anything below `full` can never clear the completeness gate. The third
    # source stays summary_only on purpose: it is the corpus used to test that rule.
    sources = [
        {"id": "demo_notes", "name": "Demo Engineer Notes (sample)", "name_zh": "示例工程笔记",
         "rights_mode": "full", "rights_basis": "owner_private_tailnet", "source_type": "independent_blog",
         "section_hint": "open_source", "topics": _TOPICS[0::2]},
        {"id": "demo_lab", "name": "Demo Lab Journal (sample)", "name_zh": "示例实验室期刊",
         "rights_mode": "full", "rights_basis": "owned_fixture", "source_type": "lab",
         "section_hint": "models_research", "topics": _TOPICS[1::2]},
        {"id": "demo_limited", "name": "Demo Limited Wire (sample)", "name_zh": "示例受限通讯",
         "rights_mode": "summary_only", "rights_basis": "public_feed_summary", "source_type": "journalism",
         "section_hint": "industry_society", "topics": _LIMITED_TOPICS},
    ]
    for s in sources:
        items = []
        for i, (title, paras) in enumerate(s["topics"]):
            path = f"/{s['id']}/post-{i + 1}.html"
            ps = "\n".join(f"<p>{escape(p)}</p>" for p in paras)
            routes[path] = (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{escape(title)}'
                            f'</title></head><body>\n<article>\n<h1>{escape(title)}</h1>\n'
                            f'<p class="byline">作者：示例作者{i + 1}</p>\n{ps}\n</article>\n</body></html>').encode()
            items.append((title, path, now - timedelta(hours=base_hours_ago + 5 * i)))
        s["items"] = items
    return routes, sources


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _handler(routes: dict[str, bytes]):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = routes.get(self.path.split("?", 1)[0])
            if body is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            ctype = ("application/rss+xml" if self.path.endswith(".xml")
                     else "text/plain" if self.path.endswith(".txt") else "text/html")
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return H


def seed(port: int = 0, max_jobs: int = 3000) -> dict:
    from cain import db
    from cain.config import settings
    from cain.db import Jsonb
    from cain.jobs import queue, runner, scheduler
    from cain.pipeline import registry

    if settings().llm_provider != "fake":
        raise typer.BadParameter("cain demo seed requires CAIN_LLM_PROVIDER=fake (demo content must never use real models)")
    with db.conn() as c:
        live = c.execute("SELECT count(*) AS n FROM sources WHERE id NOT LIKE %s", (DEMO_PREFIX + "%",)).fetchone()["n"]
    if live:
        raise typer.BadParameter(f"refusing to seed demo content: the database has {live} non-demo source(s)")

    routes, sources = _site()
    httpd = None
    for _ in range(50):
        try:
            httpd = _Server(("127.0.0.1", port or random.randint(9720, 9739)), _handler(routes))
            break
        except OSError:
            if port:
                raise
    if httpd is None:
        raise RuntimeError("no free port for the demo site")
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    for s in sources:
        feed_items = "".join(
            f"<item><title>{escape(t)}</title><link>{base}{p}</link><pubDate>{_rfc822(d)}</pubDate></item>"
            for t, p, d in s["items"])
        routes[f"/{s['id']}/feed.xml"] = (
            f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{escape(s["name"])}</title>'
            f'<link>{base}/{s["id"]}/</link>{feed_items}</channel></rss>').encode()
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    settings().fetch_allow_private = True  # this process only: the demo site is on localhost
    try:
        with db.conn() as c:
            for s in sources:
                c.execute(
                    "INSERT INTO sources (id, name, name_zh, homepage, source_type, section_hint, adapter, adapter_config,"
                    " enabled, poll_interval_s, priority, rights_mode, rights_basis, max_excerpt_chars, attribution,"
                    " terms_notes, next_due_at) VALUES (%s,%s,%s,%s,%s,%s,'rss',%s,true,86400,50,%s,%s,0,%s,%s,now())"
                    " ON CONFLICT (id) DO NOTHING",
                    (s["id"], s["name"], s["name_zh"], f"{base}/{s['id']}/", s["source_type"], s["section_hint"],
                     Jsonb({"feed_url": f"{base}/{s['id']}/feed.xml"}), s["rights_mode"], s["rights_basis"],
                     "Synthetic demo content", "Demo source generated by `cain demo seed`; not real content."),
                )
        registry.load_all()
        from cain.providers import fake_generators

        fake_generators.install()
        scheduler.tick()
        ran = 0
        while ran < max_jobs and runner.run_one("demo-seed", limits={}, lease_s=600):
            ran += 1
        stats = queue.stats()
        with db.conn() as c:
            published = c.execute("SELECT count(*) AS n FROM articles WHERE status = 'published'").fetchone()["n"]
        return {"jobs_run": ran, "published": published, "site": base, "queue": stats["by_state"]}
    finally:
        httpd.shutdown()
        httpd.server_close()


def register(app: typer.Typer) -> None:
    demo = typer.Typer(help="Synthetic demo content (fake models, local mini-site). Never for live databases.")

    @demo.command("seed")
    def seed_cmd(port: int = typer.Option(0, "--port", help="0 = random free port 9720-9739"),
                 as_json: bool = typer.Option(False, "--json")) -> None:
        """Seed an empty database with obviously synthetic demo articles."""
        out = seed(port=port)
        typer.echo(json.dumps(out, ensure_ascii=False, indent=2) if as_json else
                   f"demo: published {out['published']} articles ({out['jobs_run']} jobs)")

    app.add_typer(demo, name="demo")
