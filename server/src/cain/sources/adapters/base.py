"""Adapter contract shared by every source connector (SRC-04, ING-01..07).

An adapter turns a source row (as a plain dict from ``cain.sources.registry``) into normalized
feed items. Adapters are pure I/O + parsing: they never write to the database — the ``poll_source``
stage owns persistence and dedupe.
"""
from __future__ import annotations

import html as _html
import ipaddress
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from cain.extract.urls import canonicalize
from cain.fetch.safe import FetchError

SUMMARY_MAX_CHARS = 2000
#: a headline longer than this is not a headline (an entity-expansion bomb, see adapters/rss.py);
#: the visible part is kept and marked, never the whole inflated string
MAX_TITLE_CHARS = 500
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

# ───────────────────────── untrusted markup / text guards (SEC-02) ─────────────────────────
#: Lexbor's tree build costs grow with the *square* of the nesting depth (measured on this tree:
#: 10k levels 0.18s, 20k 0.89s, 50k 6.5s, 100k 28s, 200k 164s for the same tiny text). Our fetch
#: cap is 5 MB, so one page of nothing but ``<div>`` is minutes of pinned CPU — and ``extract``
#: retries, so a single hostile source can keep every worker busy. Before any parser sees source
#: markup we bound its structure with a linear scan; real article/list markup is nowhere near these
#: numbers (a heavy CMS page is ~30 levels deep and a few thousand elements).
MAX_PARSE_DEPTH = 400
MAX_PARSE_TAGS = 60_000
MAX_PARSE_CHARS = 6_000_000

_TAG_SPAN = re.compile(r"<[^>]*>")
_TAG_NAME = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9:._-]*)")
_SCRIPTISH = re.compile(r"(?is)<(script|style|template)\b[^>]*>.*?(?:</\1>|$)")
#: HTML elements that never have an end tag, so they must not count toward nesting depth.
_VOID_TAGS = frozenset(
    ["area", "base", "br", "col", "embed", "hr", "img", "input", "keygen", "link", "meta", "param", "source", "track", "wbr"]
)
#: Characters a source may never put in text we store: NUL (Postgres rejects it outright, so one
#: stray 0x00 in a feed title fails the whole poll transaction and poisons the source) plus the C0
#: and C1 controls, which are invisible noise that can fake truncation or split a log line.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufeff\u200b-\u200f\ud800-\udfff]")


def sanitize_text(text: str | None) -> str | None:
    """Drop NUL/control/invisible characters from source text before it is stored."""
    if text is None:
        return None
    return _CONTROL_CHARS.sub("", text)


def markup_within_limits(markup: str) -> bool:
    """Linear structural pre-check: is this markup cheap enough to hand to a real parser?"""
    if len(markup) > MAX_PARSE_CHARS:
        return False
    depth = 0
    tags = 0
    for match in _TAG_SPAN.finditer(markup):
        tags += 1
        if tags > MAX_PARSE_TAGS:
            return False
        tag = match.group(0)
        named = _TAG_NAME.match(tag)
        if named is None:
            continue  # comment, doctype, processing instruction or a bare '<'
        if named.group(1):  # end tag
            depth -= 1
            depth = max(depth, 0)
            continue
        if tag.endswith("/>") or named.group(2).lower() in _VOID_TAGS:
            continue
        depth += 1
        if depth > MAX_PARSE_DEPTH:
            return False
    return True


def _plain_text_fallback(markup: str) -> str:
    """Tag-strip without building a tree, for markup that failed :func:`markup_within_limits`."""
    text = _SCRIPTISH.sub(" ", markup)
    text = _TAG_SPAN.sub(" ", text)
    return _html.unescape(text)


#: longest source-supplied link we will store or render (a browser's own limit is 2048)
MAX_URL_CHARS = 2048


def item_url(href: str | None, base: str) -> str | None:
    """A source-provided link → canonical absolute http(s) URL, or None when it must not be stored.

    These URLs are later rendered as ``<a href>`` on chinese-ai.news and fetched by us, so anything
    that is not a plain http(s) location is rejected here rather than at render time: other schemes
    (``javascript:``, ``data:``, ``vbscript:``, ``mailto:``), authority confusion (``user:pass@host``,
    a backslash in front of the ``@``, which WHATWG parsers treat as a path separator so the browser
    lands on a different host than we validated), non-ASCII/homograph hosts, non-canonical IP
    literals (``2130706433``, ``0177.0.0.1``), and control characters or whitespace.
    """
    raw = (href or "").strip()
    if not raw or len(raw) > MAX_URL_CHARS:
        return None  # a bare fragment is the base document, not an item; a 1 MB "link" is an attack
    if raw.startswith("#") or "\\" in raw or _CONTROL_CHARS.search(raw) or _WS.search(raw):
        return None
    url = canonicalize(raw, base=base)
    if not url.startswith(("http://", "https://")):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.username or parts.password or not parts.hostname:
        return None
    host = parts.hostname
    if "%" in host:  # percent-encoding in a host is a trick, never a real hostname
        return None
    if host.startswith("[") or ":" in host:  # IPv6 literal (brackets already removed by urlsplit)
        try:
            literal: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(host)
        except ValueError:
            return None
        if str(literal) != host:
            return None  # only the canonical spelling
    elif _canonical_ipv4(host) is None and not _hostname_is_plain(host):
        return None
    if port is not None and not 0 < port <= 65535:
        return None
    return url


