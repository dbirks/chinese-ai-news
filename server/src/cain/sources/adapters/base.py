"""Adapter contract shared by every source connector (SRC-04, ING-01..07).

An adapter turns a source row (as a plain dict from ``cain.sources.registry``) into normalized
feed items. Adapters are pure I/O + parsing: they never write to the database — the ``poll_source``
stage owns persistence and dedupe.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from cain.fetch.safe import FetchError

SUMMARY_MAX_CHARS = 2000
DEFAULT_TZ = "Asia/Shanghai"
_FALLBACK_DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%Y年%m月%d日",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
)
_WS = re.compile(r"\s+")
# Block-level tags become whitespace so paragraphs do not glue together when tags are stripped.
_BLOCK_TAGS = re.compile(
    r"(?i)</?(?:p|div|li|ul|ol|br|hr|h[1-6]|tr|td|table|section|article|blockquote|pre|figure|figcaption)[^>]*>"
)


@dataclass
class FeedItem:
    """One discovered item, before dedupe/enrichment. ``published_at`` is None when unknown (ING-05)."""

    url: str  # canonicalized absolute URL
    title: str
    author: str | None = None
    published_at: datetime | None = None  # aware UTC
    published_raw: str | None = None  # exactly what the source said
    summary: str | None = None  # plain text, tags stripped, <= 2000 chars
    content_html: str | None = None  # full body when the feed carries it
    language: str | None = None
    guid: str | None = None


@dataclass
class PollResult:
    items: list[FeedItem]
    not_modified: bool = False
    etag: str | None = None
    last_modified: str | None = None
    status: int = 0
    final_url: str = ""


@runtime_checkable
class SourceAdapter(Protocol):
    """A connector. ``version`` is recorded per source (SRC-02) so re-polls can be traced."""

    version: str

    def discover(self, source: dict) -> PollResult: ...


def plain_text(markup: str | None) -> str | None:
    """Tags out, whitespace collapsed. Untrusted HTML never survives this boundary."""
    if markup is None:
        return None
    text = LexborHTMLParser(_BLOCK_TAGS.sub("\n", markup)).text(separator="", strip=False)
    text = _WS.sub(" ", text).strip()
    return text or None


def truncate(text: str | None, limit: int = SUMMARY_MAX_CHARS) -> str | None:
    if text is None:
        return None
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def clean_ws(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = _WS.sub(" ", text).strip()
    return cleaned or None


def to_utc(parsed) -> datetime | None:
    """feedparser's time.struct_time (already UTC) or an aware datetime -> aware UTC."""
    if parsed is None:
        return None
    if isinstance(parsed, datetime):
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime(*parsed[:6], tzinfo=UTC)


def parse_date(
    raw: str | None, *, date_format: str | None = None, tz: str | None = None
) -> datetime | None:
    """Source date string -> aware UTC datetime; None when it cannot be understood.

    Naive dates are assumed to be in ``tz`` (default Asia/Shanghai: most sources here are
    mainland-China blogs). Never falls back to "now" (ING-05).
    """
    text = (raw or "").strip()
    if not text:
        return None
    if date_format:  # the source was described by hand: trust that format only
        try:
            return _assume_tz(datetime.strptime(text, date_format), tz)
        except ValueError:
            return None
    for fmt in _FALLBACK_DATE_FORMATS:
        try:
            return _assume_tz(datetime.strptime(text, fmt), tz)
        except ValueError:
            continue
    try:
        return _assume_tz(datetime.fromisoformat(text), tz)
    except ValueError:
        return None


def _assume_tz(moment: datetime, tz: str | None) -> datetime:
    if moment.tzinfo is None:
        try:
            moment = moment.replace(tzinfo=ZoneInfo(tz or DEFAULT_TZ))
        except (KeyError, ValueError) as exc:  # a typo in adapter_config.tz is a config error
            raise FetchError("permanent", f"unknown adapter_config timezone: {tz!r}") from exc
    return moment.astimezone(UTC)


def decode_html(body: bytes, headers: dict[str, str]) -> str:
    """Bytes -> text using the response charset (default utf-8), never raising."""
    charset = "utf-8"
    content_type = headers.get("content-type", "")
    for piece in content_type.split(";"):
        piece = piece.strip()
        if piece.lower().startswith("charset="):
            charset = piece.split("=", 1)[1].strip().strip("\"'") or "utf-8"
    try:
        return body.decode(charset, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


def carry_validators(result, source: dict) -> tuple[str | None, str | None]:
    """(etag, last_modified) for the next conditional GET: new header value, else keep the known one."""
    return (
        result.headers.get("etag") or source.get("etag"),
        result.headers.get("last-modified") or source.get("last_modified"),
    )
