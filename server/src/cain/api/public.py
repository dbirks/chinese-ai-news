"""Public API endpoints (docs/ARCHITECTURE.md §8). No auth; JSON only."""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ConfigDict

from cain import db
from cain.api import feeds, ratelimit, schemas
from cain.ids import new_id


class GlossaryDetail(schemas.GlossaryDetail):
    model_config = ConfigDict(extra="ignore")


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _reject_nul_params(request: Request) -> None:
    """Router dependency: reject any query or path parameter containing a NUL byte.

    PostgreSQL text columns/parameters cannot hold ``0x00``, so a crafted request (e.g. ``?form=%00``
    or ``/api/articles/art%00``) otherwise reaches a SQL bind and raises an unhandled ``DataError``,
    returning a 500 on a trivial public request. Reject it as a clean 400 instead.
    """
    for value in list(request.query_params.values()) + [v for v in request.path_params.values()
                                                        if isinstance(v, str)]:
        if "\x00" in value:
            raise _err(400, "invalid_input", "Request contains a disallowed character.")


router = APIRouter(prefix="/api", tags=["public"], dependencies=[Depends(_reject_nul_params)])


def _current_article_row(article_id: str) -> dict[str, Any] | None:
    with db.conn() as c:
        return c.execute(
            """
            SELECT a.id, a.status, a.suppressed, a.current_snapshot_id,
                   s.withdrawn_at AS snap_withdrawn
            FROM articles a
            LEFT JOIN publication_snapshots s ON s.id = a.current_snapshot_id
            WHERE a.id = %s
            """,
            (article_id,),
        ).fetchone()


# ─────────────── home & feeds ───────────────

@router.get("/home", response_model=schemas.HomeResponse)
def home() -> schemas.HomeResponse:
    return feeds.home()


def _page(fn, cursor, limit, form, topic, source, section):
    try:
        return fn(cursor=cursor, limit=limit, form=form, topic=topic, source=source, section=section)
    except ValueError as exc:
        raise _err(400, "invalid_cursor", str(exc)) from exc


@router.get("/latest", response_model=schemas.Page[schemas.StoryCard])
def latest(cursor: str | None = None, limit: int | None = None, form: str | None = None,
           topic: str | None = None, source: str | None = None,
           section: str | None = None) -> schemas.Page[schemas.StoryCard]:
    return _page(feeds.latest, cursor, limit, form, topic, source, section)


@router.get("/latest/counts", response_model=schemas.FeedCounts)
def latest_counts() -> schemas.FeedCounts:
    """D-033 Latest sidebar: how much we published this week, per section and per form."""
    return feeds.latest_counts()


@router.get("/ranked", response_model=schemas.Page[schemas.StoryCard])
def ranked(cursor: str | None = None, limit: int | None = None, form: str | None = None,
           topic: str | None = None, source: str | None = None,
           section: str | None = None) -> schemas.Page[schemas.StoryCard]:
    return _page(feeds.ranked, cursor, limit, form, topic, source, section)


@router.get("/voices", response_model=schemas.Page[schemas.StoryCard])
def voices(cursor: str | None = None, limit: int | None = None, form: str | None = None,
           topic: str | None = None, source: str | None = None,
           section: str | None = None) -> schemas.Page[schemas.StoryCard]:
    return _page(feeds.voices, cursor, limit, form, topic, source, section)


# ─────────────── article ───────────────

