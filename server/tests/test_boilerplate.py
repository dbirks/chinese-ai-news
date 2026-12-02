"""Unit tests for the source-page cruft cut at the edges of an article body (D-036).

The rule lives in one shared module (``cain.extract.boilerplate``) so extraction and public
projection cut the same head and tail. These are pure-function tests on obviously synthetic Chinese
text — no database, no network, no model. Synthetic names ("示例作者", "示例公众号") only.
"""
from __future__ import annotations

from cain.extract.boilerplate import (
    is_head_boilerplate,
    is_related_heading,
    is_tail_junk,
    trim_body_segments,
    trim_published_segments,
)
from cain.extract.extract import Segment, extract_article


def segs(*texts: str) -> list[Segment]:
    return [Segment("p", t) for t in texts]


def texts(*texts: str) -> list[str]:
    return list(texts)


# Six real, obviously-synthetic body paragraphs (a "training note" — not real news).
BODY = [
    "正文段落一：这是关于合成模型的训练说明，纯属示例。",
    "正文段落二：这里描述一个虚构的训练流程与评测方式。",
    "正文段落三：示例正文继续，内容明显是合成数据。",
    "正文段落四：虚构的评测结果，仅用于测试。",
    "正文段落五：示例段落，说明该合成文章的结构。",
    "正文段落六：这是正文的最后一段，句号结尾。",
]


def _tail_body(n: int = 9) -> list[str]:
    """A long-enough synthetic body so the last third really starts after these paragraphs."""
    return [f"正文示例段落{i}：虚构内容，仅用于测试。" for i in range(1, n + 1)]


# --- head -------------------------------------------------------------------------------------


def test_head_drops_byline_and_credit_lines():
    for byline in ("编辑 | 示例作者", "作者｜示例作者", "编译 |  示例编译", "來源：示例來源", "图｜示例配图"):
        segments = segs(byline, *BODY)
        assert is_head_boilerplate(byline), byline
        assert [s.text for s in trim_body_segments(segments)] == BODY, byline
    # the separator must follow the label: a paragraph that merely starts with 「文」 stays
    assert not is_head_boilerplate("文章从三个方面说明合成数据的用途。")
    # a byline past the fourth segment is content, not a leading credit line
    segments = segs(*BODY[:4], "编辑 | 示例作者", BODY[4], BODY[5])
    assert [s.text for s in trim_body_segments(segments)] == [
        *BODY[:4], "编辑 | 示例作者", BODY[4], BODY[5]
    ]


def test_head_drops_qbitai_style_dateline():
    for dateline in ("henry发自 凹非寺", "示例作者发自 凹非寺。", "示例发自 凹非寺！"):
        assert is_head_boilerplate(dateline), dateline
        segments = segs(dateline, *BODY)
        assert [s.text for s in trim_body_segments(segments)] == BODY, dateline
    # only a short leading segment can be a dateline
    long_line = "示例正文很长的一段，结尾提到发自 凹非寺，但它是一个完整的段落，不是电头。" * 2
    assert not is_head_boilerplate(long_line)


def test_head_drops_wechat_account_and_repost_attribution():
    for line in (
        "示例科技（公众号：shilizhuanzhuhao）",
        "AI风向标（公众号：ShiliAI）",
        "本文来自微信公众号示例公众号",
        "示例号（shili）原创",
    ):
        assert is_head_boilerplate(line), line
        segments = segs(line, *BODY)
        assert [s.text for s in trim_body_segments(segments)] == BODY, line
    # a long paragraph that merely mentions 公众号: is content
    assert not is_head_boilerplate(
        "示例作者在一篇文章里写道，他的公众号：shili，只是他记录合成训练笔记的地方，"
        "并不是这篇示例正文的来源标注，所以它不该被删掉。"
    )


