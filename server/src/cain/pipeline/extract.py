"""``extract``: fetch (or take feed body), segment, and store an immutable revision (ING-03/06).

Order of business:

1. **Rights first** — a ``link_only`` source or one that forbids model processing never has its
   body fetched or stored at all: the revision is ``title_only`` with ``stored_text = false``.
2. **robots** — if the URL is disallowed, we keep the feed excerpt (never the page) and mark the
   revision ``extraction_status = blocked``, then raise ``RightsDenied`` so the job is not retried.
3. **Extraction** — segments → ``content_hash`` dedupe (AC-01: identical content never creates a
   second revision), ``simhash`` near-duplicate relation, and a pointer update.
4. **Supersession** — a genuinely new revision marks the *previous* revision's summaries and
   translations ``superseded`` (PROV-04 / AC-03); nothing silently keeps serving old derived text.
5. **Published date** — when the feed did not carry one, the page is asked directly, in a fixed
   order (``article:published_time`` → named date meta → ``<time>`` in article/main → JSON-LD
   ``datePublished`` → trafilatura) and the winner is recorded in ``raw_meta.published_at_source``.
   Still nothing? The date stays NULL — discovery time is never laundered into publication time
   (ING-05).

Revision rows and segments are written in one transaction; source health / job-visible side effects
are separate so a failure can't leave a half-built revision.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, NoReturn

import psycopg
from psycopg.types.json import Jsonb
from selectolax.lexbor import LexborHTMLParser

from cain import db, ids, log
from cain.config import pipeline_config
from cain.extract.boilerplate import feed_body_truncated
from cain.extract.extract import ExtractResult, Segment, extract_article
from cain.extract.fingerprint import hamming, normalize_text, sha256_text, simhash64
from cain.fetch import robots
from cain.fetch.safe import FetchError, fetch
from cain.jobs import queue
from cain.jobs.runner import PermanentError, RightsDenied, TransientError, register
from cain.pipeline import state
from cain.sources import registry as source_registry
from cain.sources.adapters.base import (
    MAX_PARSE_DEPTH,
    MAX_PARSE_TAGS,
    markup_within_limits,
    parse_date,
    sanitize_text,
)

logger = log.get("pipeline.extract")

__all__ = ["handle", "resolve_published_at"]

PARSER_VERSION = "extract-1"
MIN_BODY_CHARS = 200  # below this the page is a stub; prefer a longer feed excerpt
NEARDUP_WINDOW_DAYS = 14
NEARDUP_CANDIDATE_CAP = 2000
NEARDUP_THRESHOLD = 6  # differing bits, as in cain.extract.fingerprint.near_duplicate
#: SEC-02: a body whose declared type is not one of these is not an article page — parsing a PDF
#: or an image as HTML would invent content out of binary noise.
TEXT_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")


def _content_type(headers: dict[str, str]) -> str:
    """The media type of a response, without parameters ('text/html; charset=utf-8' → 'text/html')."""
    raw = str((headers or {}).get("content-type") or "")
    return raw.split(";", 1)[0].strip().lower()


def _content_allowed(headers: dict[str, str]) -> bool:
    return _content_type(headers) in TEXT_CONTENT_TYPES


def _unparseable_reason(html: str) -> str | None:
    """Why this markup may not be handed to a parser (None means it may).

    Same rule as the adapters (``MAX_PARSE_DEPTH``): a page of 200 000 nested ``<div>`` takes
    quadratic time in Lexbor and would pin a worker for minutes, with retries making it a standing
    denial of service. Such a page is recorded as ``unsupported`` and the feed text is used.
    """
    if markup_within_limits(html):
        return None
    return (f"markup exceeds the parser limits ({len(html)} chars; "
            f"depth>{MAX_PARSE_DEPTH} or elements>{MAX_PARSE_TAGS})")


# ───────────────────── published date (ING-05; ADR 0005) ─────────────────────
#: the places a page may declare its own publication date, in the order we trust them. The name of
#: the one that worked is stored in ``article_revisions.raw_meta.published_at_source`` so "source
#: published unknown" can be explained instead of guessed at.
DATE_FEED = "feed"
DATE_META_PUBLISHED_TIME = "meta_article_published_time"
DATE_META_NAMED = "meta_named_date"
DATE_TIME_ELEMENT = "time_in_article_or_main"
DATE_JSON_LD = "json_ld_datePublished"
DATE_TRAFILATURA = "trafilatura"

_META_PUBLISHED_TIME = "meta[property='article:published_time']"
_META_NAMED = "meta[name=pubdate], meta[name=publishdate], meta[name=date], meta[name=publication-date]"
#: JSON-LD nodes worth believing a date from, by @type keyword (ING-05: never invent one)
_LD_ARTICLE_TYPES = ("article", "posting", "review", "webpage")
#: a script block bigger than this is not metadata, and a JSON document nested deeper than this is
#: not either (SEC-02: untrusted structure must not cost unbounded time or stack)
MAX_JSONLD_CHARS = 200_000
_LD_MAX_DEPTH = 60


def _content_values(tree: LexborHTMLParser, selector: str) -> list[str]:
    out: list[str] = []
    for node in tree.css(selector):
        value = str((node.attrs or {}).get("content") or "").strip()
        if value:
            out.append(value)
    return out


def _time_values(tree: LexborHTMLParser) -> list[str]:
    """``<time datetime=…>`` inside the page's own ``<article>``/``<main>`` — not sidebar or nav noise."""
    container = tree.css_first("article") or tree.css_first("main")
    if container is None:
        return []
    out: list[str] = []
    for node in container.css("time[datetime]"):
        value = str((node.attrs or {}).get("datetime") or "").strip()
        if value:
            out.append(value)
    return out