@router.get("/articles/{article_id}", response_model=schemas.ArticleView)
def article_view(article_id: str = Path(min_length=1)):
    row = _current_article_row(article_id)
    if row is None:
        raise _err(404, "not_found", "Article not found.")
    # RNK-03 (documented): suppressing a story de-lists it from every feed/search/ranked surface but
    # deliberately keeps its /api/articles/{id} address alive — suppression is editorial de-listing,
    # not a takedown. Only a *withdrawn* story 410s. So `suppressed` is intentionally NOT checked here
    # (see docs/REQUIREMENTS.md RNK-03 and tests/test_final_gaps.py). The suppressed row still exposes
    # nothing private: the public_doc allowlist (API-01) applies to whatever body it returns.
    if row["status"] == "withdrawn" or row["snap_withdrawn"] is not None:
        reason = "This article has been withdrawn."
        with db.conn() as c:
            snap = c.execute(
                "SELECT withdrawn_reason FROM publication_snapshots "
                "WHERE article_id = %s AND withdrawn_at IS NOT NULL "
                "ORDER BY withdrawn_at DESC LIMIT 1", (article_id,)).fetchone()
        if snap and snap["withdrawn_reason"]:
            reason = snap["withdrawn_reason"]
        return JSONResponse(status_code=410,
                            content={"withdrawn": True, "reason": reason})
    if row["current_snapshot_id"] is None:  # never published (or superseded without a current)
        raise _err(404, "not_found", "Article not found.")
    with db.conn() as c:
        snap = c.execute("SELECT public_doc FROM publication_snapshots WHERE id = %s",
                         (row["current_snapshot_id"],)).fetchone()
    if snap is None:
        raise _err(404, "not_found", "Article not found.")
    try:
        return schemas.ArticleView.model_validate(snap["public_doc"])
    except Exception as exc:  # malformed snapshot doc
        raise _err(500, "bad_snapshot", "Publication snapshot is malformed.") from exc


# ─────────────── trends ───────────────

@router.get("/trends", response_model=schemas.TrendBlock)
def trends(window: int = Query(default=72, ge=1, le=720)) -> schemas.TrendBlock:
    return feeds.trending_block(window_hours=window)


@router.get("/trends/{snapshot_id}", response_model=schemas.TrendBlock)
def trend_detail(snapshot_id: str = Path(min_length=1)) -> schemas.TrendBlock:
    block = feeds.trend_by_id(snapshot_id)
    if block is None:
        raise _err(404, "not_found", "Trend snapshot not found.")
    return block


# ─────────────── glossary ───────────────

@router.get("/glossary", response_model=schemas.Page[schemas.GlossaryEntry])
def glossary(q: str = Query(default="", max_length=200), category: str | None = Query(default=None, max_length=60),
             cursor: str | None = None,
             limit: int = Query(default=30, ge=1, le=200)):
    try:
        from cain.glossary.lookup import search as glossary_search
        items, next_cursor = glossary_search(q, category=category, limit=limit, cursor=cursor)
    except ValueError as exc:
        raise _err(400, "invalid_cursor", str(exc)) from exc
    return schemas.Page[schemas.GlossaryEntry](items=items, next_cursor=next_cursor)


@router.get("/glossary/{entry_id}")
def glossary_entry(entry_id: str = Path(min_length=1)):
    try:
        from cain.glossary import lookup
    except ImportError as exc:
        raise _err(503, "unavailable", "Glossary module unavailable.") from exc
    entry = lookup.get_entry(entry_id)
    if entry is None or entry["status"] == "candidate":
        # A candidate entry is an unreviewed model draft that has not passed editorial approval; the
        # list search excludes it (`status <> 'candidate'`), so the by-id route must not leak it either.
        raise _err(404, "not_found", "Glossary entry not found.")
    related = feeds.articles_for_glossary(entry["id"], limit=6)
    detail = GlossaryDetail.model_validate({
        **entry,
        "related_articles": [c.model_dump() for c in related],
        "related_terms": lookup.related_terms(entry["id"], limit=6),
        "characters": lookup.characters(entry["id"]),
    })
    return JSONResponse(content=detail.model_dump(mode="json"))


_DAY_RANGE_DAYS = 1  # every real time zone's local date is within ±1 of today's UTC date


def _featured_day(raw: str | None) -> date | None:
    """Parse the optional ?day= (the reader's local calendar date); None keeps the pipeline's own day."""
    if raw is None or not raw.strip():
        return None
    try:
        target = date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise _err(422, "validation_error", "day must be YYYY-MM-DD") from exc
    if abs((target - datetime.now(UTC).date()).days) > _DAY_RANGE_DAYS:
        raise _err(422, "validation_error", "day out of range")
    return target


@router.get("/featured-word", response_model=schemas.FeaturedWord | None)
def featured_word(day: str | None = Query(default=None)):
    """Word of the day. ?day=YYYY-MM-DD lets the reader's clock choose the day, so the slot turns at
    their local midnight; the response stays publicly cacheable for 60s."""
    return feeds._featured_word(_featured_day(day))


