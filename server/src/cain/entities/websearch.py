"""Web search for entity backgrounds (D-031), through the app's own private SearXNG (JSON API).

``CAIN_SEARCH_URL`` points at the in-cluster SearXNG (home-k8s ``chinese-ai-news-search``); empty disables search
(tests, offline demo). The service is a fixed operator-configured internal URL, not fetched content, so it is
called directly rather than through the SSRF-safe fetcher. Results — title, URL and the engine's snippet — are
untrusted text that only ever reaches the model inside delimiters. Answers (and empty answers) are cached in
``entity_lookups`` under ``lang = 'web'`` so a backfill never repeats a query.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

import httpx
from psycopg.types.json import Jsonb

from cain import db
from cain.config import pipeline_config, settings
from cain.jobs.runner import TransientError

__all__ = ["Result", "search"]

logger = logging.getLogger(__name__)
_CACHE_LANG = "web"
_pace_lock = threading.Lock()
_last_query_at = 0.0


@dataclass(frozen=True)
class Result:
    title: str
    url: str
    snippet: str


def _cfg() -> dict:
    return pipeline_config().get("entities", {}) or {}


def _cached(query: str) -> list[Result] | None:
    cfg = _cfg()
    with db.conn() as c:
        row = c.execute(
            "SELECT result FROM entity_lookups WHERE name = %s AND lang = %s AND fetched_at > now() - "
            "(CASE WHEN result = '[]'::jsonb THEN %s ELSE %s END * interval '1 day')",
            (query, _CACHE_LANG, int(cfg.get("negative_cache_days", 7)), int(cfg.get("cache_days", 30))),
        ).fetchone()
    if row is None or not isinstance(row["result"], list):
        return None
    return [Result(**r) for r in row["result"]]


def _store(query: str, results: list[Result]) -> None:
    with db.conn() as c:
        c.execute(
            "INSERT INTO entity_lookups (name, lang, result) VALUES (%s, %s, %s) "
            "ON CONFLICT (name, lang) DO UPDATE SET result = EXCLUDED.result, fetched_at = now()",
            (query, _CACHE_LANG, Jsonb([asdict(r) for r in results])),
        )


def search(query: str, *, limit: int | None = None) -> list[Result]:
    """Top web results for ``query`` (cached); [] when search is not configured or nothing matched."""
    query = " ".join(query.split())
    base = settings().search_url.rstrip("/")
    if not query or not base:
        return []
    limit = limit or int(_cfg().get("search_results", 6))
    cached = _cached(query)
    if cached is not None:
        return cached[:limit]
    # The engines behind SearXNG rate-limit bursts (Brave suspends us): space queries out across worker threads.
    global _last_query_at
    with _pace_lock:
        wait = float(_cfg().get("search_min_interval_s", 4)) - (time.monotonic() - _last_query_at)
        if wait > 0:
            time.sleep(wait)
        _last_query_at = time.monotonic()
    try:
        resp = httpx.get(f"{base}/search", params={"q": query, "format": "json"}, timeout=20.0,
                         headers={"User-Agent": settings().user_agent})
    except httpx.HTTPError as exc:
        raise TransientError(f"web search failed: {exc}") from exc
    if resp.status_code >= 500 or resp.status_code == 429:
        raise TransientError(f"web search returned {resp.status_code}")
    if resp.status_code != 200:
        logger.warning("web_search_rejected", extra={"status": resp.status_code})
        return []
    data = resp.json() or {}
    seen: set[str] = set()
    results: list[Result] = []
    for item in data.get("results") or []:
        url, title = str(item.get("url") or ""), " ".join(str(item.get("title") or "").split())
        parts = urlsplit(url)
        # Some engines hand back their own redirect stubs ("http:///go/v1/…"): no host, no use as a citation.
        if parts.scheme not in ("https", "http") or "." not in (parts.hostname or "") or url in seen or not title:
            continue
        seen.add(url)
        results.append(Result(title=title[:200], url=url[:500],
                              snippet=" ".join(str(item.get("content") or "").split())[:400]))
        if len(results) >= 10:
            break
    if not results and data.get("unresponsive_engines"):
        # Engines throttled or CAPTCHA'd us: "nothing found" would be a lie, so don't cache it.
        logger.warning("web_search_unanswered", extra={"engines": data.get("unresponsive_engines")})
        return []
    _store(query, results)
    return results[:limit]
