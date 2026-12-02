"""Trailing related-content boilerplate: the "hot news" tail some source pages append to the body.

iThome Taiwan (and similar layouts) scrape the article *plus* the page's sidebar/footer: a
related-content heading (熱門新聞 / 延伸阅读 / …) followed by a run of date-only lines
(``2026-11-30``, ``2026-11-28``, …). As-is those segments get translated and shown at the bottom of
the article, where they read as garbage (D-036, owner: "stop publishing the source page's 'related
news' tail").

The rule is shared by **extraction** (:mod:`cain.extract.extract` — so new content is clean before it
is stored) and **public projection** (:mod:`cain.publish.projection` — so an already-published story
loses the tail on its next re-projection, with no re-translation):

* cut the body at the FIRST segment, in the last third of the article, whose whole stripped text is a
  related-content heading, and drop it and everything after it;
* then drop any trailing segments that are empty or hold only a date.

A heading with these words in the first two-thirds is content, never a cut point (e.g. a piece about
"延伸阅读" as a reading habit), so the cut index is only ever at or past the start of the last third.
"""
from __future__ import annotations

import re

__all__ = [
    "RELATED_HEADINGS",
    "is_related_heading",
    "is_trailing_date",
    "trim_published_segments",
    "trim_trailing_boilerplate",
]

#: The related-content / "more like this" headings that mark the start of a page's sidebar tail, in
#: both traditional and simplified script. Matched on the *whole* stripped segment text — a real
#: paragraph containing one of these words is never cut.
RELATED_HEADINGS: frozenset[str] = frozenset((
    "熱門新聞", "热门新闻",
    "相關新聞", "相关新闻",
    "延伸閱讀", "延伸阅读",
    "推薦閱讀", "推荐阅读",
    "相關文章", "相关文章",
    "熱門文章", "热门文章",
    "更多新聞", "更多新闻",
))

#: A segment that holds only a date (``YYYY-MM-DD`` / ``YYYY/MM/DD`` / ``YYYY年M月D日``) — the date
#: caption under each related-news line in a sidebar listing.
_DATE_ONLY = re.compile(r"^\d{4}(?:[-/]\d{1,2}[-/]\d{1,2}|年\d{1,2}月\d{1,2}日)$")


def is_related_heading(text: str | None) -> bool:
    """True when the whole (stripped) text is one of the related-content headings."""
    return (text or "").strip() in RELATED_HEADINGS


def is_trailing_date(text: str | None) -> bool:
    """True when the whole (stripped) text is only a date in one of the caption formats."""
    return bool(_DATE_ONLY.match((text or "").strip()))


def _min_index(n: int) -> int:
    """First index that lies in the last third of an ``n``-segment article: ceil(2n/3).

    A cut may only happen at or after this index — the first two-thirds are never trimmed, so a
    related-content heading early in an article is treated as content (its words belong to the story).
    """
    return (2 * n + 2) // 3


def _is_junk(text: str | None) -> bool:
    return not (text or "").strip() or is_trailing_date(text)


def _kept_length(texts: list[str]) -> int:
    """How many leading segments to keep, given their texts in article order (pure)."""
    n = len(texts)
    if n == 0:
        return 0
    cut = None
    for i in range(_min_index(n), n):
        if is_related_heading(texts[i]):
            cut = i
            break
    kept = cut if cut is not None else n
    # Trailing empty/date-only segments are junk whether or not a heading was found; stop before the
    # last remaining segment so a page that is nothing but dates does not vanish entirely.
    while kept > 1 and _is_junk(texts[kept - 1]):
        kept -= 1
    return kept


def trim_trailing_boilerplate(segments: list) -> list:
    """Cut an ordered list of body segments (objects with a ``.text``) at the trailing related-news
    tail. Returns a new list; the input is not mutated. No heading in the last third → only the
    trailing empty/date-only segments are dropped; an article with neither is returned unchanged
    (a copy)."""
    texts = [(getattr(seg, "text", "") or "") for seg in segments]
    return list(segments)[:_kept_length(texts)]


def trim_published_segments(segments: list[dict]) -> list[dict]:
    """The projection's rule: apply the same cut to the public ``reading.segments`` (list of
    ``{"id","kind","zh","en"}``) by their **Chinese** text, so the paired English segments are dropped
    with them. A story already published with the tail loses it on re-projection without
    re-translation. Returns a new list; the input is not mutated."""
    texts = [(seg.get("zh") or "") for seg in segments]
    return list(segments)[:_kept_length(texts)]
