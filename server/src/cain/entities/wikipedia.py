"""Wikipedia lookups for entity backgrounds (D-030), with cached hits and misses.

Wikipedia's robots.txt disallows ``/w/`` and ``/api/`` (the query and REST APIs) for automated clients but
allows ``/wiki/<title>`` article pages, so we read the public article page — the same thing a reader sees —
through the SSRF-safe fetcher, after a robots check. Only the lead paragraph is kept. Disambiguation pages
("张伟 may refer to…") never produce a Page: a shared name must not attach someone else's biography (ENT-01).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from urllib.parse import quote

from psycopg.types.json import Jsonb
from selectolax.lexbor import LexborHTMLParser

from cain import db
from cain.config import pipeline_config, settings
from cain.fetch import robots, safe
from cain.jobs.runner import TransientError

__all__ = ["Page", "lookup", "parse_article"]

MIN_EXTRACT = 40
MAX_EXTRACT = 1200
_FOOTNOTE = re.compile(r"\[(?:\d+|注 ?\d+|note \d+|[a-z])\]")
_DISAMBIG_CATEGORY = re.compile(r'"wgCategories":\[[^\]]*(?:消歧义|消歧義|Disambiguation pages|Human name disambiguation)')


@dataclass(frozen=True)
class Page:
    lang: str
    title: str
    url: str
    extract: str


def _cfg() -> dict:
    return pipeline_config().get("entities", {}) or {}


def _base(lang: str) -> str:
    bases = _cfg().get("wikipedia_base", {}) or {}
    return str(bases.get(lang) or f"https://{lang}.wikipedia.org").rstrip("/")


def parse_article(html: str, *, lang: str, fallback_url: str) -> Page | None:
    """The lead paragraph of a Wikipedia article page, or None for disambiguation/empty pages."""
    if _DISAMBIG_CATEGORY.search(html) or 'id="disambigbox"' in html:
        return None
    tree = LexborHTMLParser(html)
    heading = tree.css_first("#firstHeading")
    canonical = tree.css_first("link[rel=canonical]")
    title = heading.text(deep=True).strip() if heading else ""
    url = (canonical.attributes.get("href") if canonical else None) or fallback_url
    paragraphs: list[str] = []
    for p in tree.css(".mw-parser-output > p"):
        if "mw-empty-elt" in (p.attributes.get("class") or ""):
            continue
        text = _FOOTNOTE.sub("", p.text(deep=True)).strip()
        if text:
            paragraphs.append(re.sub(r"\s+", " ", text))
        if sum(len(x) for x in paragraphs) >= MAX_EXTRACT or len(paragraphs) >= 2:
            break
    extract = " ".join(paragraphs)[:MAX_EXTRACT]
    if not title or len(extract) < MIN_EXTRACT:
        return None
    return Page(lang=lang, title=title, url=str(url), extract=extract)


def _cached(name: str, lang: str) -> tuple[bool, Page | None]:
    cfg = _cfg()
    with db.conn() as c:
        row = c.execute(
            "SELECT result FROM entity_lookups WHERE name = %s AND lang = %s AND fetched_at > now() - "
            "(CASE WHEN result IS NULL THEN %s ELSE %s END * interval '1 day')",
            (name, lang, int(cfg.get("negative_cache_days", 7)), int(cfg.get("cache_days", 30))),
        ).fetchone()
    if row is None:
        return False, None
    return True, (Page(**row["result"]) if row["result"] else None)


def _store(name: str, lang: str, page: Page | None) -> None:
    with db.conn() as c:
        c.execute(
            "INSERT INTO entity_lookups (name, lang, result) VALUES (%s, %s, %s) "
            "ON CONFLICT (name, lang) DO UPDATE SET result = EXCLUDED.result, fetched_at = now()",
            (name, lang, Jsonb(asdict(page)) if page else None),
        )


def _lookup(name: str, lang: str) -> Page | None:
    name = name.strip()
    if not name:
        return None
    hit, page = _cached(name, lang)
    if hit:
        return page
    url = f"{_base(lang)}/wiki/{quote(name.replace(' ', '_'), safe='')}"
    if not robots.allowed(url, user_agent=settings().user_agent):
        return None  # not cached: a robots change should be picked up on the next try
    try:
        result = safe.fetch(url, accept="text/html", max_bytes=3_000_000)
    except safe.FetchError as exc:
        if exc.error_class in ("permanent", "rights"):  # 404 = no such article
            _store(name, lang, None)
            return None
        raise TransientError(f"wikipedia lookup failed: {exc}") from exc
    page = parse_article(result.body.decode("utf-8", "replace"), lang=lang, fallback_url=url)
    _store(name, lang, page)
    return page


def lookup(name_zh: str | None, name_en: str | None = None) -> Page | None:
    """Chinese Wikipedia by the name as written, then English Wikipedia by the English name."""
    page = _lookup(name_zh, "zh") if name_zh else None
    return page or (_lookup(name_en, "en") if name_en else None)
