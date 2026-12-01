"""Person photos from Wikimedia Commons, only under a reusable licence (D-033).

Eligible people: a ``person`` entity whose intro came from a Wikipedia article page — the automatic
profiles of D-030/D-031 (``background.source_lang`` zh/en, so the primary source really was a
Wikipedia page) or a registry-approved profile whose background links one. We read the same public
``/wiki/`` page a reader sees (Wikipedia's robots.txt disallows ``/w/`` and ``/api/`` for us, as
:mod:`cain.entities.wikipedia` records), take the infobox image's ``File:`` link, then read that
file's page on Wikimedia Commons — robots-checked too — and trust only the machine-readable licence
markup there (``.licensetpl_short``/``.licensetpl_long``, else the "Licensing" section).

Only CC0, Public domain, CC BY x.y and CC BY-SA x.y are stored; anything else (NC, ND, GFDL alone,
"maybe", fair use, no licence we can read) leaves the dithered placeholder on the site. The photo is
fetched at ≤ 330px wide and stored, so readers never ask Wikimedia a thing (PRIV-01); the licence, the
credit line and a link to the file page travel with the bytes.

Decisions are logged: ``photo_stored``, ``photo_rejected_license``, ``photo_rejected``/``photo_skipped``.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from urllib.parse import quote, unquote, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from cain import db
from cain.config import pipeline_config, settings
from cain.fetch import robots, safe

logger = logging.getLogger(__name__)

__all__ = ["FilePage", "fetch_photo", "license_ok", "missing_ids", "parse_commons_page", "wiki_page_url"]

MAX_SIDE = 330  # Wikimedia serves only standard thumb widths (…250, 330, 500…; 400 is refused); 2× the 150px box
MAX_IMAGE_BYTES = 1_500_000
MAX_CREDIT = 200
MAX_HTML_BYTES = 3_000_000
ALLOWED_IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
ALLOWED_IMAGE_HOST = "upload.wikimedia.org"
# Commons file pages now render previews from thumb.wikimedia.org; the same file is on upload.wikimedia.org.
ALLOWED_IMAGE_HOSTS = (ALLOWED_IMAGE_HOST, "thumb.wikimedia.org")

_REJECTED_LICENSE = re.compile(r"\b(nc|nd|no[- ]deriv|non[- ]?commercial|fair[- ]?use|"
                               r"all rights reserved|restricted|unfree)\b", re.IGNORECASE)
_CC0 = re.compile(r"^(?:cc ?0|cc zero)(?:[\s-]*1(?:\.0+)?)?\b", re.IGNORECASE)
_PD = re.compile(r"^(?:public domain|pd)\b|^this image is in the public domain\b", re.IGNORECASE)
_SA = r"(?:share[\s-]*alike|sharealike|sa)"
_BY_SA = re.compile(rf"^(?:cc|creative commons)[\s-]+by[\s-]*[-–]?[\s-]*{_SA}[\s-]*(\d+(?:\.\d+)?)"
                    rf"|^(?:creative commons[\s-]*)?attribution[\s-]*[-–]?[\s-]*{_SA}[\s-]*(\d+(?:\.\d+)?)", re.IGNORECASE)
_BY = re.compile(rf"^(?:cc|creative commons)[\s-]+by(?! ?[-–]?[\s-]*{_SA}|[\s-]*(?:nc|nd|non|no))"
                 rf"[\s-]*(\d+(?:\.\d+)?)"
                 rf"|^(?:creative commons[\s-]*)?attribution(?! ?[\s-]*(?:share|nc|nd|non|no))"
                 rf"[\s-]*(\d+(?:\.\d+)?)", re.IGNORECASE)
_WIKI_HOST = re.compile(r"^(?:[a-z0-9-]+\.)?wikipedia\.org$", re.IGNORECASE)
_FILE_LINK = re.compile(r"/wiki/((?:File|Image|文件|檔案):[^/?#]+)", re.IGNORECASE)
_PHOTO_EXT = re.compile(r"\.(jpe?g|png|webp)$", re.IGNORECASE)
_ICON = re.compile(r"icon|symbol|edit-at-top|ambox|padlock|sysop|\.svg(?:$|[?/])", re.IGNORECASE)
_THUMB_SEG = re.compile(r"/(?:(\d+)px[-_])?(?P<name>[^/]*?\.(?:jpe?g|png|webp))(?:--[^/]*)?$", re.IGNORECASE)
_SECTION_LICENSE = re.compile(r"(cc ?0(?:\s*1(?:\.0)?)?|cc[\s-]*by(?:[\s-]*[\-–]?[\s-]*sa)?[\s-]*\d+(?:\.\d+)?"
                              r"|public domain|creative commons[\s-]*attribution(?:[\s-]*share[\s-]*alike)?"
                              r"[\s-]*\d+(?:\.\d+)?)", re.IGNORECASE)
_FILE_PREFIXES = ("file:", "image:", "文件:", "檔案:", "档案:")
_CREDIT_FALLBACK = "Via Wikimedia Commons, author not stated"


@dataclass(frozen=True)
class FilePage:
    """What a Commons file page says about one file."""

    file_name: str    # "Sample Founder.jpg" (no File: prefix)
    page_url: str     # https://commons.wikimedia.org/wiki/File:…
    license: str      # normalized: "CC0", "Public domain", "CC BY 4.0", "CC BY-SA 4.0"
    credit: str       # the author/attribution line as the page states it, plain text
    thumb_url: str    # ≤ MAX_SIDE px wide on ALLOWED_IMAGE_HOST


def _cfg() -> dict:
    return pipeline_config().get("entities", {}) or {}


def commons_base() -> str:
    """The Commons origin we read file pages from; tests point it at a local fixture server."""
    return str(_cfg().get("commons_base", "https://commons.wikimedia.org")).rstrip("/")


def license_ok(text: str | None) -> str | None:
    """The normalized licence name for Commons' own wording, or None when we may not reuse it."""
    text = re.sub(r"\s+", " ", (text or "")).strip().rstrip(".").strip()
    if not text or _REJECTED_LICENSE.search(text):
        return None
    low = text.casefold()
    if _CC0.match(low):
        return "CC0"
    if _PD.match(low):
        return "Public domain"
    m = _BY_SA.match(low)
    if m:
        return f"CC BY-SA {next(g for g in m.groups() if g)}"
    m = _BY.match(low)
    if m:
        return f"CC BY {next(g for g in m.groups() if g)}"
    return None