def _ld_nodes(data: Any, _depth: int = 0) -> list[dict[str, Any]]:
    """Every object in a JSON-LD document, ``@graph``/array nesting flattened, in document order.

    Depth-capped: the document is untrusted, and a 100 000-level array would otherwise take the
    recursion limit down with it.
    """
    nodes: list[dict[str, Any]] = []
    if _depth > _LD_MAX_DEPTH:
        return nodes
    if isinstance(data, dict):
        nodes.append(data)
        for key in ("@graph", "mainEntity", "itemListElement"):
            nodes.extend(_ld_nodes(data.get(key), _depth + 1))
        for value in data.values():
            if isinstance(value, list):
                nodes.extend(_ld_nodes(value, _depth + 1))
    elif isinstance(data, list):
        for item in data:
            nodes.extend(_ld_nodes(item, _depth + 1))
    return nodes


def _jsonld_values(tree: LexborHTMLParser) -> list[str]:
    """``datePublished`` values from JSON-LD blocks; article-typed nodes first (never a guess)."""
    preferred: list[str] = []
    other: list[str] = []
    for node in tree.css('script[type="application/ld+json"], script[type="application/ld+json; charset=utf-8"]'):
        raw = (node.text() or "").strip()
        if not raw or len(raw) > MAX_JSONLD_CHARS:
            continue  # a malformed or absurdly large block is not evidence of anything
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            continue  # a hostile nesting depth is a refusal to say anything, not a crash
        try:
            nodes = _ld_nodes(data)
        except RecursionError:  # pragma: no cover - json already refuses to build such a tree
            continue
        for obj in nodes:
            value = obj.get("datePublished")
            if not isinstance(value, str) or not value.strip():
                continue
            ld_type = str(obj.get("@type") or "").lower()
            bucket = preferred if any(t in ld_type for t in _LD_ARTICLE_TYPES) else other
            if value.strip() not in bucket:
                bucket.append(value.strip())
    return [*preferred, *other]


