"""Source-page cruft at the *edges* of an article body: bylines, promos and the "related news" tail.

Some sources ship their page chrome inside the article: a byline / credit or WeChat account line at
the top, a subscribe promo or site note at either end, and (iThome Taiwan and similar layouts) a
related-content heading followed by a run of date-only or link lines at the bottom. Trafilatura
keeps all of it, so as-is those segments get translated and published, where they read as garbage
(D-036, owner: "strip source-page cruft from the start and end of articles").

The rule is shared by **extraction** (:mod:`cain.extract.extract` — so new content is clean before it
is stored) and **public projection** (:mod:`cain.publish.projection` — so an already-published story
loses the cruft on its next re-projection, with no re-translation):

* **head** — drop leading segments that are bylines/credits, a QbitAI dateline, a WeChat account or
  repost attribution, a subscribe promo / site note, or the headline repeated as the first
  paragraph. The scan only looks at the first :data:`HEAD_SCAN_LIMIT` segments and stops at the
  first segment that is not cruft.
* **tail** — cut the body at the FIRST segment, in the last third of the article, whose whole
  stripped text is a related-content heading, and drop it and everything after it; then keep
  dropping junk trailing lines (editor credits, end marks, related links, promos, dates, empty
  lines) from the end.

Nothing in the middle of the article is ever touched: a byline-looking sentence, a promo word or a
same-word heading that belongs to the story stays (a heading with these words in the first two-thirds
is content, so the tail cut index is only ever at or past the start of the last third). A code segment
is never chrome, and the repeated-headline rule skips headings — a leading ``<h1>`` is the story's own
structure and the annotate stage anchors glossary terms on it, so only a plain paragraph that echoes
the title goes. The trimmer never empties a body: an article whose every segment matches keeps its
last segment.
"""
from __future__ import annotations

import re
import unicodedata

__all__ = [
    "HEAD_SCAN_LIMIT",
    "RELATED_HEADINGS",
    "is_head_boilerplate",
    "is_related_heading",
    "is_tail_junk",
    "is_trailing_date",
    "trim_body_segments",
    "trim_published_segments",
]

#: Leading segments the head rules may look at (a byline past the fourth segment is content).
HEAD_SCAN_LIMIT = 4

#: The related-content / "more like this" headings that mark the start of a page's sidebar tail, in
#: both traditional and simplified script. Matched on the *whole* stripped segment text (optionally
#: wrapped in 【…】 or ending in a colon) — a real paragraph containing one of these words is never
#: cut.
RELATED_HEADINGS: frozenset[str] = frozenset((
    "熱門新聞", "热门新闻",
    "相關新聞", "相关新闻",
    "延伸閱讀", "延伸阅读",
    "推薦閱讀", "推荐阅读",
    "相關閱讀", "相关阅读",
    # ranchen.org ends every post with "继续阅读 / 全部内容" and three teaser cards whose snippets stop
    # mid-sentence with "..." (D-036 sweep: nine published posts ended "…现在撑得...").
    "繼續閱讀", "继续阅读",
    "相關文章", "相关文章",
    "推薦文章", "推荐文章",
    "熱門文章", "热门文章",
    "更多新聞", "更多新闻",
))

# --- head rules -----------------------------------------------------------------------------

