"""Query helpers over CURRENT publication snapshots only.

Every card/trend/home read goes through the allowlisted projection rule (API-01):
articles.current_snapshot_id = snapshots.id AND snapshots.withdrawn_at IS NULL AND NOT articles.suppressed.
"""
from __future__ import annotations

import base64
import binascii
from datetime import UTC, date, datetime
from typing import Any

from cain import db
from cain.api import schemas
from cain.config import pipeline_config

DEFAULT_SECTION_ORDER = ["models_research", "voices", "open_source", "industry_society"]
SECTION_NAMES = {
    "models_research": "Models & Research",
    "voices": "Voices",
    "open_source": "Open Source & Engineering",
    "industry_society": "Industry & Society",
}

LIMIT_DEFAULT = 30
LIMIT_MAX = 50

# FROM/WHERE shared by every current-content query.
_CURRENT_FROM = """
    FROM publication_snapshots s
    JOIN articles a ON a.current_snapshot_id = s.id
    JOIN sources src ON src.id = a.source_id
    WHERE s.withdrawn_at IS NULL AND NOT a.suppressed
"""
_SORT_TS = "COALESCE((s.public_doc->>'published_at')::timestamptz, a.discovered_at)"
_PINNED = "(a.pinned_until IS NOT NULL AND a.pinned_until > now())"


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _clamp_limit(limit: int | None) -> int:
    if limit is None:
        return LIMIT_DEFAULT
    return max(1, min(int(limit), LIMIT_MAX))


# ─────────────── cursors ───────────────

def encode_keyset_cursor(ts: datetime, snap_id: str) -> str:
    payload = f"{iso(ts)}|{snap_id}"
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")


def decode_keyset_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_part, sep, id_part = raw.rpartition("|")
        if not sep or not id_part:
            raise ValueError("bad cursor")
        ts = datetime.fromisoformat(ts_part)
        return (ts, id_part)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Invalid cursor") from exc


def encode_offset_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(f"off|{int(offset)}".encode()).decode("ascii")


def decode_offset_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        head, sep, num = raw.rpartition("|")
        if not sep or head != "off":
            raise ValueError("bad offset cursor")
        value = int(num)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Invalid cursor") from exc
    if value < 0:
        raise ValueError("Invalid cursor")
    return value


# ─────────────── filters ───────────────

def _filter_clause(*, form: str | None, topic: str | None, source: str | None,
                   section: str | None) -> tuple[str, list[Any]]:
    sql, params = "", []
    if form:
        sql += " AND s.public_doc->'forms' ? %s"
        params.append(form)
    if topic:
        sql += " AND s.public_doc->'topics' ? %s"
        params.append(topic)
    if source:
        sql += " AND src.id = %s"
        params.append(source)
    if section:
        sql += " AND s.public_doc->>'section' = %s"
        params.append(section)
    return sql, params


def _select_rows() -> str:
    return (f"SELECT s.public_doc AS doc, s.id AS snap_id, {_SORT_TS} AS sort_ts, "
            f"{_PINNED} AS pinned, (s.public_doc->>'score')::double precision AS score")


# ─────────────── paged feeds ───────────────

def _cards(rows: list[dict[str, Any]]) -> list[schemas.StoryCard]:
    return [schemas.StoryCard.model_validate(r["doc"]) for r in rows]


def latest(*, cursor: str | None = None, limit: int | None = None, form: str | None = None,
           topic: str | None = None, source: str | None = None, section: str | None = None,
           extra_where: str = "", extra_params: list[Any] | None = None) -> schemas.Page[schemas.StoryCard]:
    """Recency-ordered page with a base64 "ts|id" keyset cursor."""
    limit = _clamp_limit(limit)
    where, params = _filter_clause(form=form, topic=topic, source=source, section=section)
    where += extra_where
    params = params + list(extra_params or [])
    key = decode_keyset_cursor(cursor)
    if key is not None:
        where += f" AND ({_SORT_TS}, s.id) < (%s, %s)"
        params.extend([key[0], key[1]])
    sql = (f"{_select_rows()} {_CURRENT_FROM}{where} "
           f"ORDER BY {_SORT_TS} DESC, s.id DESC LIMIT %s")
    with db.conn() as c:
        rows = c.execute(sql, params + [limit + 1]).fetchall()
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = None
    if has_more and page_rows:
        next_cursor = encode_keyset_cursor(page_rows[-1]["sort_ts"], page_rows[-1]["snap_id"])
    page = schemas.Page[schemas.StoryCard]
    return page(items=_cards(page_rows), next_cursor=next_cursor)