# ─────────────── eligibility ───────────────

def _background(row: dict) -> dict:
    profile = row.get("profile") or {}
    bg = profile.get("background")
    return bg if isinstance(bg, dict) else {}


def _configured_wiki_bases() -> list[str]:
    """Configured Wikipedia bases (tests route lookups to a fixture origin; usually unset)."""
    return [str(base).rstrip("/") for base in (_cfg().get("wikipedia_base", {}) or {}).values()]


def is_wikipedia_url(url: str) -> bool:
    """A public ``/wiki/`` article page — a Wikipedia language edition, or a configured test base."""
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return False
    parts = urlsplit(url)
    if any(url.startswith(f"{base}/wiki/") for base in _configured_wiki_bases()):
        return True
    return bool(_WIKI_HOST.match(parts.netloc)) and parts.path.startswith("/wiki/")


def wiki_page_url(row: dict) -> str | None:
    """The Wikipedia article page this entity's intro came from, when it did."""
    bg = _background(row)
    url = str(bg.get("source_url") or "")
    if not url:
        return None
    if row.get("status") == "approved" or bg.get("source_lang") in ("zh", "en"):
        return url if is_wikipedia_url(url) else None
    return None


def eligible(entity_id: str) -> str | None:
    """The Wikipedia page to read a photo from for this person, or None when they are not eligible."""
    with db.conn() as c:
        row = c.execute("SELECT kind, status, profile FROM entities WHERE id = %s", (entity_id,)).fetchone()
    if row is None or row["kind"] != "person":
        return None
    return wiki_page_url(dict(row))


def missing_ids(limit: int = 20) -> list[str]:
    """Eligible people we have no photo for yet (oldest profile first)."""
    with db.conn() as c:
        rows = c.execute("""
            SELECT e.id, e.kind, e.status, e.profile FROM entities e
              LEFT JOIN entity_photos p ON p.entity_id = e.id
             WHERE e.kind = 'person' AND p.entity_id IS NULL
             ORDER BY e.updated_at ASC LIMIT %s""", (limit,)).fetchall()
    return [r["id"] for r in rows if wiki_page_url(dict(r))]


