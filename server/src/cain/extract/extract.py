"""Article body extraction and segmentation (ING-03, ING-06).

``extract_article`` turns a raw page into an :class:`ExtractResult`: title/byline/date plus
ordered plain-text segments. Trafilatura does main-content detection; segmentation keeps block
boundaries and never rewrites code (ING-06: 代码块原样保留). When trafilatura returns nothing we
fall back to the page's own ``<article>``/``<main>`` container and mark the result
``partial_text``, so downstream stages can never claim full-text provenance they do not have.

The language guess is character-based, not locale-based: fewer than 20% CJK → ``en``; otherwise
traditional-vs-simplified marker counts decide ``zh-Hant``/``zh-Hans``.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from selectolax.lexbor import LexborHTMLParser
from trafilatura import bare_extraction

from cain import log
from cain.extract.boilerplate import trim_body_segments
from cain.extract.fingerprint import ZERO_WIDTH_CHARS
from cain.sources.adapters.base import parse_date

logger = log.get("extract.extract")

__all__ = ["ExtractResult", "Segment", "detect_language", "extract_article"]

_ZW = {ord(c): None for c in ZERO_WIDTH_CHARS}
_HEADING_MARK = re.compile(r"^\s{0,3}#{1,6}\s+")
_FENCE = re.compile(r"^\s*(?:```+|~~~+)\s*\w*\s*$")
_INDENTED = re.compile(r"^(?: {4,}|\t)\S")
_LIST_MARK = re.compile(r"^\s*(?:[-*+•·]|\d+[.)、])\s+")
_QUOTE_MARK = re.compile(r"^\s*[>＞]\s?")
_ENDS_PUNCT = re.compile(
    r"[。．.！!？?，,、;；:：…—–\-」』）)】》〉\"'’”‘]\s*$"
)
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN = re.compile(r"[A-Za-z]")
_MAX_HEADING_CHARS = 40

#: (traditional, simplified) single-character pairs. Ambiguous glyphs (后/里/云 …, which
#: traditional text also uses with another meaning) are deliberately left out: a wrong signal
#: here flips the script label, so we only count characters that are unambiguous.
ZH_PAIRS: tuple[tuple[str, str], ...] = (
    ("們", "们"), ("東", "东"), ("為", "为"), ("龍", "龙"), ("學", "学"), ("數", "数"),
    ("體", "体"), ("點", "点"), ("語", "语"), ("謝", "谢"), ("讓", "让"), ("關", "关"),
    ("門", "门"), ("開", "开"), ("陽", "阳"), ("電", "电"), ("廣", "广"), ("書", "书"),
    ("話", "话"), ("誰", "谁"), ("說", "说"), ("時", "时"), ("實", "实"), ("種", "种"),
    ("國", "国"), ("與", "与"), ("園", "园"), ("樂", "乐"), ("護", "护"), ("豐", "丰"),
    ("馬", "马"), ("鳥", "鸟"), ("魚", "鱼"), ("風", "风"), ("邊", "边"), ("達", "达"),
    ("運", "运"), ("進", "进"), ("動", "动"), ("務", "务"), ("項", "项"), ("員", "员"),
    ("聞", "闻"), ("際", "际"), ("續", "续"), ("織", "织"), ("產", "产"), ("價", "价"),
    ("記", "记"), ("設", "设"), ("證", "证"), ("據", "据"), ("覽", "览"), ("釋", "释"),
    ("發", "发"), ("變", "变"), ("觀", "观"), ("義", "义"), ("訊", "讯"), ("論", "论"),
)
_TRAD_ONLY = frozenset(t for t, _ in ZH_PAIRS)
_SIMP_ONLY = frozenset(s for _, s in ZH_PAIRS)


@dataclass
class Segment:
    """One plain-text block of the article body (never HTML — §2/SEC-03)."""

    kind: str  # p|h|quote|code|li
    text: str

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "text": self.text}


@dataclass
class ExtractResult:
    title: str | None
    author: str | None
    published_at: datetime | None
    published_at_raw: str | None
    language: str | None
    scope: str  # full_text | partial_text
    segments: list[Segment] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(s.text for s in self.segments)

    def segment_dicts(self) -> list[dict[str, str]]:
        return [s.as_dict() for s in self.segments]


def _clean(text: str) -> str:
    """Drop invisible formatting characters; keep every visible character verbatim (§ING-06)."""
    return (text or "").translate(_ZW)


def _collapse(text: str) -> str:
    """Visible characters verbatim, whitespace flattened — for matching a line against the DOM."""
    return re.sub(r"\s+", " ", _clean(text or "")).strip()


def detect_language(text: str) -> str | None:
    """'en' when Latin-only-ish, else zh-Hant/zh-Hans by marker-character counts."""
    text = text or ""
    cjk = len(_CJK.findall(text))
    latin = len(_LATIN.findall(text))
    if cjk == 0 and latin == 0:
        return None
    if cjk < (cjk + latin) * 0.2:
        return "en"
    trad = sum(text.count(ch) for ch in _TRAD_ONLY)
    simp = sum(text.count(ch) for ch in _SIMP_ONLY)
    if trad > simp:
        return "zh-Hant"
    if simp > trad:
        return "zh-Hans"
    # CJK text with no script-distinguishing character: report the plain variant we default to.
    return "zh-Hans"


def _dom_code_anchors(html: str) -> list[str]:
    """Verbatim ``<pre>`` texts, used to locate code inside trafilatura's plain rendering.

    Trafilatura's markdown mode escapes characters (an underscore in an identifier becomes a
    backslash escape), so the code text is taken
    from the plain rendering and only its *extent* is confirmed against the source document —
    a code sample can never be re-quoted incorrectly (ING-06).
    """
    anchors: list[str] = []
    try:
        tree = LexborHTMLParser(html)
    except Exception:  # noqa: BLE001 - pragma: no cover; unparseable html simply has no anchors
        return anchors
    for node in tree.css("pre"):
        text = _clean(node.text(separator="\n", strip=False)).strip("\n")
        for variant in (text, text.replace("\xa0", " ")):
            if variant.strip() and variant not in anchors:
                anchors.append(variant)
    return anchors


def _code_line_ranges(body: str, anchors: list[str]) -> dict[int, int]:
    """start-line → end-line (inclusive) for each anchor that appears verbatim in ``body``."""
    ranges: dict[int, int] = {}
    offsets = [0]
    for line in body.split("\n"):
        offsets.append(offsets[-1] + len(line) + 1)
    for anchor in anchors:
        pos = body.find(anchor)
        if pos < 0:
            continue
        start = max(0, bisect_right(offsets, pos) - 1)
        end = start + anchor.count("\n")
        if any(start <= held for held in ranges.values()):
            continue  # overlapping anchors: the first one owns the lines
        ranges[start] = end
    return ranges


def _segment_lines(text: str, html: str = "") -> list[Segment]:
    """Split extracted text into segments; code (anchored, fenced or 4+ indented) stays verbatim."""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    joined = "\n".join(lines)
    ranges = _code_line_ranges(joined, _dom_code_anchors(html)) if html else {}
    out: list[Segment] = []
    i, n = 0, len(lines)
    while i < n:
        raw = lines[i]
        stripped = raw.strip()
        if not stripped:
            i += 1
            continue
        if i in ranges:  # code block confirmed against the source document
            end = min(ranges[i], n - 1)
            block = "\n".join(lines[i:end + 1]).rstrip("\n")
            if block.strip():
                out.append(Segment("code", block))
            i = end + 1
            continue
        if _FENCE.match(raw):  # ``` … ``` (with an optional info string)
            i += 1
            block: list[str] = []
            while i < n and not _FENCE.match(lines[i]):
                block.append(lines[i])
                i += 1
            i += 1  # closing fence (or past the end)
            body = "\n".join(block).rstrip()
            if body.strip():
                out.append(Segment("code", _clean(body)))
            continue
        if _INDENTED.match(raw):
            block = []
            while i < n:
                line = lines[i]
                if _INDENTED.match(line):
                    block.append(line)
                    i += 1
                elif not line.strip() and i + 1 < n and _INDENTED.match(lines[i + 1]):
                    block.append(line)  # blank line inside an indented block
                    i += 1
                else:
                    break
            body = "\n".join(block).rstrip()
            if body.strip():
                out.append(Segment("code", _clean(body)))
            continue
        if _HEADING_MARK.match(raw):
            out.append(Segment("h", _clean(_HEADING_MARK.sub("", raw).strip())))
            i += 1
            continue
        if _QUOTE_MARK.match(raw):
            out.append(Segment("quote", _clean(_QUOTE_MARK.sub("", raw).strip())))
            i += 1
            continue
        if _LIST_MARK.match(raw):
            out.append(Segment("li", _clean(_LIST_MARK.sub("", raw).strip())))
            i += 1
            continue
        out.append(Segment("p", _clean(stripped)))
        i += 1

    return _promote_headings([s for s in out if s.text], html)


def _promote_headings(segments: list[Segment], html: str = "") -> list[Segment]:
    """Type blocks the document itself declares (h1-6, blockquote), then apply the fallback rule:
    a short line with no sentence punctuation immediately followed by prose is a heading."""
    heading_texts: set[str] = set()
    quote_texts: set[str] = set()
    if html:
        try:
            tree = LexborHTMLParser(html)
        except Exception:  # noqa: BLE001 - pragma: no cover; the fallback heuristic still applies
            tree = None
        if tree is not None:
            for node in tree.css("h1, h2, h3, h4, h5, h6"):
                text = _collapse(node.text(separator=" ", strip=True))
                if text:
                    heading_texts.add(text)
            for node in tree.css("blockquote"):
                text = _collapse(node.text(separator=" ", strip=True))
                if text:
                    quote_texts.add(text)
    for seg in segments:
        if seg.kind == "code":
            continue
        if seg.text in heading_texts:
            seg.kind = "h"
        elif seg.text in quote_texts:
            seg.kind = "quote"
    for idx, seg in enumerate(segments[:-1]):
        if seg.kind != "p":
            continue
        text = seg.text
        if len(text) >= _MAX_HEADING_CHARS or _ENDS_PUNCT.search(text):
            continue
        nxt = segments[idx + 1]
        if nxt.kind in {"p", "quote", "li"}:
            seg.kind = "h"
    return segments


def _fallback_segments(html: str) -> list[Segment]:
    """No main-content detection: read the page's own article/main container blocks."""
    tree = LexborHTMLParser(html)
    container = tree.css_first("article") or tree.css_first("main") or tree.css_first("body")
    if container is None:
        return []
    out: list[Segment] = []
    for node in container.css("h1, h2, h3, h4, h5, h6, p, pre, blockquote, li"):
        kind = {
            "pre": "code",
            "blockquote": "quote",
            "li": "li",
        }.get(node.tag, "h" if node.tag.startswith("h") else "p")
        if node.tag == "li" and node.parent is not None and node.parent.tag == "li":
            continue  # nested lists are already covered by the outer item
        text = _clean(node.text(separator="\n", strip=True))
        if kind == "code":
            text = text.rstrip()
        else:
            text = re.sub(r"\s+", " ", text).strip()
        if text:
            out.append(Segment(kind, text))
    return out