def voices(*, cursor: str | None = None, limit: int | None = None, form: str | None = None,
           topic: str | None = None, source: str | None = None,
           section: str | None = None) -> schemas.Page[schemas.StoryCard]:
    """forms ∋ opinion|interview OR section=voices, ordered by recency."""
    return latest(cursor=cursor, limit=limit, form=form, topic=topic, source=source, section=section,
                  extra_where=(" AND ((s.public_doc->'forms' ? 'opinion' OR s.public_doc->'forms' ? "
                               "'interview') OR s.public_doc->>'section' = 'voices')"))


def ranked(*, cursor: str | None = None, limit: int | None = None, form: str | None = None,
           topic: str | None = None, source: str | None = None, section: str | None = None,
           days: int = 7, per_source_cap: int = 3) -> schemas.Page[schemas.StoryCard]:
    """Ranked page (pinned first, score desc nulls last, then recency) over the last `days` days.

    RNK-02 diversity: at most `per_source_cap` items per source per page, applied in Python over
    a 3× overfetch. Offset cursor (the ordering is not stable-keyset).
    """
    limit = _clamp_limit(limit)
    where, params = _filter_clause(form=form, topic=topic, source=source, section=section)
    where += f" AND {_SORT_TS} >= now() - make_interval(days => %s)"
    params.append(days)
    offset = decode_offset_cursor(cursor)
    overfetch = limit * max(per_source_cap, 3)
    sql = (f"{_select_rows()}, src.id AS source_id {_CURRENT_FROM}{where} "
           f"ORDER BY {_PINNED} DESC, score DESC NULLS LAST, {_SORT_TS} DESC, s.id DESC "
           f"LIMIT %s OFFSET %s")
    with db.conn() as c:
        rows = c.execute(sql, params + [overfetch + 1, offset])
        rows = rows.fetchall()
    has_more = len(rows) > overfetch
    rows = rows[:overfetch]
    items: list[schemas.StoryCard] = []
    counts: dict[str, int] = {}
    scanned = 0
    for row in rows:
        scanned += 1
        sid = row["source_id"]
        if counts.get(sid, 0) >= per_source_cap:
            continue
        counts[sid] = counts.get(sid, 0) + 1
        items.append(schemas.StoryCard.model_validate(row["doc"]))
        if len(items) >= limit:
            break
    next_cursor = None
    if items and (has_more or scanned < len(rows)):
        next_cursor = encode_offset_cursor(offset + scanned)
    page = schemas.Page[schemas.StoryCard]
    return page(items=items, next_cursor=next_cursor)


# ─────────────── trends ───────────────

_TREND_ITEM_SQL = """
    SELECT ti.id, ti.cluster_id, ti.rank, ti.kind, ti.label, ti.title_en, ti.title_zh, ti.synthesis,
           ti.independent_sources, ti.total_mentions, ti.first_seen_at, ti.last_seen_at,
           ti.article_ids, ti.pinned, ec.confirmation
    FROM trend_items ti
    LEFT JOIN event_clusters ec ON ec.id = ti.cluster_id
    WHERE ti.snapshot_id = %s
    ORDER BY ti.pinned DESC, ti.rank ASC
    LIMIT 12
"""


def _public_articles(c: Any, article_ids: list[str]) -> list[dict[str, Any]]:
    """Only articles that still have a current, non-withdrawn, non-suppressed snapshot."""
    if not article_ids:
        return []
    rows = c.execute(
        """
        SELECT a.id, COALESCE(s.public_doc->>'title_en', a.original_title) AS title_en,
               COALESCE(s.public_doc->'source'->>'name', src.name) AS source,
               s.public_doc->>'published_at' AS published_at
        FROM articles a
        JOIN publication_snapshots s ON s.id = a.current_snapshot_id AND s.withdrawn_at IS NULL
        JOIN sources src ON src.id = a.source_id
        WHERE a.id = ANY(%s) AND NOT a.suppressed
        ORDER BY array_position(%s, a.id)
        """,
        (article_ids, article_ids),
    ).fetchall()
    return [{"id": r["id"], "title_en": r["title_en"], "source": r["source"],
             "published_at": r["published_at"]} for r in rows]