# ─────────────── reading the two pages ───────────────

def _html(url: str) -> str | None:
    """A robots-checked HTML GET through the safe fetcher; None on any refusal or failure."""
    if not robots.allowed(url, user_agent=settings().user_agent):
        logger.info("photo_skipped", extra={"reason": "robots_disallowed", "url": url})
        return None
    try:
        result = safe.fetch(url, accept="text/html", max_bytes=MAX_HTML_BYTES)
    except safe.FetchError:
        return None
    if result.status != 200:
        return None
    return result.body.decode("utf-8", "replace")


def _name_from_link(href: str | None) -> str | None:
    m = _FILE_LINK.search(href or "")
    return unquote(m.group(1)) if m else None


def _name_from_thumb(src: str | None) -> str | None:
    """``…/thumb/a/ab/Sample_Founder.jpg/400px-Sample_Founder.jpg`` → ``Sample_Founder.jpg``."""
    m = _THUMB_SEG.search(unquote((src or "").split("?", 1)[0]))
    return m.group("name") if m else None


def _key(text: str) -> str:
    """Compare file names the way MediaWiki stores them: casefolded, spaces as underscores."""
    return (text or "").strip().casefold().replace(" ", "_")


def _clean_name(name: str | None) -> str | None:
    """``File:Sample Founder.jpg`` → ``Sample Founder.jpg``; only photo-like files qualify."""
    if not name:
        return None
    name = re.sub(r"\s+", " ", name.strip()).strip()
    for prefix in _FILE_PREFIXES:
        if name.casefold().startswith(prefix):
            name = name[len(prefix):].strip()
            break
    if not name or "/" in name or not _PHOTO_EXT.search(name) or _ICON.search(name.casefold()):
        return None
    return name


def infobox_file_name(html: str) -> str | None:
    """The ``File:`` name of the image in a Wikipedia article's infobox, or None when there is none."""
    tree = LexborHTMLParser(html)
    for box in tree.css(".infobox") or tree.css("#infobox"):
        for anchor in box.css("a[href]"):  # current parser output wraps the image in a /wiki/File:… link
            name = _clean_name(_name_from_link(anchor.attributes.get("href")))
            if name:
                return name
        for img in box.css("img"):  # older markup: the resource attribute, or the file name in the thumb URL
            src = img.attributes.get("src") or ""
            if _ICON.search(src.casefold()):
                continue
            name = _clean_name(_name_from_link(img.attributes.get("resource"))) or \
                _clean_name(_name_from_thumb(src))
            if name:
                return name
    return None


def _licensing_section(html: str) -> str:
    """The text of the first section whose heading says Licensing/Copyright (MediaWiki gives the heading no
    stable wrapper class we can lean on, so this cuts the raw HTML between headings)."""
    heading = re.search(r"<h[23][^>]*>(?:(?!</h[23]>).)*?(?:licens|copyright|版权)"
                        r"(?:(?!</h[23]>).)*?</h[23]>", html, re.IGNORECASE | re.DOTALL)
    if heading is None:
        return ""
    rest = html[heading.end():]
    stop = re.search(r"<h[23][^>]*>", rest)
    section = rest[: stop.start()] if stop else rest
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", section)).strip()[:1500]


def _licences_and_credit(tree: LexborHTMLParser, html: str) -> tuple[list[str], str]:
    """Every licence the file page states machine-readably, plus the credit line it gives."""
    found: list[str] = []
    for cls in ("licensetpl_short", "licensetpl_long"):
        for node in tree.css(f".{cls}"):
            text = re.sub(r"\s+", " ", node.text(deep=True)).strip()
            if text and text not in found:
                found.append(text)
    if not found:  # no licence template: the human-readable "Licensing" section, when there is one
        found.extend(m.group(1) for m in _SECTION_LICENSE.finditer(_licensing_section(html)))
    credit = ""
    for node in tree.css(".licensetpl_attr, #fileinfotpl_aut, .fileinfotpl_aut, .fileinfotpl_author"):
        # The information template's "Author" cell is a label; the name is in the cell beside it.
        if (node.attributes.get("id") or "") == "fileinfotpl_aut" and node.next is not None:
            value = node.next
            while value is not None and value.tag not in ("td", "th"):
                value = value.next
            node = value or node
        credit = re.sub(r"\s+", " ", node.text(deep=True)).strip()
        if credit and credit.lower() != "author":
            break
        credit = ""
    return found, credit