#: Byline / credit labels, longest first so 責任編輯 wins over 編輯. The label must be followed by a
#: separator (``编辑 | 示例作者``, ``作者｜示例作者``, ``编译：  示例编译``) — a sentence that merely starts with
#: 「文」 or 「作者」 is not a credit line.
_BYLINE_LABEL = (
    "责任编辑|責任編輯|核稿编辑|核稿編輯|编辑|編輯|作者|编译|編譯|撰文"
    "|责编|責編|来源|來源|文|图|圖"
)
_BYLINE = re.compile(rf"^(?:{_BYLINE_LABEL})[ \t\u3000]*[|｜:：]")
#: QbitAI's dateline: "henry发自 凹非寺" — always a short segment ending in the venue name.
_QBIT_DATELINE = re.compile(r"(?:发自|發自)[ \t\u3000]*凹非寺[ \t\u3000]*[。.！!]?$")
#: A reposted WeChat account line: "示例科技（公众号：shili）", "本文来自微信公众号…", "示例号（shili）原创".
# also "量子位 | 公众号QbitAI": the account id straight after the word, no colon (D-036 re-scan, 14 QbitAI articles)
_WECHAT_ACCOUNT = re.compile(r"(?:公众号|公眾號)[ \t\u3000]*(?:[：:]|[A-Za-z][A-Za-z0-9_]{2,}\s*$)")
_WECHAT_REPOST = re.compile(r"^本文来自(?:微信)?(?:公众号|公眾號)")
_WECHAT_ORIGINAL = re.compile(r"^\S+[（(][\w.\-·]+[)）](?:原创|原創)$")
#: Subscribe promos carry both the verb and the product: "精選文章直送，點擊立刻訂閱 INSIDE 電子報！".
_SUBSCRIBE = re.compile(r"(?:訂閱|订阅)")
_NEWSLETTER = re.compile(r"(?:電子報|电子报|news\s?letter)", re.IGNORECASE)
_SOLIDOT_NOTE = re.compile(r"^\s*solidot.{0,20}(?:常见问题|常見問題)", re.IGNORECASE)
_MATRIX_NOTE = re.compile(r"^(?:matrix)?[ \t\u3000]*(?:首页推荐|首頁推薦)[!！]?$", re.IGNORECASE)
_SSPAI_NOTE = re.compile(r"代表作者(?:个人|個人)(?:观点|觀點).{0,30}略作修改")
#: Standalone WeChat template labels.
_HEAD_LABELS: frozenset[str] = frozenset(("消息", "日期"))

# --- tail rules ------------------------------------------------------------------------------

#: A related-content heading wrapped in 【…】/[…] or written with a trailing colon ("延伸閱讀：").
_HEADING_WRAP = re.compile(r"^[【\[]\s*(?P<h>.+?)\s*[】\]]$")
_HEADING_COLON = re.compile(r"[：:]\s*$")
#: "（责任编辑：示例作者）", "编辑：示例作者" — the credit line some pages append after the body.
_EDITOR_CREDIT = re.compile(
    r"^[（(]?(責任編輯|责任编辑|核稿編輯|核稿编辑|編輯|编辑)[ \t\u3000]*[:：][ \t\u3000]*"
    r".{1,12}[)）]?$"
)
#: "（完）", "(完)", "-完-", "© 示例網站", "[/faq]".
_END_MARK = re.compile(r"^(?:[（(]\s*完\s*[)）]|[-—]完[-—])$")
_COPYRIGHT = re.compile(r"^[©℗].{0,20}$")
_FAQ_MARK = re.compile(r"^\[/?faq\]$", re.IGNORECASE)
#: QbitAI's related-link lines: "◆ 示例标题" and "示例标题2026-11-28".
_LINK_MARK = re.compile(r"^[◆◇]")
_DATED_LINK = re.compile(r"20\d\d-\d\d-\d\d[ \t\u3000]*[。.、]?$")
#: Promos and site notes at the end of the body. A paragraph longer than this that merely mentions
#: 订阅 is the article talking, not a promo, so the rule is bounded by length.
_TAIL_PROMO_WORDS: tuple[str, ...] = (
    "訂閱", "订阅", "小红书", "小紅書", "會員限定", "会员限定", "學員作品", "学员作品",
    "正版软件", "正版軟件", "觉得这篇文章有用", "覺得這篇文章有用",
    "如果你願意助我", "如果你願意贊助", "如果你愿意助我", "如果你愿意赞助",
)
_TAIL_PROMO_RE = re.compile(r"idea\s*[墙牆]", re.IGNORECASE)

#: A segment that holds only a date (``YYYY-MM-DD`` / ``YYYY/MM/DD`` / ``YYYY年M月D日``) — the date
#: caption under each related-news line in a sidebar listing.
_DATE_ONLY = re.compile(r"^\d{4}(?:[-/]\d{1,2}[-/]\d{1,2}|年\d{1,2}月\d{1,2}日)$")

#: Length ceilings for the head/tail rules, so a real paragraph that quotes one of these strings can
#: never be mistaken for page chrome.
_MAX_DATELINE_CHARS = 30
_MAX_ACCOUNT_CHARS = 40
_MAX_PROMO_CHARS = 80
_MAX_LINK_CHARS = 60