def _item_rows(c: Any, snapshot_id: str) -> list[dict[str, Any]]:
    items = []
    for r in c.execute(_TREND_ITEM_SQL, (snapshot_id,)).fetchall():
        articles = _public_articles(c, list(r["article_ids"] or []))
        if not articles:
            continue  # drop trend items left with 0 public articles
        items.append({
            "id": r["id"], "cluster_id": r["cluster_id"], "rank": r["rank"], "kind": r["kind"],
            "label": r["label"],
            "confirmation": r["confirmation"] or "unknown", "title_en": r["title_en"],
            "title_zh": r["title_zh"], "synthesis": r["synthesis"],
            "independent_sources": r["independent_sources"], "total_mentions": r["total_mentions"],
            "first_seen_at": iso(r["first_seen_at"]), "last_seen_at": iso(r["last_seen_at"]),
            "articles": articles,
        })
    return items


def _block_from_snapshot(snap: dict[str, Any], items: list[dict[str, Any]]) -> schemas.TrendBlock:
    stale = (datetime.now(UTC) - snap["calculated_at"].astimezone(UTC)).total_seconds() > 3 * 3600
    status = "stale" if stale else ("ok" if items else "empty")
    return schemas.TrendBlock(calculated_at=iso(snap["calculated_at"]),
                              window_hours=snap["window_hours"], stale=stale,
                              status=status, items=[schemas.TrendItem.model_validate(i) for i in items])


def empty_block(window_hours: int = 72) -> schemas.TrendBlock:
    return schemas.TrendBlock(calculated_at=None, window_hours=window_hours, stale=False,
                              status="never", items=[])


def trending_block(window_hours: int | None = None) -> schemas.TrendBlock:
    """Latest published/empty trend snapshot (prefer the requested window)."""
    window = int(window_hours) if window_hours else None
    with db.conn() as c:
        snap = None
        if window is not None:
            snap = c.execute(
                "SELECT * FROM trend_snapshots WHERE status IN ('published','empty') "
                "AND window_hours = %s ORDER BY calculated_at DESC LIMIT 1", (window,)).fetchone()
        if snap is None:
            snap = c.execute(
                "SELECT * FROM trend_snapshots WHERE status IN ('published','empty') "
                "ORDER BY calculated_at DESC LIMIT 1").fetchone()
        if snap is None:
            return empty_block(window or 72)
        items = _item_rows(c, snap["id"])
    return _block_from_snapshot(snap, items)


def trend_by_id(snapshot_id: str) -> schemas.TrendBlock | None:
    with db.conn() as c:
        snap = c.execute("SELECT * FROM trend_snapshots WHERE id = %s", (snapshot_id,)).fetchone()
        if snap is None:
            return None
        items = _item_rows(c, snap["id"])
    return _block_from_snapshot(snap, items)


# ─────────────── home ───────────────

def _ranked_docs(*, section: str | None, hours: int, exclude_id: str | None, limit: int,
                 require_summary: bool = False) -> list[dict[str, Any]]:
    where = f" AND {_SORT_TS} >= now() - make_interval(hours => %s)"
    params: list[Any] = [hours]
    if section == "voices":
        # Same membership as /voices (OPN-01): opinion/interview pieces from any section, plus the voices section.
        where += (" AND ((s.public_doc->'forms' ? 'opinion' OR s.public_doc->'forms' ? 'interview')"
                  " OR s.public_doc->>'section' = 'voices')")
    elif section:
        where += " AND s.public_doc->>'section' = %s"
        params.append(section)
    if require_summary:
        where += " AND s.public_doc->>'mode' <> 'link_only'"
    if exclude_id:
        where += " AND s.public_doc->>'id' <> %s"
        params.append(exclude_id)
    # The stored score is fixed at publish time, so the front page decays it by age: a strong story from
    # yesterday still beats a weak one from today, but a backlog batch cannot hold the front page for a week.
    half_life = float(pipeline_config().get("ranking", {}).get("home_half_life_hours", 24) or 24)
    decayed = (f"(s.public_doc->>'score')::double precision * "
               f"power(0.5, GREATEST(extract(epoch FROM now() - {_SORT_TS}), 0) / 3600.0 / %s)")
    sql = (f"{_select_rows()} {_CURRENT_FROM}{where} "
           f"ORDER BY {_PINNED} DESC, {decayed} DESC NULLS LAST, {_SORT_TS} DESC, s.id DESC LIMIT %s")
    params += [half_life, limit]
    with db.conn() as c:
        return c.execute(sql, params).fetchall()


