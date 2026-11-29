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

Revision rows and segments are written in one transaction; source health / job-visible side effects
are separate so a failure can't leave a half-built revision.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from cain import db, ids, log
from cain.config import pipeline_config
from cain.extract.extract import ExtractResult, Segment, extract_article
from cain.extract.fingerprint import hamming, normalize_text, sha256_text, simhash64
from cain.fetch import robots
from cain.fetch.safe import FetchError, fetch
from cain.jobs import queue
from cain.jobs.runner import PermanentError, RightsDenied, TransientError, register
from cain.pipeline import state
from cain.sources import registry as source_registry

logger = log.get("pipeline.extract")

__all__ = ["handle"]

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


def _now() -> datetime:
    return datetime.now(UTC)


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


def _insert_revision(article: dict, source: dict, *, scope: str, status: str, stored_text: bool,
                     title: str, segments: list[Segment] | list[dict[str, str]],
                     content_hash: str, simhash: int | None, reason: str | None,
                     published_raw: str | None = None, origin: str = "page",
                     language: str | None = None) -> str:
    """Create revision + segments in one transaction; returns the new revision id."""
    revision_id = ids.new_id("rev")
    rights_decision = {
        "basis": source.get("rights_basis") or "unknown",
        "source_mode": source.get("rights_mode"),
        "allow_model_processing": bool(source.get("allow_model_processing")),
        "decided_at": _now().isoformat(timespec="seconds"),
    }
    if reason:
        rights_decision["note"] = reason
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
             stored_text,
            Jsonb({"url": article["canonical_url"], "origin": origin, "segments": len(segments),
                   "language": language, **({"published_at_raw": published_raw} if published_raw
                                            else {})})),
        )
        for idx, seg in enumerate(segments, start=1):
            text = seg["text"] if isinstance(seg, dict) else seg.text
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
        excerpt = article.get("feed_summary")
        scope = "feed_excerpt" if excerpt else "title_only"
        segments = [{"kind": "p", "text": excerpt}] if excerpt else []
        content_hash = sha256_text(normalize_text(excerpt or article["original_title"]))
        if _existing_revision_id(article_id, content_hash) is None:
            _insert_revision(article, source, scope=scope, status="blocked", stored_text=True,
                             title=article["original_title"], segments=segments,
                             content_hash=content_hash, simhash=None,
                             reason=f"robots: {robots_error}")
        with db.conn() as c:
            state.transition(c, article_id, "blocked", "robots disallowed")
        raise RightsDenied(f"robots disallowed for {url}")

    # 3. body: feed-provided content, else one fetch
    html = job.payload.get("content_html")
    if not html:
        timeout_s = float((pipeline_config().get("timeouts") or {}).get("fetch_s", 30))
        try:
            result = fetch(url, timeout_s=timeout_s,
                           accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8")
        except FetchError as exc:
            if exc.error_class == "rights":
                with db.conn() as c:
                    state.transition(c, article_id, "blocked", f"rights: {exc}")
                raise RightsDenied(str(exc)) from exc
            if exc.error_class == "permanent":
                with db.conn() as c:
                    state.transition(c, article_id, "failed", f"fetch: {exc}")
                raise PermanentError(str(exc)) from exc
            raise TransientError(str(exc)) from exc

        # SEC-02: trust the declared type. A PDF/image/JSON body is not a page: keep what the feed
        # already gave us and say so in extraction_status instead of parsing bytes as HTML.
        if not _content_allowed(result.headers):
            return _feed_only_revision(article, source, status="unsupported",
                                       reason=f"content-type: {_content_type(result.headers) or 'missing'}")
        html = result.body.decode("utf-8", "replace")

    # 4. extract + segment
    if not (html or "").strip():  # a 200 with no body is a flaky answer, not an empty article
        raise TransientError(f"empty response body for {url}")
    extracted: ExtractResult = extract_article(html, url)
    segments = extracted.segments
    scope = extracted.scope
    body_text = extracted.text
    feed_summary = article.get("feed_summary") or ""
    if len(body_text.strip()) < MIN_BODY_CHARS and len(feed_summary) > len(body_text.strip()):
        segments = [{"kind": "p", "text": feed_summary}]
        body_text = feed_summary
        scope = "feed_excerpt"
    elif not segments:
        scope = "title_only"

    title = extracted.title or article["original_title"]
    content_hash = sha256_text(normalize_text(body_text))

    # 5. idempotency: identical content never produces a second revision (AC-01)
    existing = _existing_revision_id(article_id, content_hash)
    if existing is not None:
        _apply_current(article, current_revision_id=existing, extracted=extracted)
        with db.conn() as c:
            _mark_extracted(c, article_id)
        _enqueue_screen(article_id, existing, source)
        return {"revision_id": existing, "scope": scope, "unchanged": True}

    simhash = simhash64(body_text) if body_text.strip() else None
    revision_id = _insert_revision(
        article, source, scope=scope, status="ok", stored_text=True, title=title,
        segments=segments, content_hash=content_hash, simhash=simhash, reason=None,
        published_raw=extracted.published_at_raw,
        origin="feed" if job.payload.get("content_html") else "page",
        language=extracted.language,
    )
    previous_revision_id = article.get("current_revision_id")
    _apply_current(article, current_revision_id=revision_id, extracted=extracted)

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
                                            "scope": scope, "segments": len(segments)})
    return {"revision_id": revision_id, "scope": scope, "segments": len(segments),
            "language": extracted.language}


def _apply_current(article: dict, *, current_revision_id: str, extracted: ExtractResult) -> None:
    """Point the article at its current revision; fill title/author/date only where unknown."""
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
            (current_revision_id, extracted.language, extracted.author, extracted.published_at,
             extracted.published_at_raw, article["id"]),
        )