def is_related_heading(text: str | None) -> bool:
    """True when the whole (stripped) text is a related-content heading.

    Accepts the bare heading, a 【…】/[…] wrap and a trailing colon (``延伸閱讀：``); anything with
    more text around it is a paragraph, not a heading.
    """
    stripped = (text or "").strip()
    if not stripped:
        return False
    wrapped = _HEADING_WRAP.match(stripped)
    if wrapped is not None:
        stripped = wrapped.group("h").strip()
    stripped = _HEADING_COLON.sub("", stripped).strip()
    return stripped in RELATED_HEADINGS


def is_trailing_date(text: str | None) -> bool:
    """True when the whole (stripped) text is only a date in one of the caption formats."""
    return bool(_DATE_ONLY.match((text or "").strip()))


def _title_key(text: str | None) -> str:
    """Case-folded text with whitespace and punctuation/symbols removed (for title comparison)."""
    kept = [
        ch for ch in (text or "")
        if not ch.isspace() and unicodedata.category(ch)[0] not in {"P", "S"}
    ]
    return "".join(kept).casefold()


def is_head_boilerplate(
    text: str | None,
    *,
    kind: str = "p",
    first_segment: bool = False,
    title: str | None = None,
) -> bool:
    """True when a leading segment is the source page's own credit, account or promo line.

    ``kind`` is the segment's kind: a code block is never page chrome, and the repeated-headline rule
    below skips headings. ``first_segment`` enables that rule (only the *first* segment can be the
    title echoed back); ``title`` is the article's original title to compare it with.
    """
    stripped = (text or "").strip()
    if not stripped or kind == "code":
        return False
    if _BYLINE.match(stripped):
        return True
    if len(stripped) <= _MAX_DATELINE_CHARS and _QBIT_DATELINE.search(stripped):
        return True
    if len(stripped) <= _MAX_ACCOUNT_CHARS and (
        _WECHAT_ACCOUNT.search(stripped)
        or _WECHAT_REPOST.match(stripped)
        or _WECHAT_ORIGINAL.match(stripped)
    ):
        return True
    if stripped in _HEAD_LABELS:
        return True
    if _SUBSCRIBE.search(stripped) and _NEWSLETTER.search(stripped):
        return True
    if _SOLIDOT_NOTE.search(stripped) or _MATRIX_NOTE.match(stripped) or _SSPAI_NOTE.search(stripped):
        return True
    if first_segment and title and not kind.startswith("h"):
        # A heading that repeats the headline is the story's own structure (the annotate stage anchors
        # glossary terms on it); a plain paragraph echoing it is the page title shipped twice.
        key, title_key = _title_key(stripped), _title_key(title)
        if key and title_key and key == title_key:
            return True
    return False


def is_tail_junk(text: str | None) -> bool:
    """True when a trailing segment is page chrome: a credit, an end mark, a related link or a promo.

    Only used from the end of the body inwards, so the same words mid-article are content.
    """
    stripped = (text or "").strip()
    if not stripped or is_trailing_date(stripped):
        return True
    if _EDITOR_CREDIT.match(stripped) or _END_MARK.match(stripped):
        return True
    if _COPYRIGHT.match(stripped) or _FAQ_MARK.match(stripped):
        return True
    if _LINK_MARK.match(stripped):
        return True
    if len(stripped) <= _MAX_LINK_CHARS and _DATED_LINK.search(stripped):
        return True
    # bounded by length: a long paragraph that merely mentions 订阅 or a promo word is the article
    return len(stripped) <= _MAX_PROMO_CHARS and (
        bool(_TAIL_PROMO_RE.search(stripped))
        or any(word in stripped for word in _TAIL_PROMO_WORDS)
    )


def _min_index(n: int) -> int:
    """First index that lies in the last third of an ``n``-segment article: ceil(2n/3).

    A tail cut may only happen at or after this index — the first two-thirds are never trimmed, so a
    related-content heading early in an article is treated as content (its words belong to the story).
    """
    return (2 * n + 2) // 3