def _featured_word(day: date | None = None) -> schemas.FeaturedWord | None:
    """Word of the day. `day` is the reader's calendar date when the caller knows it (the public
    API passes ?day= from the browser's local date); None falls back to the pipeline's own day."""
    try:
        from cain.glossary.featured import pick_for_day
        picked = pick_for_day(day)
    except Exception:  # noqa: BLE001 - home must render even without a featured word
        return None
    if not picked or not picked.get("entry"):
        return None
    article = None
    if picked.get("article_id"):
        with db.conn() as c:
            row = c.execute(
                """
                SELECT a.id, COALESCE(s.public_doc->>'title_en', a.original_title) AS title_en
                FROM articles a
                LEFT JOIN publication_snapshots s ON s.id = a.current_snapshot_id
                WHERE a.id = %s
                """, (picked["article_id"],)).fetchone()
        if row:
            article = {"id": row["id"], "title_en": row["title_en"]}
    return schemas.FeaturedWord(day=str(picked["day"]), entry=picked["entry"],
                                article=article, reason=picked.get("reason") or "fallback_reuse")


def home() -> schemas.HomeResponse:
    top_pick = None
    top_rows = _ranked_docs(section=None, hours=48, exclude_id=None, limit=1, require_summary=True)
    if top_rows:
        top_pick = schemas.StoryCard.model_validate(top_rows[0]["doc"])
    top_id = top_pick.id if top_pick else None

    order = pipeline_config().get("sections", {}).get("order", DEFAULT_SECTION_ORDER) \
        or DEFAULT_SECTION_ORDER
    # Each story appears in one column only. Voices picks first (an opinion piece filed under another
    # section belongs in Voices on the front page), then the others in display order.
    shown: set[str] = {top_id} if top_id else set()
    picked: dict[str, list[dict[str, Any]]] = {}
    for key in sorted(order, key=lambda k: k != "voices"):
        # Summarized stories first; link-only cards only fill the column when there aren't enough.
        pool = _ranked_docs(section=key, hours=24 * 7, exclude_id=top_id, limit=12, require_summary=True)
        pool += _ranked_docs(section=key, hours=24 * 7, exclude_id=top_id, limit=12)
        docs: list[dict[str, Any]] = []
        for d in pool:
            doc_id = d["doc"]["id"]
            if doc_id not in shown and all(doc_id != x["doc"]["id"] for x in docs):
                docs.append(d)
            if len(docs) == 4:
                break
        shown.update(d["doc"]["id"] for d in docs)
        picked[key] = docs
    sections = [schemas.SectionBlock(key=key, name=SECTION_NAMES.get(key, key.replace("_", " ").title()),
                                     items=_cards(picked[key])) for key in order]

    with db.conn() as c:
        row = c.execute("SELECT max(last_success_at) AS last_poll FROM sources").fetchone()
    last_poll = row["last_poll"] if row else None
    stale = last_poll is None or (
        datetime.now(UTC) - last_poll.astimezone(UTC)).total_seconds() > 6 * 3600

    return schemas.HomeResponse(
        generated_at=iso(datetime.now(UTC)),
        top_pick=top_pick,
        trending=trending_block(),
        sections=sections,
        featured_word=_featured_word(),
        pipeline=schemas.PipelineInfo(last_poll_at=iso(last_poll), stale=stale),
    )


# ─────────────── search ───────────────

_CJK_RANGES = (
    ("\u3400", "\u4dbf"), ("\u4e00", "\u9fff"), ("\uf900", "\ufaff"), ("\U00020000", "\U0002a6df"),
)


