"""RSS 2.0 / Atom connector via feedparser (SRC-04: native feeds first)."""
from __future__ import annotations

import re

import feedparser

from cain.fetch import robots, safe
from cain.sources.adapters.base import (
    FeedItem,
    PollResult,
    cap_title,
    carry_validators,
    clean_ws,
    item_url,
    markup_within_limits,
    plain_text,
    to_utc,
    truncate,
)

# Entry-level publication fields only. feedparser's `date`/`updated` can be filled from response
# headers, and substituting those (or now()) would fake a fresh story (ING-05).
_DATE_FIELDS = ("published", "created")
#: feed-provided full text rides along in the extract job; a bigger body is fetched from the page.
MAX_FEED_CONTENT_CHARS = 200_000
#: items parsed out of one feed document, however long the feed is (bounded work per poll)
MAX_FEED_ITEMS = 500
#: a document type declaration carrying an internal subset. feedparser resolves internal entities
#: itself, and its own ceiling is ~800 kB *per value* — a 404-byte DTD turns one <title> into
#: 800,000 characters and a 27 kB feed into 3 MB of strings, so a hostile feed multiplies our memory
#: by ~10⁴ before we ever see an item. No feed we poll needs declared entities: the character
#: references real feeds use (&#8203;, &amp;) are not declarations.
_ENTITY_DECL = re.compile(rb"<!ENTITY", re.IGNORECASE)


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

        if _ENTITY_DECL.search(result.body):
            # Not "this feed is broken": this feed is trying to inflate us. Refuse before parsing.
            raise safe.FetchError(
                "permanent", f"parse: feed declares XML entities (expansion attack): {feed_url}",
                status=result.status,
            )
        parsed = feedparser.parse(result.body)
        if robots.redirect_disallowed(feed_url, result.final_url):
            # The feed moved to another origin whose robots.txt forbids us: honour that file, the
            # one we checked was the origin we asked for.
            raise safe.FetchError("rights", "robots_disallowed_after_redirect")
        feed_language = clean_ws(parsed.feed.get("language"))
        items: list[FeedItem] = []
        for entry in parsed.entries[:MAX_FEED_ITEMS]:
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
    """Full body when the feed ships it (Atom <content> / RSS content:encoded).

    Kept only while it is a size and structure a parser may be pointed at: the raw markup goes into
    the extract job and is parsed there, so a 40 MB Atom <content> or a 200 000-deep <div> nest is
    dropped here and the page is fetched instead (which is size- and depth-capped).
    """
    blocks = entry.get("content")
    if isinstance(blocks, list):
        for block in blocks:
            value = block.get("value") if isinstance(block, dict) else None
            if not value or not value.strip():
                continue
            if len(value) > MAX_FEED_CONTENT_CHARS or not markup_within_limits(value):
                return None
            return value
    return None


def _entry_to_item(entry, *, base_url: str, feed_language: str | None) -> FeedItem | None:
    link = (entry.get("link") or entry.get("url") or "").strip()
    if not link:
        return None
    url = item_url(link, base=base_url)
    if url is None:  # not a plain http(s) location we may store, render or fetch
        return None

    published_at, published_raw = _entry_date(entry)
    author = clean_ws(entry.get("author"))
    language = clean_ws(entry.get("language") or entry.get("language_detail")) or feed_language
    if isinstance(language, list):  # language_detail is a list of dicts
        language = None

    return FeedItem(
        url=url,
        title=cap_title(entry.get("title")) or "(untitled)",
        author=author,
        published_at=published_at,
        published_raw=published_raw,
        summary=truncate(plain_text(entry.get("summary") or entry.get("description"))),
        content_html=_content_html(entry),
        language=language if isinstance(language, str) else None,
        guid=clean_ws(entry.get("id") or entry.get("guid")),
    )