def test_head_drops_promos_and_site_notes():
    for line in (
        "精選文章直送，點擊立刻訂閱 INSIDE 電子報！",
        "solidot新版网站常见问题，请点击这里查看。",
        "Matrix 首页推荐",
        "文章代表作者个人观点，少数派仅对标题和排版略作修改。",
        "消息",
        "日期",
    ):
        assert is_head_boilerplate(line), line
        segments = segs(line, *BODY)
        assert [s.text for s in trim_body_segments(segments)] == BODY, line
    # a paragraph about newsletters that is not a promo line stays
    assert not is_head_boilerplate("这篇示例正文讨论新闻简报的兴衰，没有要求读者订阅任何东西。")
    assert not is_head_boilerplate("示例结论：消息队列的设计是这段合成正文的主题。")


def test_head_drops_several_leading_cruft_lines_and_stops_at_the_first_real_one():
    segments = segs("示例号（公众号：shili）原创", "编辑 | 示例作者", *BODY)
    assert [s.text for s in trim_body_segments(segments)] == BODY


def test_head_drops_the_headline_repeated_as_the_first_segment():
    title = "示例模型完成合成训练"
    assert is_head_boilerplate(title, first_segment=True, title=title)
    # punctuation and whitespace differences do not matter
    assert is_head_boilerplate(" 示例模型完成合成训练。 ", first_segment=True, title="示例模型完成合成训练")
    segments = segs("示例模型完成合成训练！", *BODY)
    assert [s.text for s in trim_body_segments(segments, title="示例模型完成合成训练")] == BODY
    # without a title to compare against, or as a later segment, it stays
    assert [s.text for s in trim_body_segments(segs("示例模型完成合成训练！", *BODY))] == [
        "示例模型完成合成训练！", *BODY
    ]
    assert not is_head_boilerplate("示例模型完成合成训练", first_segment=False, title="示例模型完成合成训练")
    # a different headline is content
    assert not is_head_boilerplate("示例评测结果公布", first_segment=True, title="示例模型完成合成训练")


def test_head_keeps_a_heading_or_code_segment_that_equals_the_title():
    # The headline as a *heading* is the story's own structure (and the annotate stage anchors glossary
    # terms on it): only a plain paragraph repeating the title is the page title shipped twice.
    assert not is_head_boilerplate("示例模型完成合成训练", kind="h1",
                                   first_segment=True, title="示例模型完成合成训练")
    assert not is_head_boilerplate("示例模型完成合成训练", kind="code",
                                   first_segment=True, title="示例模型完成合成训练")
    segments = [Segment("h1", "示例模型完成合成训练"), Segment("p", BODY[0])]
    assert trim_body_segments(segments, title="示例模型完成合成训练") == segments
    segments_p = [Segment("p", "示例模型完成合成训练"), Segment("p", BODY[0])]
    assert [s.text for s in trim_body_segments(segments_p, title="示例模型完成合成训练")] == [BODY[0]]


# --- tail -------------------------------------------------------------------------------------


def test_tail_cut_at_hot_news_heading_with_dates_after_it():
    # 6 real paragraphs, then the sidebar heading in the last third, then date-only lines.
    segments = segs(*BODY, "熱門新聞", "2026-11-30", "2026-11-28")
    assert len(segments) == 9

    result = trim_body_segments(segments)

    assert [s.text for s in result] == BODY  # cut exactly at the heading
    assert "熱門新聞" not in [s.text for s in result]
    assert not any(s.text in ("2026-11-30", "2026-11-28") for s in result)
    # the input list is not mutated by the pure function
    assert len(segments) == 9
    assert segments[-1].text == "2026-11-28"