def _tail_kept(texts: list[str]) -> int:
    """How many leading segments to keep, given their texts in article order (pure)."""
    n = len(texts)
    if n == 0:
        return 0
    # Measure the article without its trailing junk lines first: four sidebar dates after "熱門新聞" used to stretch
    # the body enough to push the heading out of the last third, so the heading survived (D-036, live iThome tails).
    body = n
    while body > 1 and is_tail_junk(texts[body - 1]):
        body -= 1
    cut = None
    for i in range(_min_index(body), body):
        if is_related_heading(texts[i]):
            cut = i
            break
    kept = cut if cut is not None else n
    # Trailing junk lines are junk whether or not a heading was found; stop before the last
    # remaining segment so a page that is nothing but dates does not vanish entirely.
    while kept > 1 and is_tail_junk(texts[kept - 1]):
        kept -= 1
    return kept


def _kept_indices(items: list[tuple[str, str]], title: str | None) -> list[int]:
    """Indices of the body to keep, given ``(kind, text)`` pairs in article order.

    Head: any of the first ``HEAD_SCAN_LIMIT`` segments that is page chrome is dropped, contiguous or not — a real
    opening paragraph used to shield a newsletter pitch or a "发自 凹非寺" dateline right after it (D-036 re-scan:
    13 INSIDE articles). The headline-echo rule still applies only to the very first segment. Tail: cut as before.
    """
    n = len(items)
    if n == 0:
        return []
    head = min(HEAD_SCAN_LIMIT, n - 1)  # never drop the whole body
    dropped = {
        i for i in range(head)
        if is_head_boilerplate(items[i][1], kind=items[i][0], first_segment=(i == 0), title=title)
    }
    rest = [i for i in range(n) if i not in dropped]
    kept_tail = _tail_kept([items[i][1] for i in rest])
    return rest[:kept_tail]


def trim_body_segments(segments: list, title: str | None = None) -> list:
    """Cut an ordered list of body segments (objects with a ``.text``) at the page's head and tail
    cruft. Returns a new list; the input is not mutated. An article with neither is returned
    unchanged (a copy).

    ``title`` is the article's own headline (the feed title at extraction): pages that repeat it as
    the first paragraph do not need it published twice.
    """
    items = [(getattr(seg, "kind", "p") or "p", getattr(seg, "text", "") or "") for seg in segments]
    segs = list(segments)
    return [segs[i] for i in _kept_indices(items, title)]


def trim_published_segments(segments: list[dict], title: str | None = None) -> list[dict]:
    """The projection's rule: apply the same cut to the public ``reading.segments`` (list of
    ``{"id","kind","zh","en"}``) by their **Chinese** text, so the paired English segments are dropped
    with them. A story already published with the cruft loses it on re-projection without
    re-translation. Returns a new list; the input is not mutated."""
    items = [(str(seg.get("kind") or "p"), seg.get("zh") or "") for seg in segments]
    segs = list(segments)
    return [segs[i] for i in _kept_indices(items, title)]


# ─────────────── truncated feed bodies (D-036) ───────────────
#: A feed that ships only the opening of a post ends it with a "more" link: WordPress/Typecho
#: `<p class="more"><a …>[...]</a></p>`, a bare `[…]`, or 阅读全文 / 继续阅读 / Read more.
_FEED_MORE_TAIL = re.compile(
    r"(?:class=[\"']?more[\"' >]"
    r"|\[\s*(?:\.\.\.|…|&hellip;|&#8230;)\s*\]"
    r"|阅读全文|閱讀全文|继续阅读|繼續閱讀|查看全文|阅读原文|閱讀原文|read\s+more|continue\s+reading)",
    re.IGNORECASE,
)
#: how much of the end of the feed HTML is searched (the marker sits right at the end)
_FEED_TAIL_WINDOW = 600
#: a feed body with at least this much visible text is the post itself, whatever link it ends with
#: (WeChat-style posts end their full text with 阅读原文)
_FEED_TEASER_MAX_CHARS = 2000
_TAG = re.compile(r"<[^>]+>")


def feed_body_truncated(html: str | None) -> bool:
    """True when a feed's content:encoded is only the opening of the post (D-036).

    kexue.fm shipped ~500-character teasers ending in `[...]`; they were extracted as the whole
    article, translated as "full text" and one led the front page. Only the tail is searched, so a
    post that merely mentions "read more" in its body is not affected, and only a short body counts.
    """
    if not html or not _FEED_MORE_TAIL.search(html[-_FEED_TAIL_WINDOW:]):
        return False
    return len("".join(_TAG.sub("", html).split())) < _FEED_TEASER_MAX_CHARS