def _resize(src: str) -> str | None:
    """The canonical ≤ ``MAX_SIDE`` px thumbnail URL on upload.wikimedia.org for a Commons image URL.

    Accepts a thumb URL (``…/thumb/a/af/Name.jpg/500px-Name.jpg``, on either Wikimedia image host) or an original
    (``…/commons/a/af/Name.jpg``); tracking query strings are dropped. Never asks for more than the shown width.
    """
    parts = urlsplit(src)
    path = parts.path
    m = re.match(r"^(?P<root>(?:/[^/]+)*?/wikipedia/[^/]+)/thumb/(?P<hash>[0-9a-f]/[0-9a-f]{2})/(?P<name>[^/]+)/"
                 r"(?:(?P<w>\d+)px-)[^/]+$", path)
    if m:
        width = min(int(m.group("w")), MAX_SIDE)
    else:
        m = re.match(r"^(?P<root>(?:/[^/]+)*?/wikipedia/[^/]+)/(?P<hash>[0-9a-f]/[0-9a-f]{2})/(?P<name>[^/]+)$", path)
        if not m:
            return None
        width = MAX_SIDE
    name = m.group("name")
    # The preview host serves the same files as the upload host; any other host (a test server) is kept.
    host = ALLOWED_IMAGE_HOST if parts.netloc == "thumb.wikimedia.org" else parts.netloc
    return f"{parts.scheme or 'https'}://{host}{m.group('root')}/thumb/{m.group('hash')}/{name}/{width}px-{name}"


def _thumb_url(tree: LexborHTMLParser, file_name: str, page_url: str) -> str | None:
    """The ≤400px image on Wikimedia's file host for this file, or None."""
    candidates: list[str] = []
    for sel in ("#file img", ".fullImageLink img", ".file img", "#mw-content-text img"):
        candidates.extend(node.attributes.get("src") or node.attributes.get("data-src") or ""
                          for node in tree.css(sel))
        if any(candidates):
            break
    for src in candidates:
        if not src:
            continue
        url = urljoin(page_url, f"https:{src}" if src.startswith("//") else src)
        parts = urlsplit(url)
        if parts.netloc not in ALLOWED_IMAGE_HOSTS and not settings().fetch_allow_private:
            continue
        path = _key(unquote(parts.path))
        if _ICON.search(path) or not _PHOTO_EXT.search(path) or _key(file_name) not in path:
            continue
        sized = _resize(url)
        if sized:
            return sized
    return None


def parse_commons_page(html: str, *, file_name: str, page_url: str) -> FilePage | None:
    """Licence, credit and thumbnail from a Commons file page; None when the licence is not reusable."""
    tree = LexborHTMLParser(html)
    licences, credit = _licences_and_credit(tree, html)
    stated = " | ".join(licences)[:300]
    # A non-commercial / no-derivatives / fair-use offer anywhere on the page rules the file out, even
    # beside a free licence: we are not the reader who can tell which one the uploader meant.
    if licences and any(_REJECTED_LICENSE.search(text) for text in licences):
        logger.info("photo_rejected_license", extra={"file": file_name, "url": page_url, "stated": stated})
        return None
    # A dual-licensed file (CC BY-SA and GFDL) is fine under the licence we can name and honour.
    named = [name for name in (license_ok(text) for text in licences) if name]
    if not named:
        logger.info("photo_rejected_license", extra={"file": file_name, "url": page_url,
                                                     "stated": stated or "no machine-readable licence"})
        return None
    thumb = _thumb_url(tree, file_name, page_url)
    if thumb is None:
        logger.info("photo_rejected", extra={"file": file_name, "url": page_url, "reason": "no thumbnail"})
        return None
    credit = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", credit)).strip(" -:") or _CREDIT_FALLBACK
    return FilePage(file_name=file_name, page_url=page_url, license=named[0],
                    credit=credit[:MAX_CREDIT], thumb_url=thumb)


def commons_file_page(file_name: str) -> FilePage | None:
    """Read one Commons file page."""
    url = f"{commons_base()}/wiki/File:{quote(file_name, safe=':')}"
    html = _html(url)
    return parse_commons_page(html, file_name=file_name, page_url=url) if html else None


# ─────────────── download and store ───────────────