def test_tail_cuts_at_every_related_list_heading_form():
    for heading in (
        "延伸閱讀：", "延伸阅读：", "【推薦閱讀】", "【推荐阅读】", "相關閱讀", "相关阅读",
        "推薦文章", "推荐文章", "熱門新聞",
    ):
        assert is_related_heading(heading), heading
        body = _tail_body(9)
        result = trim_body_segments(segs(*body, heading, "示例相关链接一条", "2026-11-30"))
        assert [s.text for s in result] == body, heading
    # a heading with a phrase attached is a paragraph, not a sidebar heading
    assert not is_related_heading("延伸阅读：示例作者推荐的三本合成读物")


def test_tail_drops_trailing_junk_lines():
    for junk in (
        "（责任编辑：示例作者）",
        "责任编辑：示例作者",
        "(编辑：示例作者)",
        "（完）",
        "(完)",
        "-完-",
        "© 示例网站 版权所有",
        "[/faq]",
        "◆ 示例相关阅读一条",
        "示例相关文章标题2026-11-28",
        "本文初稿由 INSIDE 使用 AI 協助編撰，並經人工審校確認。精選文章直送，點擊立刻訂閱 INSIDE 電子報！",
        "欢迎在小红书关注示例公众号",
        "会员限定",
        "示例学员作品",
        "正版软件下载",
        "觉得这篇文章有用？欢迎点赞",
        "Idea 墙",
        "2026-11-30",
        "",
    ):
        assert is_tail_junk(junk), junk
        body = _tail_body(9)
        result = trim_body_segments(segs(*body, junk))
        assert [s.text for s in result] == body, repr(junk)


def test_tail_drops_a_repeated_run_of_junk_lines_from_the_end():
    body = _tail_body(9)
    segments = segs(
        *body,
        "示例相关阅读标题2026-11-28",
        "欢迎在小红书关注示例公众号",
        "（完）",
        "（责任编辑：示例作者）",
        "",
    )
    assert [s.text for s in trim_body_segments(segments)] == body


# --- guards -----------------------------------------------------------------------------------


def test_real_content_headings_and_a_middle_byline_are_kept():
    # None of the rules may match a section heading that is content.
    for heading in ("写在最后", "总结与展望", "参考资料", "我的结论", "制作幕后"):
        assert not is_related_heading(heading), heading
        assert not is_head_boilerplate(heading), heading
        assert not is_tail_junk(heading), heading
    body = _tail_body(9)
    segments = segs(
        *body[:5],
        "编辑 | 示例作者在这段合成正文中间出现，它属于正文。",
        "写在最后",
        *body[5:9],
        "参考资料",
    )
    assert [s.text for s in trim_body_segments(segments)] == [s.text for s in segments]


def test_article_with_no_cruft_is_unchanged():
    segments = segs(*BODY)
    result = trim_body_segments(segments)
    assert result is not segments
    assert [s.text for s in result] == [s.text for s in segments]
    assert len(result) == len(BODY)


def test_edge_cases_empty_single_and_all_cruft():
    assert trim_body_segments([]) == []
    # a single segment is never trimmed (the guard never drops the last remaining segment)
    assert [s.text for s in trim_body_segments(segs("2026-11-30"))] == ["2026-11-30"]
    assert [s.text for s in trim_body_segments(segs(""))] == [""]
    # a page that is only cruft keeps one segment rather than publishing nothing
    assert len(trim_body_segments(segs("编辑 | 示例作者", "（责任编辑：示例作者）"))) == 1


def test_projection_drops_the_paired_english_segments():
    # The public document pairs each Chinese segment with its English translation in one dict.
    # Cutting at the heading must take the English text of the tail with it.
    en = [
        "Body paragraph one: a synthetic note about a fictional model.",
        "Body paragraph two: describes an invented training flow.",
        "Body paragraph three: more obviously synthetic sample text.",
        "Body paragraph four: a fictional evaluation result.",
        "Body paragraph five: a sample paragraph about structure.",
        "Body paragraph six: this is the last real paragraph.",
        "Hot News",
        "November 30, 2026",
        "November 28, 2026",
    ]
    segments = [
        {"id": f"s{i}", "kind": "p", "zh": zh, "en": e}
        for i, (zh, e) in enumerate(zip([*BODY, "熱門新聞", "2026-11-30", "2026-11-28"], en))
    ]
    assert len(segments) == 9

    result = trim_published_segments(segments)

    assert [seg["zh"] for seg in result] == BODY
    assert all(seg["zh"] != "熱門新聞" for seg in result)
    assert all(seg["en"] not in ("Hot News", "November 30, 2026", "November 28, 2026") for seg in result)
    # the surviving English is exactly the English of the surviving paragraphs
    assert [seg["en"] for seg in result] == en[:6]
    # input not mutated
    assert len(segments) == 9