# ─────────────── sources ───────────────

_METHODOLOGY_FALLBACK = (
    "# Methodology\n\n"
    "We poll Chinese-language AI sources (feeds and pages we have rights to read), screen and "
    "summarize items with models, run independent reviews, and publish only what passes the "
    "rights and quality gate. Summaries link back to the original; we never republish full text "
    "without permission. See docs/METHODOLOGY.md for the full document.\n"
)


def _methodology_md() -> str:
    import pathlib

    repo_root = pathlib.Path(db.MIGRATIONS_DIR).parents[1]
    path = repo_root / "docs" / "METHODOLOGY.md"
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    except OSError:
        pass
    return _METHODOLOGY_FALLBACK


def _source_status(row: dict[str, Any]) -> str:
    if not row["enabled"]:
        return "paused"
    if (row["consecutive_errors"] or 0) > 0:
        return "error"
    return "active"


@router.get("/sources", response_model=schemas.SourcesResponse)
def sources() -> schemas.SourcesResponse:
    with db.conn() as c:
        rows = c.execute(
            """
            SELECT src.* FROM sources src
            WHERE src.enabled OR EXISTS (
                SELECT 1 FROM articles a
                JOIN publication_snapshots s ON s.id = a.current_snapshot_id
                                            AND s.withdrawn_at IS NULL
                WHERE a.source_id = src.id)
            ORDER BY src.name ASC
            """
        ).fetchall()
    items = [
        schemas.SourceInfo(
            id=r["id"], name=r["name"], name_zh=r["name_zh"], source_type=r["source_type"],
            homepage=r["homepage"], topics=list(r["topics"] or []), rights_mode=r["rights_mode"],
            region=r["region"], affiliation=r["affiliation"],
            last_success_at=feeds.iso(r["last_success_at"]), status=_source_status(r),
        )
        for r in rows
    ]
    return schemas.SourcesResponse(sources=items, methodology_md=_methodology_md())


# ─────────────── people ───────────────

def _background(profile: dict) -> schemas.EntityBackground | None:
    bg = profile.get("background")
    if not isinstance(bg, dict) or not bg.get("text_en"):
        return None
    try:
        return schemas.EntityBackground.model_validate(bg)
    except Exception:  # noqa: BLE001 - an odd stored intro must not break the page
        return None


@router.get("/people/{entity_id}", response_model=schemas.PersonResponse)
def person(entity_id: str = Path(min_length=1)) -> schemas.PersonResponse:
    with db.conn() as c:
        row = c.execute("SELECT * FROM entities WHERE id = %s", (entity_id,)).fetchone()
        photo = feeds.person_photo(c, entity_id)
    profile = (row or {}).get("profile") or {}
    # D-033: an auto entity is public once it carries a sourced intro (D-031), shown as not yet reviewed.
    has_intro = isinstance(profile.get("background"), dict)
    if row is None or not (row["status"] in ("approved", "unreviewed") or (row["status"] == "auto" and has_intro)):
        raise _err(404, "not_found", "Person not found.")
    roles = profile.get("roles") or []
    person = schemas.PersonResponse(
        id=row["id"], kind=row["kind"], name_en=row["name_en"], name_zh=row["name_zh"],
        context_note=profile.get("why_relevant") or row["disambiguation"],
        roles=[r for r in (schemas.EntityRole.model_validate(x) for x in roles if isinstance(x, dict))],
        status=row["status"],
        background=_background(profile),
        articles=feeds.articles_for_entity(entity_id, limit=30),
        photo=photo,
    )
    return person


@router.get("/people/{entity_id}/photo")
def person_photo(entity_id: str = Path(min_length=1)) -> Response:
    """The stored Commons photo, served by us so the reader never asks a third party (PRIV-01)."""
    with db.conn() as c:
        row = feeds.person_photo_bytes(c, entity_id)
    if row is None:
        raise _err(404, "not_found", "No photo for this person.")
    return Response(content=bytes(row["bytes"]), media_type=row["mime"],
                    headers={"Cache-Control": "public, max-age=86400"})


# ─────────────── search ───────────────