def _image_type(body: bytes) -> str | None:
    """What the bytes actually are — never trust the header alone."""
    if body[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if body[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    return None


def _dimensions(body: bytes, mime: str) -> tuple[int | None, int | None]:
    """Width and height straight from the image header; (None, None) when we cannot read them."""
    try:
        if mime == "image/png":
            return int.from_bytes(body[16:20], "big"), int.from_bytes(body[20:24], "big")
        if mime == "image/jpeg":
            i = 2
            while i < len(body) - 9 and body[i] == 0xFF:
                marker, length = body[i + 1], int.from_bytes(body[i + 2:i + 4], "big")
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    return int.from_bytes(body[i + 7:i + 9], "big"), int.from_bytes(body[i + 5:i + 7], "big")
                i += 2 + length
        if mime == "image/webp" and body[12:16] in (b"VP8 ", b"VP8L"):
            return None, None
    except (IndexError, ValueError):
        return None, None
    return None, None


def _image(url: str) -> tuple[bytes, str] | None:
    """Photo bytes and their type, or None (refused, wrong type, oversized — safe.fetch bounds the size)."""
    if not robots.allowed(url, user_agent=settings().user_agent):
        logger.info("photo_skipped", extra={"reason": "robots_disallowed", "url": url})
        return None
    try:
        result = safe.fetch(url, accept=",".join(ALLOWED_IMAGE_TYPES), max_bytes=MAX_IMAGE_BYTES)
    except safe.FetchError as exc:
        logger.info("photo_rejected", extra={"url": url, "reason": f"fetch failed ({exc.error_class})"})
        return None
    ctype = (result.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if result.status != 200 or ctype not in ALLOWED_IMAGE_TYPES:
        logger.info("photo_rejected", extra={"url": url, "reason": f"content type {ctype or 'none'}"})
        return None
    if _image_type(result.body) != ctype:
        logger.info("photo_rejected", extra={"url": url, "reason": "body does not match content type"})
        return None
    return result.body, ctype


def _store(entity_id: str, page: FilePage, body: bytes, mime: str) -> None:
    width, height = _dimensions(body, mime)
    with db.conn() as c:
        c.execute("""
            INSERT INTO entity_photos (entity_id, bytes, mime, width, height, license, credit, file_page_url)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (entity_id) DO UPDATE SET bytes = EXCLUDED.bytes, mime = EXCLUDED.mime,
                   width = EXCLUDED.width, height = EXCLUDED.height, license = EXCLUDED.license,
                   credit = EXCLUDED.credit, file_page_url = EXCLUDED.file_page_url, fetched_at = now()
            """, (entity_id, body, mime, width, height, page.license, page.credit, page.page_url))


def fetch_photo(entity_id: str) -> dict:
    """Find, licence-check, fetch and store a Commons photo for one person; returns the decision.

    Never raises for a refusal or a failed fetch, so callers may run it after attaching a background
    without putting their job at risk.
    """
    url = eligible(entity_id)
    if url is None:
        return {"entity_id": entity_id, "decision": "ineligible"}
    with db.conn() as c:
        if c.execute("SELECT 1 FROM entity_photos WHERE entity_id = %s", (entity_id,)).fetchone():
            return {"entity_id": entity_id, "decision": "already_stored"}
    html = _html(url)
    if html is None:
        return {"entity_id": entity_id, "decision": "page_unreadable", "wiki": url}
    file_name = infobox_file_name(html)
    if file_name is None:
        logger.info("photo_rejected", extra={"entity_id": entity_id, "reason": "no infobox image", "wiki": url})
        return {"entity_id": entity_id, "decision": "no_infobox_image", "wiki": url}
    page = commons_file_page(file_name)
    if page is None:
        return {"entity_id": entity_id, "decision": "license_or_thumb_rejected", "file": file_name}
    fetched = _image(page.thumb_url)
    if fetched is None:
        return {"entity_id": entity_id, "decision": "download_failed", "file": file_name}
    body, mime = fetched
    _store(entity_id, page, body, mime)
    logger.info("photo_stored", extra={"entity_id": entity_id, "file": page.file_name,
                                       "license": page.license, "url": page.page_url})
    return {"entity_id": entity_id, "decision": "stored", "license": page.license, "mime": mime,
            "bytes": len(body), "file_page_url": page.page_url, "credit": page.credit}