def resolve_published_at(html: str, article: dict[str, Any],
                         extracted: ExtractResult | None = None) -> tuple[datetime | None, str | None, str | None]:
    """The article's publication date plus where it came from: ``(when, raw, source)``.

    A date the feed already carried wins (the poller read the source's own field). Otherwise the
    page is asked directly, in the order the owner specified: ``article:published_time``,
    ``pubdate``/``publishdate``/``date`` meta, ``<time datetime>`` inside article/main, JSON-LD
    ``datePublished``, trafilatura's date. Nothing parses → ``(None, None, None)``: an unknown date
    stays NULL in ``articles.published_at`` and is never replaced by discovery time (ING-05).
    """
    if article.get("published_at") is not None:
        raw = article.get("published_at_raw")
        return article["published_at"], (str(raw) if raw else None), DATE_FEED

    candidates: list[tuple[str, str]] = []
    try:
        tree = LexborHTMLParser(html or "")
    except Exception:  # noqa: BLE001 - an unparseable page simply declares nothing
        tree = None
    if tree is not None:
        candidates += [(DATE_META_PUBLISHED_TIME, v) for v in _content_values(tree, _META_PUBLISHED_TIME)]
        candidates += [(DATE_META_NAMED, v) for v in _content_values(tree, _META_NAMED)]
        candidates += [(DATE_TIME_ELEMENT, v) for v in _time_values(tree)]
        candidates += [(DATE_JSON_LD, v) for v in _jsonld_values(tree)]
    if extracted is not None and (extracted.published_at_raw or "").strip():
        candidates.append((DATE_TRAFILATURA, extracted.published_at_raw.strip()))

    for source, raw in candidates:
        try:
            when = parse_date(raw)
        except FetchError:  # pragma: no cover - parse_date only raises for a bad tz override
            continue
        if when is not None:
            return when, raw, source
    return None, None, None


def _now() -> datetime:
    return datetime.now(UTC)


def revision_title(feed_title: str | None, page_title: str | None) -> str:
    """The story's headline: the feed/list item's own title first, the page's <title> only as a fallback (D-036).

    A page <title> is often the site's name ("OSCHINA - 开源 × AI · 开发者生态社区" on every OSCHINA story) or the
    headline plus " - 智东西"; summarize translated that as the English headline on 64 live stories.
    """
    feed = (feed_title or "").strip()
    return feed or (page_title or "").strip()


def _load(job: queue.Job) -> tuple[dict[str, Any], dict[str, Any]]:
    article_id = job.payload.get("article_id")
    if not article_id:
        raise PermanentError("extract payload needs article_id")
    with db.conn() as c:
        article = c.execute(
            """
            SELECT id, source_id, canonical_url, original_title, author_name, published_at,
                   feed_summary, language, status, current_revision_id
            FROM articles WHERE id = %s
            """,
            (article_id,),
        ).fetchone()
    if article is None:
        raise PermanentError(f"unknown article {article_id}")
    source = source_registry.get_source(article["source_id"])
    if source is None:  # FK makes this unreachable unless the source was deleted mid-flight
        raise PermanentError(f"article {article_id} has no source {article['source_id']}")
    return dict(article), source


def _rights_revision(article: dict, source: dict, reason: str) -> str:
    """Store a title-only revision (no body text at all) and hand the article to screening."""
    title = article["original_title"]
    content_hash = sha256_text(normalize_text(title))
    existing = _existing_revision_id(article["id"], content_hash)
    if existing is not None:  # re-running extract must not stack identical revisions (AC-01)
        with db.conn() as c:
            c.execute("UPDATE articles SET current_revision_id = %s, updated_at = now() "
                      "WHERE id = %s", (existing, article["id"]))
            _mark_extracted(c, article["id"])
        _enqueue_screen(article["id"], existing, source)
        return existing
    revision_id = _insert_revision(
        article, source, scope="title_only", status="ok", stored_text=False,
        title=title, segments=[], content_hash=content_hash, simhash=None, reason=reason,
    )
    with db.conn() as c:
        c.execute("UPDATE articles SET current_revision_id = %s, updated_at = now() "
                  "WHERE id = %s", (revision_id, article["id"]))
        _mark_extracted(c, article["id"])
    _enqueue_screen(article["id"], revision_id, source)
    return revision_id


def _robots_blocked_revision(article: dict, source: dict, *, url: str, reason: str,
                            status: int | None = None) -> NoReturn:
    """Keep the feed text, mark the revision blocked, and stop the job (no body was used)."""
    excerpt = article.get("feed_summary")
    scope = "feed_excerpt" if excerpt else "title_only"
    segments = [{"kind": "p", "text": excerpt}] if excerpt else []
    content_hash = sha256_text(normalize_text(excerpt or article["original_title"]))
    if _existing_revision_id(article["id"], content_hash) is None:
        _insert_revision(article, source, scope=scope, status="blocked", stored_text=True,
                         title=article["original_title"], segments=segments,
                         content_hash=content_hash, simhash=None, reason=reason)
    with db.conn() as c:
        state.transition(c, article["id"], "blocked", "robots disallowed")
    logger.info("robots disallowed for the article URL", extra={"article_id": article["id"],
                                                                "http_status": status, "reason": reason})
    raise RightsDenied(f"robots disallowed for {url}")