# --- call sites (extraction, projection) ------------------------------------------------------


#: A synthetic page: a byline line, a subscribe promo, six real paragraphs, then a sidebar tail with
#: dates (long enough that the heading lands in the last third, as it does on a real story).
_EDGE_PAGE = """<html lang="zh-Hans"><head><title>示例站点名</title><meta charset="utf-8"></head>
<body><article>
<p>编辑 | 示例作者</p>
<p>精选文章直送，点击立刻订阅示例电子报！</p>
<p>第一段：这是一篇明显虚构的示例文章，用来测试抽取边的清理。</p>
<p>第二段：合成正文继续，内容没有任何真实新闻。</p>
<p>第三段：示例正文的虚构细节，仅用于测试。</p>
<p>第四段：示例正文的另一段合成说明。</p>
<p>第五段：虚构的评测结果，与真实事件无关。</p>
<p>第六段：示例正文的最后一段。</p>
<p>热门新闻</p><p>2026-11-30</p><p>2026-11-28</p></article></body></html>"""

#: The same page when it echoes its own headline as the first paragraph: the title comes in front of
#: the credit line, so only a caller that knows the headline can unblock the head scan.
_EDGE_PAGE_HEADLINE_FIRST = _EDGE_PAGE.replace(
    "<p>编辑 | 示例作者</p>", "<p>示例文章（合成）</p>\n<p>编辑 | 示例作者</p>", 1
)

_BODY = [
    "第一段：这是一篇明显虚构的示例文章，用来测试抽取边的清理。",
    "第二段：合成正文继续，内容没有任何真实新闻。",
    "第三段：示例正文的虚构细节，仅用于测试。",
    "第四段：示例正文的另一段合成说明。",
    "第五段：虚构的评测结果，与真实事件无关。",
    "第六段：示例正文的最后一段。",
]


def test_extract_article_cuts_head_cruft_and_the_sidebar_tail():
    result = extract_article(_EDGE_PAGE, "http://example.test/edges.html")
    assert [s.text for s in result.segments] == _BODY


def test_extract_article_drops_a_feed_headline_repeated_as_the_first_segment():
    url = "http://example.test/edge-headline.html"
    kept = [s.text for s in extract_article(_EDGE_PAGE_HEADLINE_FIRST, url).segments]
    assert "示例文章（合成）" in kept  # no headline was given, so the scan cannot pass it
    given = [
        s.text
        for s in extract_article(
            _EDGE_PAGE_HEADLINE_FIRST, url, feed_title="示例文章（合成）"
        ).segments
    ]
    assert given == _BODY  # with it, the headline and the credit lines after it are gone


# --- projection -------------------------------------------------------------------------------


def test_projection_drops_the_paired_english_of_head_cruft_too():
    body = _tail_body(6)
    segments = [
        {"id": "s0", "kind": "p", "zh": "示例模型完成合成训练", "en": "Sample model finishes synthetic training"},
        {"id": "s1", "kind": "p", "zh": "编辑 | 示例作者", "en": "Edited by: sample author"},
        *[
            {"id": f"s{i + 2}", "kind": "p", "zh": zh, "en": f"Sample body paragraph {i + 1}."}
            for i, zh in enumerate(body)
        ],
    ]
    result = trim_published_segments(segments, title="示例模型完成合成训练")
    assert [seg["zh"] for seg in result] == body
    assert [seg["en"] for seg in result] == [f"Sample body paragraph {i + 1}." for i in range(6)]