def _meta_author(tree: LexborHTMLParser) -> str | None:
    for sel in ("meta[name=author]", "meta[property='article:author']", "[rel=author]"):
        for node in tree.css(sel):
            attrs = node.attrs or {}
            value = attrs.get("content") or attrs.get("href") or node.text(separator=" ", strip=True)
            value = _clean(value or "").strip()
            if value:
                return value
    return None


def _html_date(tree: LexborHTMLParser) -> str | None:
    """Best raw date string the page itself declares (never invented — ING-05)."""
    for sel in ("meta[property='article:published_time']", "meta[name=publication-date]",
                "meta[name=date]", "time[datetime]"):
        for node in tree.css(sel):
            attrs = node.attrs or {}
            value = (attrs.get("content") or attrs.get("datetime") or "").strip()
            if value:
                return value
    return None


def extract_article(html: str, url: str, *, feed_title: str | None = None) -> ExtractResult:
    """Extract title/byline/date/segments from an article page (ING-03).

    ``feed_title`` is the headline the feed/list item carried (the revision title's preferred source,
    D-036); it is only used to drop a body that repeats that headline as its first paragraph.
    """
    html = html or ""
    doc: Any = None
    try:
        doc = bare_extraction(
            html, url=url or None, include_comments=False, include_tables=True,
            output_format="python",
        )
    except Exception as exc:  # noqa: BLE001 - trafilatura must never take a job down unexpectedly
        doc = None
        logger.warning("trafilatura failed; using the DOM fallback", extra={"url": url, "err": str(exc)[:200]})

    tree = LexborHTMLParser(html)
    raw_text = getattr(doc, "text", None) if doc is not None else None
    body = _clean(raw_text or "")
    if body.strip():
        segments = _segment_lines(body, html)
        scope = "full_text"
        # trafilatura's baseline mode can flatten a short page into one block; when the page's own
        # article/main container clearly has more paragraphs, keep that structure (stable segment ids).
        if len(segments) <= 1:
            structured = _fallback_segments(html)
            if sum(1 for seg in structured if seg.kind == "p") >= 2:
                segments = structured
    else:
        segments = _fallback_segments(html)
        scope = "partial_text"

    # D-036: a byline/credit or promo line at the start and a sidebar/footer "hot news" tail at the
    # end (熱門新聞 + date-only lines) are page chrome, not article body — cut them here, before the
    # segments are stored, so new content never carries them (see cain.extract.boilerplate). The feed's
    # own headline is passed so a title repeated as the first paragraph goes too; the page's <h1> is
    # deliberately not, since trafilatura keeps the headline as the first segment of a real body.
    segments = trim_body_segments(segments, title=feed_title)

    title = _clean(getattr(doc, "title", None) or "").strip() or None
    if title is None:
        h1 = tree.css_first("h1") or tree.css_first("title")
        title = _clean(h1.text(strip=True)).strip() if h1 is not None else None

    author = _clean(getattr(doc, "author", None) or "").strip() or _meta_author(tree)
    # The page's own declared timestamp wins: trafilatura normalises it to a date, which would
    # silently drop the time of day that ING-05 says to preserve.
    raw_date = _html_date(tree) or _clean(getattr(doc, "date", None) or "").strip() or None
    # Naive dates are assumed to be in the source's nominal timezone (same rule as the adapters).
    published_at = parse_date(raw_date) if raw_date else None

    language = detect_language("\n".join([t for t in (title, author) if t] + [s.text for s in segments]))
    return ExtractResult(
        title=title or None,
        author=author or None,
        published_at=published_at,
        published_at_raw=raw_date or None,
        language=language,
        scope=scope,
        segments=segments,
    )