def _feed_only_revision(article: dict, source: dict, *, status: str, reason: str) -> dict[str, Any]:
    """Revise from what the *feed* gave us when the page body could not be used (SEC-02).

    The article stays in the pipeline with the source's own excerpt (or just its title) and the
    revision records why the page was never read; nothing is inferred from bytes we cannot parse.
    """
    excerpt = article.get("feed_summary")
    scope = "feed_excerpt" if excerpt else "title_only"
    segments = [{"kind": "p", "text": excerpt}] if excerpt else []
    content_hash = sha256_text(normalize_text(excerpt or article["original_title"]))
    revision_id = _existing_revision_id(article["id"], content_hash)
    if revision_id is None:
        revision_id = _insert_revision(article, source, scope=scope, status=status,
                                      stored_text=bool(excerpt), title=article["original_title"],
                                      segments=segments, content_hash=content_hash, simhash=None,
                                      reason=reason)
    with db.conn() as c:
        c.execute("UPDATE articles SET current_revision_id = %s, updated_at = now() WHERE id = %s",
                  (revision_id, article["id"]))
        _mark_extracted(c, article["id"])
    _enqueue_screen(article["id"], revision_id, source)
    logger.info("page body unusable; continuing from the feed text",
                extra={"article_id": article["id"], "revision_id": revision_id,
                       "extraction_status": status})
    return {"revision_id": revision_id, "scope": scope, "extraction_status": status, "reason": reason}


def _teaser_revision(article: dict, source: dict, teaser_html: str, *, url: str,
                     reason: str) -> dict[str, Any]:
    """The feed's teaser as a ``feed_excerpt`` revision (D-036): kept and screened, never full text."""
    if _unparseable_reason(teaser_html) is not None:
        return _feed_only_revision(article, source, status="unsupported", reason="feed teaser unparseable")
    extracted = extract_article(teaser_html, url, feed_title=article["original_title"])
    segments = extracted.segments
    if not segments:
        return _feed_only_revision(article, source, status="ok", reason=reason)
    content_hash = sha256_text(normalize_text(extracted.text))
    revision_id = _existing_revision_id(article["id"], content_hash)
    if revision_id is None:
        revision_id = _insert_revision(article, source, scope="feed_excerpt", status="ok",
                                      stored_text=True,
                                      title=revision_title(article["original_title"], extracted.title),
                                      segments=segments, content_hash=content_hash, simhash=None,
                                      reason=reason, origin="feed", language=extracted.language)
    with db.conn() as c:
        c.execute("UPDATE articles SET current_revision_id = %s, updated_at = now() WHERE id = %s",
                  (revision_id, article["id"]))
        _mark_extracted(c, article["id"])
    _enqueue_screen(article["id"], revision_id, source)
    logger.info("feed body is a teaser; kept as an excerpt",
                extra={"article_id": article["id"], "revision_id": revision_id, "reason": reason})
    return {"revision_id": revision_id, "scope": "feed_excerpt", "reason": reason}


