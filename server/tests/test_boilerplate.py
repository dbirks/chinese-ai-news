"""Unit tests for the trailing related-news tail cut (D-036).

The rule lives in one shared module (``cain.extract.boilerplate``) so extraction and public
projection cut the same tail. These are pure-function tests on obviously synthetic Chinese text —
no database, no network, no model.
"""
from __future__ import annotations

from cain.extract.boilerplate import trim_published_segments, trim_trailing_boilerplate
from cain.extract.extract import Segment


def segs(*texts: str) -> list[Segment]:
    return [Segment("p", t) for t in texts]


# Six real, obviously-synthetic body paragraphs (a "training note" — not real news).
BODY = [
    "正文段落一：这是关于合成模型的训练说明，纯属示例。",
    "正文段落二：这里描述一个虚构的训练流程与评测方式。",
    "正文段落三：示例正文继续，内容明显是合成数据。",
    "正文段落四：虚构的评测结果，仅用于测试。",
    "正文段落五：示例段落，说明该合成文章的结构。",
    "正文段落六：这是正文的最后一段，句号结尾。",
]


def test_tail_cut_at_hot_news_heading_with_dates_after_it():
    # 6 real paragraphs, then the sidebar heading in the last third, then date-only lines.
    segments = segs(*BODY, "熱門新聞", "2026-11-30", "2026-11-28")
    assert len(segments) == 9

    result = trim_trailing_boilerplate(segments)

    assert [s.text for s in result] == BODY  # cut exactly at the heading
    assert "熱門新聞" not in [s.text for s in result]
    assert not any(s.text in ("2026-11-30", "2026-11-28") for s in result)
    # the input list is not mutated by the pure function
    assert len(segments) == 9
    assert segments[-1].text == "2026-11-28"


def test_early_related_heading_in_first_third_is_kept():
    # A "延伸阅读" heading early in the article is content, not a sidebar tail — it is never cut.
    segments = segs(
        "正文段落一：这篇文章讨论延伸阅读这个概念（合成）。",
        "延伸閱讀",
        *BODY,
        "结尾段落：正文在此正常结束，句号结尾。",
    )
    assert len(segments) == 9  # heading at index 1, well inside the first two-thirds

    result = trim_trailing_boilerplate(segments)

    assert [s.text for s in result] == [s.text for s in segments]  # unchanged
    assert "延伸閱讀" in [s.text for s in result]


def test_trailing_date_only_lines_are_dropped_without_a_heading():
    # No sidebar heading: a run of date-only lines (all three caption formats) at the end is junk.
    segments = segs(*BODY[:4], "2026-11-30", "2026/11/28", "2026年11月20日")
    assert len(segments) == 7

    result = trim_trailing_boilerplate(segments)

    assert [s.text for s in result] == BODY[:4]
    assert not any(s.text in ("2026-11-30", "2026/11/28", "2026年11月20日") for s in result)


def test_article_with_no_such_heading_is_unchanged():
    # A normal article — no related heading, no trailing dates — comes back equal (a copy).
    segments = segs(*BODY)

    result = trim_trailing_boilerplate(segments)

    assert result is not segments
    assert [s.text for s in result] == [s.text for s in segments]
    assert len(result) == len(BODY)


def test_edge_cases_empty_and_single():
    assert trim_trailing_boilerplate([]) == []
    # a single segment is never trimmed (the guard never drops the last remaining segment)
    assert [s.text for s in trim_trailing_boilerplate(segs("2026-11-30"))] == ["2026-11-30"]
    assert [s.text for s in trim_trailing_boilerplate(segs(""))] == [""]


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