@router.get("/search", response_model=schemas.SearchResponse)
def search(q: str = Query(min_length=1, max_length=200), cursor: str | None = None,
           limit: int | None = Query(default=None, ge=1, le=50)):
    try:
        page, glossary_hits, exact, people, story_count = feeds.search(q, cursor=cursor, limit=limit)
    except ValueError as exc:
        raise _err(400, "invalid_cursor", str(exc)) from exc
    return schemas.SearchResponse(items=page.items, next_cursor=page.next_cursor,
                                  glossary=glossary_hits, exact=exact, people=people,
                                  story_count=story_count)


# ─────────────── corrections ───────────────

def _target_is_public(target_type: str, target_id: str) -> bool:
    checks = {
        "article": (
            "SELECT 1 AS ok FROM articles a "
            "JOIN publication_snapshots s ON s.id = a.current_snapshot_id "
            "AND s.withdrawn_at IS NULL WHERE a.id = %s AND NOT a.suppressed"),
        "term": "SELECT 1 AS ok FROM glossary_entries WHERE id = %s AND status = 'approved'",
        "trend": (
            "SELECT 1 AS ok FROM trend_items ti "
            "JOIN trend_snapshots ts ON ts.id = ti.snapshot_id "
            "WHERE ti.id = %s AND ts.status = 'published'"),
        "source": "SELECT 1 AS ok FROM sources WHERE id = %s AND enabled",
    }
    sql = checks.get(target_type)
    if sql is None:
        return False
    with db.conn() as c:
        return c.execute(sql, (target_id,)).fetchone() is not None


@router.post("/corrections", response_model=schemas.CorrectionReceipt, status_code=202)
def post_correction(payload: schemas.CorrectionIn, request: Request):
    if not _target_is_public(payload.target_type, payload.target_id):
        raise _err(404, "target_not_found", "Correction target not found or not public.")
    client_hash = ratelimit.correction_identity(request)
    if not ratelimit.correction_allowed(client_hash):
        raise _err(429, "rate_limited", "Too many corrections submitted. Try again later.")
    cid = new_id("cor")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO corrections (id, target_type, target_id, target_version, segment_id,
                                     category, message, contact, client_hash)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (cid, payload.target_type, payload.target_id, payload.target_version,
             payload.segment_id, payload.category, payload.message, payload.contact, client_hash),
        )
    return schemas.CorrectionReceipt(id=cid, status="received")


# ─────────────── health ───────────────

@router.get("/live")
def live() -> dict[str, bool]:
    """Liveness only: the process is up and serving. No database or DNS lookups (D-036): a cluster DNS blip made
    `/api/health` fail and the kubelet restarted a healthy API seven times in two hours. Readiness keeps using
    `/api/health`, so traffic still stops while the database is unreachable."""
    return {"ok": True}


@router.get("/health", response_model=schemas.Health)
def health():
    ok = True
    last_poll_at = None
    last_trend_at = None
    fresh: dict[str, Any] = {}
    try:
        with db.conn() as c:
            c.execute("SELECT 1")
            last_poll_at = feeds.iso(c.execute(
                "SELECT max(last_success_at) AS t FROM sources").fetchone()["t"])
            last_trend_at = feeds.iso(c.execute(
                "SELECT max(calculated_at) AS t FROM trend_snapshots "
                "WHERE status = 'published'").fetchone()["t"])
            from cain.pipeline import freshness

            fresh = freshness.check(c)
    except Exception:  # noqa: BLE001 - health reports DB failure, never raises
        ok = False
    queue_stats: dict[str, Any] = {}
    if ok:
        try:
            from cain.jobs.queue import stats as queue_stats_fn
            queue_stats = queue_stats_fn()
        except Exception:  # noqa: BLE001 - health must answer even if queue stats fail
            queue_stats = {}
    body = schemas.Health(ok=ok, db=ok, last_poll_at=last_poll_at,
                          last_trend_at=last_trend_at, queue=queue_stats,
                          last_published_at=feeds.iso(fresh.get("last_published_at")),
                          publishing_stalled=bool(fresh.get("publishing_stalled")),
                          backlogged=bool(fresh.get("backlogged")),
                          backlog_jobs=int(fresh.get("backlog_jobs") or 0))
    if not ok:
        return JSONResponse(status_code=503, content=body.model_dump(mode="json"))
    return body