def _insert_revision(article: dict, source: dict, *, scope: str, status: str, stored_text: bool,
                     title: str, segments: list[Segment] | list[dict[str, str]],
                     content_hash: str, simhash: int | None, reason: str | None,
                     published_raw: str | None = None, origin: str = "page",
                     language: str | None = None,
                     published_source: str | None = None) -> str:
    """Create revision + segments in one transaction; returns the new revision id.

    Title, every segment and the raw date string pass through :func:`sanitize_text` here: this is the
    single place page/feed text reaches the database, and Postgres rejects a NUL byte outright, so one
    hostile 0x00 would otherwise fail the whole transaction (and the article with it).
    """
    revision_id = ids.new_id("rev")
    title = sanitize_text(title) or ""
    published_raw = sanitize_text(published_raw)
    rights_decision = {
        "basis": source.get("rights_basis") or "unknown",
        "source_mode": source.get("rights_mode"),
        "allow_model_processing": bool(source.get("allow_model_processing")),
        "decided_at": _now().isoformat(timespec="seconds"),
    }
    if reason:
        rights_decision["note"] = reason
    raw_meta: dict[str, Any] = {"url": article["canonical_url"], "origin": origin,
                                "segments": len(segments), "language": language}
    if published_raw:
        raw_meta["published_at_raw"] = published_raw
    if published_source:
        # Which date rule produced articles.published_at ("source published unknown" must not happen
        # silently — ING-05 / ADR 0005).
        raw_meta["published_at_source"] = published_source
    with db.conn() as c:
        ordinal = c.execute(
            "SELECT COALESCE(max(ordinal), 0) + 1 AS n FROM article_revisions WHERE article_id = %s",
            (article["id"],),
        ).fetchone()["n"]
        c.execute(
            """
            INSERT INTO article_revisions (id, article_id, ordinal, content_hash, simhash, title,
                                           extraction_scope, extraction_status, parser_version,
                                           rights_mode, rights_decision, stored_text, raw_meta)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (revision_id, article["id"], ordinal, content_hash, simhash, title, scope, status,
             PARSER_VERSION, source.get("rights_mode") or "link_only", Jsonb(rights_decision),
             stored_text, Jsonb(raw_meta)),
        )
        for idx, seg in enumerate(segments, start=1):
            text = sanitize_text(seg["text"] if isinstance(seg, dict) else seg.text) or ""
            kind = seg["kind"] if isinstance(seg, dict) else seg.kind
            c.execute(
                """
                INSERT INTO source_segments (id, revision_id, ordinal, kind, text, text_hash)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (f"{revision_id}:s{idx}", revision_id, idx, kind, text, sha256_text(text)),
            )
    return revision_id


def _existing_revision_id(article_id: str, content_hash: str) -> str | None:
    with db.conn() as c:
        row = c.execute(
            "SELECT id FROM article_revisions WHERE article_id = %s AND content_hash = %s",
            (article_id, content_hash),
        ).fetchone()
    return row["id"] if row else None


def _link_near_duplicate(article: dict, simhash: int | None, revision_created_at: datetime) -> None:
    """Relate this article to an earlier near-identical one (ING-04); advisory, never rewrites."""
    if simhash is None:
        return
    with db.conn() as c:
        candidates = c.execute(
            """
            SELECT r.id AS revision_id, r.article_id, r.simhash, r.created_at, a.source_id
            FROM article_revisions r
            JOIN articles a ON a.id = r.article_id
            WHERE r.simhash IS NOT NULL AND r.created_at > %s AND r.article_id <> %s
              AND a.status NOT IN ('withdrawn', 'failed')
            ORDER BY r.created_at ASC
            LIMIT %s
            """,
            (revision_created_at - timedelta(days=NEARDUP_WINDOW_DAYS), article["id"],
             NEARDUP_CANDIDATE_CAP),
        ).fetchall()
        # Oldest first, so the first match is the earlier article — the copy we point at (ING-04).
        match = None
        distance = None
        for cand in candidates:
            bits = hamming(simhash, int(cand["simhash"]))
            if bits <= NEARDUP_THRESHOLD:
                match, distance = cand, bits
                break
        if match is None:
            return
        relation = "near_duplicate" if match["source_id"] == article["source_id"] else "syndicated"
        c.execute(
            """
            INSERT INTO article_relations (id, from_article, to_article, relation, evidence)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (from_article, to_article, relation) DO NOTHING
            """,
            (ids.new_id("rel"), article["id"], match["article_id"], relation,
             Jsonb({"method": "simhash64", "threshold": NEARDUP_THRESHOLD, "hamming": distance,
                    "from_revision_simhash": simhash, "to_revision_id": match["revision_id"]})),
        )
        c.execute(
            "UPDATE articles SET duplicate_of = %s, updated_at = now() WHERE id = %s "
            "AND duplicate_of IS NULL",
            (match["article_id"], article["id"]),
        )
        logger.info("near duplicate linked", extra={
            "article_id": article["id"], "duplicate_of": match["article_id"],
            "relation": relation, "to_revision": match["revision_id"]})