def _hostname_is_plain(host: str) -> bool:
    """A normal DNS hostname: ASCII labels, no empty labels, and not a numeric address in disguise.

    ``2130706433``, ``0177.0.0.1`` and ``0x7f.1`` are all ways of writing an IPv4 address that
    ``inet_aton`` (so: ``getaddrinfo``, so: a browser) accepts and ``urlsplit`` reports as a hostname.
    A numeric last label means the string is an address in some encoding rather than a name.
    """
    if not host.isascii() or host.startswith(".") or host.endswith(".") or ".." in host:
        return False
    labels = host.split(".")
    if len(labels) < 2 and not host.startswith("xn--"):
        return False  # a single label is a host search, not a site
    if not re.search(r"[A-Za-z]", labels[-1]):
        return False  # a numeric TLD is an address in some encoding (0x7f.1, 1.2.3.4.5)
    return bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9._-]{0,251}[a-z0-9])?", host))


def _canonical_ipv4(host: str) -> str | None:
    """The host as a dotted-quad literal, but only if it is written exactly as one."""
    if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        return None
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        return None  # 0177.0.0.1 and 256.1.1.1 are not addresses


def safe_fetch_markup(markup: str | None, *, what: str = "markup") -> str | None:
    """Return the markup if a parser may be pointed at it, else None (caller degrades honestly)."""
    if markup is None:
        return None
    return markup if markup_within_limits(markup) else None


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
    """Tags out, whitespace collapsed. Untrusted HTML never survives this boundary.

    Pathological markup (see :data:`MAX_PARSE_DEPTH`) is tag-stripped linearly instead of being
    handed to Lexbor; the visible text comes out the same either way.
    """
    if markup is None:
        return None
    text = _BLOCK_TAGS.sub("\n", markup)
    if markup_within_limits(text):
        text = LexborHTMLParser(text).text(separator="", strip=False)
    else:
        text = _plain_text_fallback(text)
    text = _WS.sub(" ", text).strip()
    return sanitize_text(text) or None


def cap_title(text: str | None) -> str | None:
    """A source-supplied headline, whitespace-cleaned and length-capped."""
    return truncate(clean_ws(text), MAX_TITLE_CHARS)


def truncate(text: str | None, limit: int = SUMMARY_MAX_CHARS) -> str | None:
    if text is None:
        return None
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def clean_ws(text: str | None) -> str | None:
    """Whitespace collapsed and invisible characters removed, for any source-supplied string."""
    if text is None:
        return None
    cleaned = _WS.sub(" ", sanitize_text(text) or "").strip()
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
    if not text or len(text) > 120:  # no real date string is longer; a 5 MB one is an attack
        return None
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


VALIDATOR_MAX_CHARS = 256  # an ETag/Last-Modified we are willing to remember and echo back


def decode_html(body: bytes, headers: dict[str, str]) -> str:
    """Bytes -> text using the response charset (default utf-8), never raising.

    The charset is a header value, so it is validated before being handed to the codec: an unknown
    or absurd name falls back to UTF-8 instead of reaching ``LookupError``/a UTF-16 decode that
    turns plain ASCII into NUL-padded noise.
    """
    charset = "utf-8"
    content_type = headers.get("content-type", "")
    for piece in content_type.split(";"):
        piece = piece.strip()
        if piece.lower().startswith("charset="):
            charset = piece.split("=", 1)[1].strip().strip("\"'") or "utf-8"
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,40}", charset):
        charset = "utf-8"
    try:
        return sanitize_text(body.decode(charset, "replace")) or ""
    except LookupError:
        return sanitize_text(body.decode("utf-8", "replace")) or ""


def carry_validators(result, source: dict) -> tuple[str | None, str | None]:
    """(etag, last_modified) for the next conditional GET: new header value, else keep the known one.

    Both are response-header values that we store on the source row and send back later, so they are
    control-stripped and length-capped: a source gets no 300 kB ETag in our database and no newline
    in the next ``If-None-Match``.
    """
    def _validator(value: object, limit: int = VALIDATOR_MAX_CHARS) -> str | None:
        text = clean_ws(str(value)) if value is not None else None
        return text[:limit] if text else None

    return (
        _validator(result.headers.get("etag")) or _validator(source.get("etag")),
        _validator(result.headers.get("last-modified")) or _validator(source.get("last_modified")),
    )
