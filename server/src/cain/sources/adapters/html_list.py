"""Declarative HTML-list connector for sources without feeds (SRC-04: last permitted option).

The selector set lives in `sources.yaml` / the source row's `adapter_config`, so adding a source is
data, not code (SRC-03). Nothing here executes scripts or follows pages beyond the list URL.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from cain.fetch import robots, safe
from cain.sources.adapters.base import (
    FeedItem,
    PollResult,
    cap_title,
    carry_validators,
    clean_ws,
    decode_html,
    item_url,
    markup_within_limits,
    parse_date,
    plain_text,
    truncate,
)

DEFAULT_MAX_ITEMS = 30
#: hard ceiling on ``adapter_config.max_items``: a source row may ask for fewer, never for more
HARD_MAX_ITEMS = 200


class HtmlListAdapter:
    version = "html_list-1.0"

    def discover(self, source: dict) -> PollResult:
        config = source.get("adapter_config") or {}
        list_url = config.get("list_url") or source.get("homepage")
        item_selector = config.get("item")
        link_selector = config.get("link")
        if not list_url or not item_selector or not link_selector:
            raise safe.FetchError("permanent", "html_list adapter needs adapter_config.list_url, item and link")
        if not robots.allowed(list_url):
            raise safe.FetchError("rights", "robots_disallowed")

        result = safe.fetch(
            list_url,
            etag=source.get("etag"),
            last_modified=source.get("last_modified"),
            accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
        )
        etag, last_modified = carry_validators(result, source)
        if result.not_modified:
            return PollResult(
                items=[], not_modified=True, etag=etag, last_modified=last_modified,
                status=result.status, final_url=result.final_url,
            )
        if robots.redirect_disallowed(list_url, result.final_url):
            raise safe.FetchError("rights", "robots_disallowed_after_redirect")
        html = decode_html(result.body, result.headers)
        if not markup_within_limits(html):
            # Either too deeply nested or too many elements for a parser: see MAX_PARSE_DEPTH. A list
            # page we cannot parse is a parse error, never a silently empty/again-old source.
            raise safe.FetchError(
                "permanent", f"parse: list markup exceeds the parser limits ({len(html)} chars)",
                status=result.status,
            )
        items = _extract(html, base_url=result.final_url or list_url, config=config)
        return PollResult(
            items=items, not_modified=False, etag=etag, last_modified=last_modified,
            status=result.status, final_url=result.final_url,
        )


def _extract(html: str, *, base_url: str, config: dict) -> list[FeedItem]:
    tree = LexborHTMLParser(html)
    raw_max = config.get("max_items")
    try:
        max_items = DEFAULT_MAX_ITEMS if raw_max is None else int(raw_max)
        if max_items < 1:
            raise ValueError
    except (TypeError, ValueError):
        raise safe.FetchError("permanent", f"adapter_config.max_items must be a positive int: {raw_max!r}")
    max_items = min(max_items, HARD_MAX_ITEMS)
    tz = config.get("tz")
    date_format = config.get("date_format")

    items: list[FeedItem] = []
    seen: set[str] = set()
    for node in tree.css(config["item"]):
        # "self": the item node itself is the <a> (e.g. card grids where the whole card is a link).
        link_node = node if config["link"] == "self" else node.css_first(config["link"])
        if link_node is None:
            continue
        href = (link_node.attributes.get("href") or "").strip()
        if not href:
            continue
        url = item_url(href, base=base_url)
        if url is None or url in seen:
            continue
        seen.add(url)

        title_node = node.css_first(config["title"]) if config.get("title") else None
        title = cap_title(title_node.text() if title_node is not None else link_node.text())
        if not title:
            continue

        published_at, published_raw = _date(node, config, tz=tz, date_format=date_format)
        summary_node = node.css_first(config["summary"]) if config.get("summary") else None
        author_node = node.css_first(config["author"]) if config.get("author") else None

        items.append(
            FeedItem(
                url=url,
                title=title,
                author=clean_ws(author_node.text()) if author_node is not None else None,
                published_at=published_at,
                published_raw=published_raw,
                summary=truncate(plain_text(summary_node.html) if summary_node is not None else None),
                content_html=None,
                language=None,
                guid=url,
            )
        )
        if len(items) >= max_items:
            break
    return items


def _date(node, config: dict, *, tz, date_format) -> tuple:
    """(aware UTC datetime | None, raw string | None) for one list item."""
    selector = config.get("date")
    if not selector:
        return None, None
    date_node = node.css_first(selector)
    if date_node is None:
        return None, None
    attr = config.get("date_attr")
    raw = clean_ws(date_node.attributes.get(attr)) if attr else clean_ws(date_node.text())
    if not raw:
        return None, None
    parsed = parse_date(raw, date_format=date_format, tz=tz)
    if parsed is None:
        parsed = parse_list_date(raw, tz=tz)
    return parsed, raw


_REL = re.compile(r"^(\d+)\s*(分钟|小时|天)前$")
_MD = re.compile(r"^(\d{1,2})[-/月](\d{1,2})日?$")


def parse_list_date(raw: str, *, tz: str | None = None, now: datetime | None = None) -> datetime | None:
    """Chinese list-page dates: '刚刚', 'N分钟前', 'N小时前', 'N天前', '昨天', 'MM-DD' / 'M月D日' (current year,
    previous year if that would be in the future). The raw string is always kept alongside (published_at_raw)."""
    zone = ZoneInfo(tz or "Asia/Shanghai")
    now = (now or datetime.now(UTC)).astimezone(zone)
    text = raw.strip()
    if text == "刚刚":
        return now.astimezone(UTC)
    if m := _REL.match(text):
        n, unit = int(m.group(1)), m.group(2)
        delta = {"分钟": timedelta(minutes=n), "小时": timedelta(hours=n), "天": timedelta(days=n)}[unit]
        return (now - delta).astimezone(UTC)
    if text.startswith("昨天"):
        return (now - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0).astimezone(UTC)
    if m := _MD.match(text):
        try:
            d = now.replace(month=int(m.group(1)), day=int(m.group(2)), hour=12, minute=0, second=0, microsecond=0)
        except ValueError:
            return None
        if d > now + timedelta(days=1):
            d = d.replace(year=d.year - 1)
        return d.astimezone(UTC)
    return None