def _enqueue_screen(article_id: str, revision_id: str, source: dict) -> None:
    """Cheap screening runs on the classify role's model bucket (ARCHITECTURE §4/§5)."""
    alias = (pipeline_config().get("roles") or {}).get("classify", "flash")
    queue.enqueue(
        "screen", {"article_id": article_id, "revision_id": revision_id},
        key=f"screen:{article_id}:{revision_id}",
        resource=f"model:{alias}", priority=int(source.get("priority") or 50),
    )


def _mark_extracted(c: psycopg.Connection, article_id: str) -> None:
    """Move a freshly discovered article to 'extracted'.

    A re-extract of an article that a later stage already moved on (screened/enriching/…) keeps its
    status: the new revision is enqueued for screening again, and §3's table deliberately has no
    backwards edge from those states — inventing one would hide real pipeline progress.
    """
    row = c.execute("SELECT status FROM articles WHERE id = %s", (article_id,)).fetchone()
    if row is not None and row["status"] == "discovered":
        state.transition(c, article_id, "extracted")


@register("extract")
def handle(job: queue.Job) -> dict:
    article, source = _load(job)
    article_id = article["id"]
    if article["status"] in {"withdrawn", "blocked", "superseded"}:
        return {"skipped": article["status"]}

    # 1. rights gate — before any network call (SPEC: default to summaries and links)
    if source.get("rights_mode") == "link_only" or not source.get("allow_model_processing", True):
        revision_id = _rights_revision(
            article, source,
            reason="rights: link_only" if source.get("rights_mode") == "link_only"
            else "rights: model processing not allowed",
        )
        return {"revision_id": revision_id, "scope": "title_only", "stored_text": False}

    # 2. robots
    url = article["canonical_url"]
    try:
        permitted = robots.allowed(url)
        robots_error = "" if permitted else "disallowed"
    except FetchError as exc:  # an unparseable/unreachable origin is not permission to fetch
        permitted, robots_error = False, str(exc)
    if not permitted:
        return _robots_blocked_revision(article, source, url=url, reason=f"robots: {robots_error}")

    # 3. body: feed-provided content, else one fetch. A feed body that is only a teaser (ends in a
    #    "more" link, D-036) is not the article: read the page, and keep the teaser only as an excerpt.
    html = job.payload.get("content_html")
    teaser_html: str | None = None
    if html and feed_body_truncated(html):
        teaser_html, html = html, None
    if html and _unparseable_reason(html) is not None:
        html = None  # feed body we must not hand to a parser: ask the page instead
    if not html:
        timeout_s = float((pipeline_config().get("timeouts") or {}).get("fetch_s", 30))
        try:
            result = fetch(url, timeout_s=timeout_s,
                           accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8")
        except FetchError as exc:
            if teaser_html is not None:
                # The page is unreadable (a cookie challenge, a 403): we do not get around that, and
                # the feed teaser is all we have — an excerpt, never the article.
                return _teaser_revision(article, source, teaser_html, url=url, reason=f"page: {exc}")
            if exc.error_class == "rights":
                with db.conn() as c:
                    state.transition(c, article_id, "blocked", f"rights: {exc}")
                raise RightsDenied(str(exc)) from exc
            if exc.error_class == "permanent":
                with db.conn() as c:
                    state.transition(c, article_id, "failed", f"fetch: {exc}")
                raise PermanentError(str(exc)) from exc
            raise TransientError(str(exc)) from exc

        # SEC-02: the redirect may have moved us to another host, whose own robots.txt governs the
        # document we actually got; the file we checked was the one for the URL we asked for.
        if robots.redirect_disallowed(url, getattr(result, "final_url", "")):
            return _robots_blocked_revision(article, source, url=url,
                                           reason="robots: disallowed after redirect",
                                           status=result.status)
        # SEC-02: trust the declared type. A PDF/image/JSON body is not a page: keep what the feed
        # already gave us and say so in extraction_status instead of parsing bytes as HTML.
        if not _content_allowed(result.headers):
            return _feed_only_revision(article, source, status="unsupported",
                                       reason=f"content-type: {_content_type(result.headers) or 'missing'}")
        html = sanitize_text(result.body.decode("utf-8", "replace")) or ""

    # 4. extract + segment
    if not (html or "").strip():  # a 200 with no body is a flaky answer, not an empty article
        raise TransientError(f"empty response body for {url}")
    unparseable = _unparseable_reason(html)
    if unparseable is not None:
        return _feed_only_revision(article, source, status="unsupported", reason=unparseable)
    extracted: ExtractResult = extract_article(html, url, feed_title=article["original_title"])
    segments = extracted.segments
    scope = extracted.scope
    body_text = extracted.text
    feed_summary = article.get("feed_summary") or ""
    if teaser_html is not None:
        teaser = extract_article(teaser_html, url, feed_title=article["original_title"])
        if len(body_text.strip()) <= len(teaser.text.strip()):
            return _teaser_revision(article, source, teaser_html, url=url,
                                    reason="page body no longer than the feed teaser")
    if len(body_text.strip()) < MIN_BODY_CHARS and len(feed_summary) > len(body_text.strip()):
        segments = [{"kind": "p", "text": feed_summary}]
        body_text = feed_summary
        scope = "feed_excerpt"
    elif not segments:
        scope = "title_only"

    title = revision_title(article["original_title"], extracted.title)
    content_hash = sha256_text(normalize_text(body_text))

    # 4b. published date: the page is asked directly when the feed did not say (ING-05, ADR 0005)
    published_at, published_raw, published_source = resolve_published_at(html, article, extracted)

    # 5. idempotency: identical content never produces a second revision (AC-01)
    existing = _existing_revision_id(article_id, content_hash)
    if existing is not None:
        _apply_current(article, current_revision_id=existing, extracted=extracted,
                       published_at=published_at, published_raw=published_raw)
        with db.conn() as c:
            _mark_extracted(c, article_id)
        _enqueue_screen(article_id, existing, source)
        return {"revision_id": existing, "scope": scope, "unchanged": True}

    simhash = simhash64(body_text) if body_text.strip() else None
    revision_id = _insert_revision(
        article, source, scope=scope, status="ok", stored_text=True, title=title,
        segments=segments, content_hash=content_hash, simhash=simhash, reason=None,
        published_raw=published_raw,
        published_source=published_source,
        origin="feed" if job.payload.get("content_html") else "page",
        language=extracted.language,
    )
    previous_revision_id = article.get("current_revision_id")
    _apply_current(article, current_revision_id=revision_id, extracted=extracted,
                   published_at=published_at, published_raw=published_raw)

    # PROV-04 / AC-03: derived outputs of the superseded revision stop being current
    if previous_revision_id and previous_revision_id != revision_id:
        with db.conn() as c:
            c.execute(
                "UPDATE summary_versions SET status = 'superseded' "
                "WHERE revision_id = %s AND status <> 'superseded'",
                (previous_revision_id,),
            )
            c.execute(
                "UPDATE translation_versions SET status = 'superseded' "
                "WHERE revision_id = %s AND status <> 'superseded'",
                (previous_revision_id,),
            )

    # 6. near-duplicate relation against recent revisions
    _link_near_duplicate(article, simhash, _now())

    # 7. status + next stage
    with db.conn() as c:
        _mark_extracted(c, article_id)
    _enqueue_screen(article_id, revision_id, source)
    logger.info("article extracted", extra={"article_id": article_id, "revision_id": revision_id,
                                            "scope": scope, "segments": len(segments),
                                            "published_at_source": published_source})
    return {"revision_id": revision_id, "scope": scope, "segments": len(segments),
            "language": extracted.language,
            "published_at": published_at.isoformat() if published_at else None,
            "published_at_source": published_source}


def _apply_current(article: dict, *, current_revision_id: str, extracted: ExtractResult,
                   published_at: datetime | None = None,
                   published_raw: str | None = None) -> None:
    """Point the article at its current revision; fill title/author/date only where unknown.

    ``published_at`` is :func:`resolve_published_at`'s answer (feed date, page declaration, or
    nothing) — a date the article already has is never overwritten with a later guess.
    """
    with db.conn() as c:
        c.execute(
            """
            UPDATE articles
            SET current_revision_id = %s,
                language = COALESCE(language, %s),
                author_name = COALESCE(author_name, %s),
                published_at = COALESCE(published_at, %s),
                published_at_raw = COALESCE(published_at_raw, %s),
                updated_at = now()
            WHERE id = %s
            """,
            (current_revision_id, extracted.language, extracted.author, published_at,
             published_raw, article["id"]),
        )