def has_cjk(text: str) -> bool:
    return any(lo <= ch <= hi for ch in text for lo, hi in _CJK_RANGES)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(text: str, q: str, width: int = 120) -> str:
    text = text or ""
    idx = text.lower().find(q.lower().strip())
    if idx < 0:
        body = text[:width]
        return body + ("…" if len(text) > width else "")
    start = max(0, idx - width // 2)
    end = min(len(text), start + width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end]}{suffix}"


def search(q: str, *, cursor: str | None = None, limit: int | None = None
           ) -> tuple[schemas.Page[schemas.SearchHit], list[dict[str, Any]]]:
    """StoryCard hits over snapshot search_text (current, non-withdrawn only, AC-27) + glossary hits."""
    q = (q or "").strip()
    glossary_hits: list[dict[str, Any]] = []
    page = schemas.Page[schemas.SearchHit]
    if not q:
        return page(items=[], next_cursor=None), []
    try:
        from cain.glossary.lookup import search as glossary_search
        glossary_hits, _ = glossary_search(q, limit=5)
    except Exception:  # noqa: BLE001 - search must work even if the glossary module is unavailable
        glossary_hits = []

    limit = _clamp_limit(limit)
    offset = decode_offset_cursor(cursor)
    like = f"%{_escape_like(q)}%"
    where, params = _filter_clause(form=None, topic=None, source=None, section=None)
    if has_cjk(q):
        where += " AND s.search_text ILIKE %s ESCAPE '\\'"
        params.append(like)
        order = (f"similarity(s.search_text, %s) DESC, {_SORT_TS} DESC, s.id ASC")
        params.append(q)
    else:
        where += " AND (s.search_tsv @@ websearch_to_tsquery('simple', %s) " \
                 "OR s.search_text ILIKE %s ESCAPE '\\')"
        params.extend([q, like])
        order = (f"(s.search_tsv @@ websearch_to_tsquery('simple', %s)) DESC, "
                 f"ts_rank(s.search_tsv, websearch_to_tsquery('simple', %s)) DESC NULLS LAST, "
                 f"{_SORT_TS} DESC, s.id ASC")
        params.extend([q, q])
    sql = (f"{_select_rows()}, s.search_text AS search_text {_CURRENT_FROM}{where} "
           f"ORDER BY {order} LIMIT %s OFFSET %s")
    with db.conn() as c:
        rows = c.execute(sql, params + [limit + 1, offset]).fetchall()
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = []
    for r in page_rows:
        hit = schemas.SearchHit.model_validate({**r["doc"], "snippet": _snippet(r["search_text"], q)})
        items.append(hit)
    next_cursor = encode_offset_cursor(offset + len(page_rows)) if has_more and page_rows else None
    return page(items=items, next_cursor=next_cursor), glossary_hits


# ─────────────── people / related ───────────────

def _cards_where_array(ref_key: str, ref_id: str, match_expr: str, *, limit: int) -> list[schemas.StoryCard]:
    """StoryCards whose snapshot public_doc arrays reference ref_id (match_expr uses alias `el`)."""
    sql = (f"{_select_rows()} {_CURRENT_FROM} "
           f"AND EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(s.public_doc->'{ref_key}', '[]'::jsonb)) el "
           f"WHERE {match_expr}) "
           f"ORDER BY {_SORT_TS} DESC LIMIT %s")
    with db.conn() as c:
        rows = c.execute(sql, [ref_id, limit]).fetchall()
    return _cards(rows)


def _cards_where_entity(entity_id: str, *, limit: int) -> list[schemas.StoryCard]:
    return _cards_where_array("entities", entity_id, "el->>'id' = %s", limit=limit)


def _cards_where_glossary(entry_id: str, *, limit: int) -> list[schemas.StoryCard]:
    return _cards_where_array("annotations", entry_id, "el->'glossary'->>'id' = %s", limit=limit)


def articles_for_entity(entity_id: str, *, limit: int = 30) -> list[schemas.StoryCard]:
    return _cards_where_entity(entity_id, limit=limit)


def articles_for_glossary(entry_id: str, *, limit: int = 6) -> list[schemas.StoryCard]:
    return _cards_where_glossary(entry_id, limit=limit)
