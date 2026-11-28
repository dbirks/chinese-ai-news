"""RSS 2.0 / Atom connector via feedparser (SRC-04: native feeds first)."""
from __future__ import annotations

import feedparser

from cain.extract.urls import canonicalize
from cain.fetch import robots, safe
from cain.sources.adapters.base import (
    FeedItem,
    PollResult,
    carry_validators,
    clean_ws,
    plain_text,
    to_utc,
    truncate,
)

# Entry-level publication fields only. feedparser's `date`/`updated` can be filled from response
# headers, and substituting those (or now()) would fake a fresh story (ING-05).
_DATE_FIELDS = ("published", "created")


class RssAdapter:
    version = "rss-1.0"

    def discover(self, source: dict) -> PollResult:
        config = source.get("adapter_config") or {}
        feed_url = config.get("feed_url") or source.get("homepage")
        if not feed_url:
            raise safe.FetchError("permanent", "rss adapter needs adapter_config.feed_url")
        if not robots.allowed(feed_url):
            raise safe.FetchError("rights", "robots_disallowed")

        result = safe.fetch(feed_url, etag=source.get("etag"), last_modified=source.get("last_modified"))
        etag, last_modified = carry_validators(result, source)
        if result.not_modified:
            return PollResult(
                items=[], not_modified=True, etag=etag, last_modified=last_modified,
                status=result.status, final_url=result.final_url,
            )

        parsed = feedparser.parse(result.body)
        feed_language = clean_ws(parsed.feed.get("language"))
        items: list[FeedItem] = []
        for entry in parsed.entries:
            item = _entry_to_item(entry, base_url=result.final_url or feed_url, feed_language=feed_language)
            if item is not None:
                items.append(item)
        return PollResult(
            items=items, not_modified=False, etag=etag, last_modified=last_modified,
            status=result.status, final_url=result.final_url,
        )


def _entry_date(entry) -> tuple:
    """(aware UTC datetime | None, raw string | None); unknown stays unknown (ING-05)."""
    for field in _DATE_FIELDS:
        raw = clean_ws(entry.get(field))
        moment = to_utc(entry.get(f"{field}_parsed"))
        if moment is not None and raw:
            return moment, raw
    return None, None


def _content_html(entry) -> str | None:
    """Full body when the feed ships it (Atom <content> / RSS content:encoded)."""
    blocks = entry.get("content")
    if isinstance(blocks, list):
        for block in blocks:
            value = block.get("value") if isinstance(block, dict) else None
            if value and value.strip():
                return value
    return None


def _entry_to_item(entry, *, base_url: str, feed_language: str | None) -> FeedItem | None:
    link = (entry.get("link") or entry.get("url") or "").strip()
    if not link:
        return None
    url = canonicalize(link, base=base_url)
    if not url.startswith(("http://", "https://")):
        return None

    published_at, published_raw = _entry_date(entry)
    author = clean_ws(entry.get("author"))
    language = clean_ws(entry.get("language") or entry.get("language_detail")) or feed_language
    if isinstance(language, list):  # language_detail is a list of dicts
        language = None

    return FeedItem(
        url=url,
        title=clean_ws(entry.get("title")) or "(untitled)",
        author=author,
        published_at=published_at,
        published_raw=published_raw,
        summary=truncate(plain_text(entry.get("summary") or entry.get("description"))),
        content_html=_content_html(entry),
        language=language if isinstance(language, str) else None,
        guid=clean_ws(entry.get("id") or entry.get("guid")),
    )