def test_a_related_heading_followed_by_many_dates_is_still_cut():
    """Live iThome shape: nine paragraphs, 熱門新聞, then four sidebar dates. The dates used to stretch the article
    so the heading fell outside the last third and was published as the article's final line."""
    from types import SimpleNamespace

    from cain.extract.boilerplate import trim_body_segments, trim_published_segments

    body = [f"第{i}段示例正文（合成示例）。" for i in range(9)]
    texts = body + ["熱門新聞", "2026-11-30", "2026-11-30", "2026-11-28", "2026-11-30"]
    out = trim_body_segments([SimpleNamespace(kind="p", text=t) for t in texts])
    assert [s.text for s in out] == body
    pub = [{"id": f"s{i}", "kind": "p", "zh": t, "en": "Sample."} for i, t in enumerate(texts)]
    assert [s["zh"] for s in trim_published_segments(pub)] == body


def test_head_chrome_after_a_real_opening_paragraph_is_still_dropped():
    """D-036 re-scan: INSIDE's newsletter pitch and QbitAI's dateline sat after a real first paragraph, which used to
    stop the head scan."""
    from types import SimpleNamespace

    from cain.extract.boilerplate import trim_body_segments

    texts = ["示例导语：这是一段真实的开头。", "精選文章直送，點擊立刻訂閱示例電子報！", "示例作者 发自 凹非寺",
             "第一段示例正文（合成示例）。", "第二段示例正文（合成示例）。", "第三段示例正文（合成示例）。"]
    out = [s.text for s in trim_body_segments([SimpleNamespace(kind="p", text=t) for t in texts])]
    assert out == [texts[0], texts[3], texts[4], texts[5]]


def test_a_wechat_account_line_without_a_colon_is_head_chrome():
    """D-036 re-scan: "量子位 | 公众号QbitAI" opened 14 QbitAI articles."""
    from cain.extract.boilerplate import is_head_boilerplate

    assert is_head_boilerplate("示例媒体 | 公众号ShiliMedia", kind="p", first_segment=False, title=None)
    assert is_head_boilerplate("示例媒体 | 公众号 ShiliMedia", kind="p", first_segment=False, title=None)
    # a sentence that merely mentions an account is content
    assert not is_head_boilerplate("我们在公众号里讨论过示例模型的训练方法，今天展开讲讲。", kind="p",
                                   first_segment=False, title=None)


def test_a_continue_reading_block_of_teaser_cards_is_cut():
    """ranchen.org: "继续阅读 / 全部内容" then title + snippet pairs that stop with "..." (D-036 sweep)."""
    from types import SimpleNamespace as S

    from cain.extract.boilerplate import trim_body_segments

    body = [S(text=f"第{i}段合成正文，内容完整，句子结束。", kind="p") for i in range(12)]
    tail = [S(text="继续阅读", kind="h"), S(text="全部内容", kind="p"),
            S(text="示例相关文章标题", kind="h"), S(text="示例摘要说到一半就停了，后面还有...", kind="p"),
            S(text="另一篇示例标题", kind="h"), S(text="另一段示例摘要也停在这里...", kind="p")]
    kept = trim_body_segments(body + tail, "示例标题")
    assert [seg.text for seg in kept] == [seg.text for seg in body]


def test_continue_reading_early_in_an_article_is_content():
    from types import SimpleNamespace as S

    from cain.extract.boilerplate import trim_body_segments

    segs = [S(text="开头合成段落。", kind="p"), S(text="继续阅读", kind="h")] + \
        [S(text=f"第{i}段合成正文。", kind="p") for i in range(10)]
    assert len(trim_body_segments(segs, "示例标题")) == len(segs)
