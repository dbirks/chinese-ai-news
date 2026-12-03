"""Public syndication feeds (docs/FEEDS.md): Atom primary, RSS 2.0 mirror.

Data comes only from current publication snapshots via cain.api.feeds.latest() (API-01 allowlist:
published, non-withdrawn, non-suppressed). Items carry teaser bullets plus a fixed attribution
footer pointing at our article page and the original source; body segments are never embedded.
Conditional GET (ETag / Last-Modified / 304) keeps reader polling cheap.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from cain.api import feeds
from cain.config import settings

router = APIRouter(tags=["feeds"])

ATOM_NS = "http://www.w3.org/2005/Atom"
DC_NS = "http://purl.org/dc/elements/1.1/"
SY_NS = "http://purl.org/rss/1.0/modules/syndication/"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
# Prefixes are registered before any tree is built so serialization uses stable names.
ET.register_namespace("", ATOM_NS)
ET.register_namespace("atom", ATOM_NS)
ET.register_namespace("dc", DC_NS)
ET.register_namespace("sy", SY_NS)
ET.register_namespace("content", CONTENT_NS)
SITE_NAME = "Chinese AI News"
#: Items per feed. 100 covers a day of new stories, so a reader that checks daily misses nothing;
#: conditional GET keeps repeat polls cheap. The API pages at feeds.LIMIT_MAX, so this takes two pages.
FEED_LIMIT = 100
CACHE_MAX_AGE = 600

# XML 1.0 forbids control chars other than \t \n \r; strip them or the document is invalid.
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")


def _clean(text: str | None) -> str:
    return _ILLEGAL_XML.sub("", text or "")


def _atom_ts(dt: datetime) -> str:
    return feeds.iso(dt) or ""


def _rfc2822(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return format_datetime(dt.astimezone(UTC))


def _escape_html(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


@dataclass
class _Item:
    """One feed entry, built from a StoryCard (public_doc projection only)."""

    story_url: str
    title: str
    updated: datetime
    published: datetime | None
    original_url: str
    source_name: str
    source_homepage: str
    section: str | None
    topics: list[str] = field(default_factory=list)
    paragraphs: list[str] = field(default_factory=list)  # teaser bullets

    @property
    def sort_ts(self) -> datetime:
        return self.updated


def _base_url() -> str:
    return settings().public_base_url.rstrip("/")


def _item_html(item: _Item) -> str:
    """Escaped HTML built from plain-text paragraphs — never raw DB content."""
    parts = [f"<p>{_escape_html(p)}</p>" for p in item.paragraphs]
    footer = (f"<p>“{_escape_html(item.title)}” was originally published by "
              f"<a href=\"{_escape_html(item.original_url or item.source_homepage or '/')}\">"
              f"{_escape_html(item.source_name)}</a>. "
              f"Read the full English translation at <a href=\"{_escape_html(item.story_url)}\">"
              f"{_escape_html(_base_url())}</a>.</p>")
    parts.append(footer)
    return "\n".join(parts)


def _load_items(*, section: str | None) -> list[_Item]:
    base = _base_url()
    cards: list = []
    cursor: str | None = None
    while len(cards) < FEED_LIMIT:
        page = (feeds.voices(cursor=cursor, limit=feeds.LIMIT_MAX) if section == "voices"
                else feeds.latest(cursor=cursor, limit=feeds.LIMIT_MAX, section=section))
        cards.extend(page.items)
        cursor = page.next_cursor
        if not cursor:
            break
    items: list[_Item] = []
    for card in cards[:FEED_LIMIT]:
        updated_dt = _parse_ts(card.discovered_at) or datetime.now(UTC)
        items.append(_Item(
            story_url=f"{base}/a/{card.id}",
            title=_clean(card.title_en),
            updated=updated_dt,
            published=_parse_ts(card.published_at),
            original_url=_clean(card.original_url),
            source_name=_clean(card.source.name),
            source_homepage=_clean(card.source.homepage),
            section=card.section,
            topics=[_clean(t) for t in card.topics],
            paragraphs=[_clean(t) for t in card.teaser],
        ))
    items.sort(key=lambda it: it.sort_ts, reverse=True)
    return items


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162 - 3.10-safe
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ─────────────── XML builders ───────────────

def _sub(parent: ET.Element, tag: str, text: str | None = None,
         attrib: dict[str, str] | None = None) -> ET.Element:
    el = ET.SubElement(parent, tag, attrib or {})
    if text is not None:
        el.text = text
    return el


def _atom_feed(*, title: str, feed_url: str, items: list[_Item], updated: datetime) -> str:
    A = f"{{{ATOM_NS}}}"
    root = ET.Element(f"{A}feed")
    _sub(root, f"{A}id", feed_url)
    _sub(root, f"{A}title", title)
    _sub(root, f"{A}subtitle",
         "English translations and summaries of Chinese AI news, with attribution to the "
         "original sources.")
    _sub(root, f"{A}updated", _atom_ts(updated))
    _sub(root, f"{A}link", None, {"rel": "self", "href": feed_url})
    _sub(root, f"{A}link", None, {"rel": "alternate", "href": _base_url()})
    author = _sub(root, f"{A}author")
    _sub(author, f"{A}name", SITE_NAME)
    _sub(root, f"{A}rights",
         "Summaries and translations © their publishers; all rights in the original articles "
         "belong to the sources named in each item.")
    for item in items:
        entry = _sub(root, f"{A}entry")
        _sub(entry, f"{A}id", item.story_url)
        _sub(entry, f"{A}title", item.title)
        _sub(entry, f"{A}updated", _atom_ts(item.updated))
        if item.published is not None:
            _sub(entry, f"{A}published", _atom_ts(item.published))
        _sub(entry, f"{A}link", None, {"rel": "alternate", "href": item.story_url})
        _sub(entry, f"{A}link", None, {"rel": "related", "href": item.original_url})
        _sub(entry, f"{A}content", _item_html(item), {"type": "html"})
        src = _sub(entry, f"{A}source")
        _sub(src, f"{A}id", item.source_homepage or item.original_url)
        _sub(src, f"{A}title", item.source_name)
        for cat in ([item.section] if item.section else []) + item.topics:
            _sub(entry, f"{A}category", None, {"term": cat})
    return _serialize(root)


def _rss_feed(*, title: str, feed_url: str, description: str,
              items: list[_Item], updated: datetime) -> str:
    root = ET.Element("rss", {"version": "2.0"})
    channel = _sub(root, "channel")
    _sub(channel, "title", title)
    _sub(channel, "link", _base_url())
    _sub(channel, "description", description)
    _sub(channel, "language", "en")
    _sub(channel, "generator", SITE_NAME)
    _sub(channel, "lastBuildDate", _rfc2822(updated))
    _sub(channel, f"{{{SY_NS}}}updatePeriod", "hourly")
    _sub(channel, f"{{{SY_NS}}}updateFrequency", "1")
    _sub(channel, "ttl", str(CACHE_MAX_AGE // 60))
    for item in items:
        node = _sub(channel, "item")
        _sub(node, "title", item.title)
        _sub(node, "link", item.story_url)
        guid = _sub(node, "guid", item.story_url)
        guid.set("isPermaLink", "true")
        _sub(node, "pubDate", _rfc2822(item.updated))
        _sub(node, f"{{{DC_NS}}}creator", item.source_name)
        # Plain-text fallback (footer text only, HTML stripped of the single link wrapper).
        _sub(node, "description", _rss_description(item))
        _sub(node, f"{{{CONTENT_NS}}}encoded", _item_html(item))
        cats = [item.section] if item.section else []
        cats += item.topics
        for cat in (cats or ["general"]):
            _sub(node, "category", cat)
    return _serialize(root)


def _rss_description(item: _Item) -> str:
    body = " ".join(item.paragraphs)
    attribution = (f"Originally published by {item.source_name} at {item.original_url}. "
                   f"Full English translation: {item.story_url}")
    return _escape_html(f"{body} — {attribution}" if body else attribution)


def _serialize(root: ET.Element) -> str:
    xml = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + xml + "\n"


# ─────────────── HTTP plumbing ───────────────

def _http_date(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return format_datetime(dt.astimezone(UTC), usegmt=True)


def _not_modified(request: Request, etag: str, last_modified: datetime) -> bool:
    """If-* evaluation, RFC 9110 §13.1.3/§13.2.2: If-None-Match wins when present."""
    inm = request.headers.get("if-none-match")
    if inm is not None:
        if inm.strip() == "*":
            return True
        weak_etag = etag.removeprefix("W/")
        for candidate in inm.split(","):
            if candidate.strip().removeprefix("W/") == weak_etag:
                return True
        return False
    ims = request.headers.get("if-modified-since")
    if ims:
        try:
            since = parsedate_to_datetime(ims)
        except (TypeError, ValueError):
            return False
        if since is not None:
            if since.tzinfo is None:
                since = since.replace(tzinfo=UTC)
            # HTTP dates have 1s resolution: compare truncated values.
            return int(last_modified.timestamp()) <= int(since.timestamp())
    return False


def _respond(request: Request, body: str, *, content_type: str,
             last_modified: datetime) -> Response:
    payload = body.encode("utf-8")
    etag = 'W/"' + hashlib.sha256(payload).hexdigest()[:32] + '"'
    headers = {
        "Cache-Control": f"public, max-age={CACHE_MAX_AGE}",
        "ETag": etag,
        "Last-Modified": _http_date(last_modified),
        "Vary": "Accept-Encoding",
    }
    if _not_modified(request, etag, last_modified):
        return Response(status_code=304, headers=headers)
    return Response(content=payload, media_type=f"{content_type}; charset=utf-8",
                    headers=headers)


@dataclass
class _FeedMeta:
    title: str
    description: str


def _serve(request: Request, meta: _FeedMeta, fmt: str, section: str | None) -> Response:
    items = _load_items(section=section)
    updated = items[0].updated if items else datetime.now(UTC)
    feed_url = _base_url() + request.url.path  # honest self link for each format/path
    if fmt == "atom":
        body = _atom_feed(title=meta.title, feed_url=feed_url, items=items, updated=updated)
        content_type, lm = "application/atom+xml", updated
    else:
        body = _rss_feed(title=meta.title, feed_url=feed_url, description=meta.description,
                         items=items, updated=updated)
        content_type, lm = "application/rss+xml", updated
    return _respond(request, body, content_type=content_type, last_modified=lm)


def _section_meta(section: str) -> _FeedMeta:
    name = feeds.SECTION_NAMES.get(section)
    if name is None:
        raise HTTPException(status_code=404, detail="Unknown feed section")
    return _FeedMeta(f"{SITE_NAME} — {name}",
                     f"{name}: English translations and summaries of Chinese AI news.")


# ─────────────── routes ───────────────

_SITE = _FeedMeta(SITE_NAME,
                  "English translations and summaries of Chinese AI news, "
                  "with attribution to the original sources.")


@router.get("/feed.xml", include_in_schema=False)
def atom_site(request: Request) -> Response:
    return _serve(request, _SITE, "atom", None)


@router.get("/rss.xml", include_in_schema=False)
def rss_site(request: Request) -> Response:
    return _serve(request, _SITE, "rss", None)


@router.get("/feeds/{section}.xml", include_in_schema=False)
def atom_section(request: Request, section: str) -> Response:
    if section not in feeds.SECTION_NAMES:
        raise HTTPException(status_code=404, detail="Unknown feed section")
    return _serve(request, _section_meta(section), "atom", section)


@router.get("/feeds/{section}.rss", include_in_schema=False)
def rss_section(request: Request, section: str) -> Response:
    if section not in feeds.SECTION_NAMES:
        raise HTTPException(status_code=404, detail="Unknown feed section")
    return _serve(request, _section_meta(section), "rss", section)
