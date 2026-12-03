"""Query helpers over CURRENT publication snapshots only.

Every card/trend/home read goes through the allowlisted projection rule (API-01):
articles.current_snapshot_id = snapshots.id AND snapshots.withdrawn_at IS NULL AND NOT articles.suppressed.
"""
from __future__ import annotations

import base64
import binascii
import re
from datetime import UTC, date, datetime
from typing import Any, NamedTuple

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

# OFFSET cursors (ranked / search) are capped so a crafted deep cursor cannot force Postgres to sort
# and discard an unbounded number of rows (a CPU/latency DoS on every keystroke) and so an absurd
# value never overflows the int8 the OFFSET binds to (a 500). ~20 pages at LIMIT_MAX.
MAX_OFFSET = 1000

# D-034: Voices is personal writing. Membership needs both halves:
#   * the *source* is a personal blog (`sources.source_type`; joined live, not the copy the publish
#     step wrote into public_doc), and
#   * the piece is personal writing — filed under the voices section, or an opinion/interview form.
# So an outlet's opinion column stays in Industry & society, and a blog's plain news item stays in
# its own section too: the Voices page previews personal writing, the news columns keep the news.
VOICE_SOURCE_TYPE = "independent_blog"


def _voices_clause(negate: bool = False) -> tuple[str, list[Any]]:
    """WHERE fragment selecting (or excluding) the Voices set; use with the ``src`` join."""
    personal_writing = ("(s.public_doc->>'section' = 'voices' OR s.public_doc->'forms' ? 'opinion' "
                        "OR s.public_doc->'forms' ? 'interview')")
    inner = f"src.source_type = %s AND {personal_writing}"
    return (f" AND NOT ({inner})" if negate else f" AND {inner}", [VOICE_SOURCE_TYPE])


# Front-page lead (D-034): the day's AI-development story. A doc "carries a development topic" when
# any of its topic tags is in [ranking].top_pick_topics; its topic list is read defensively because
# older snapshots may hold anything in that key.
_TOPICS_JSON = ("CASE WHEN jsonb_typeof(s.public_doc->'topics') = 'array' "
                "THEN s.public_doc->'topics' ELSE '[]'::jsonb END")
_HAS_TOPIC_N = (f"(SELECT count(*) FROM jsonb_array_elements_text({_TOPICS_JSON}) AS tp(v) "
                f"WHERE tp.v = ANY(%s)) > 0")
_NO_TOPICS = f"jsonb_array_length({_TOPICS_JSON}) = 0"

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
    if value > MAX_OFFSET:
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
    if section == "voices":
        # D-034: personal blogs only (OPN-01 narrowed by source, see _voices_clause).
        clause, clause_params = _voices_clause()
        sql += clause
        params += clause_params
    elif section:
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
    """Personal writing from personal-blog sources only (D-034), ordered by recency.

    Before D-034 this was "any opinion/interview piece, or the voices section", so a newsroom's
    opinion column read as a Voice; now the source has to be an ``independent_blog`` as well.
    """
    clause, clause_params = _voices_clause()
    return latest(cursor=cursor, limit=limit, form=form, topic=topic, source=source, section=section,
                  extra_where=clause, extra_params=clause_params)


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
    if items and (has_more or scanned < len(rows)) and offset + scanned <= MAX_OFFSET:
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
        snap = c.execute(
            "SELECT * FROM trend_snapshots WHERE id = %s AND status IN ('published','empty')",
            (snapshot_id,)).fetchone()
        if snap is None:
            return None
        items = _item_rows(c, snap["id"])
    return _block_from_snapshot(snap, items)


# ─────────────── home ───────────────

def _ranking_cfg() -> dict[str, Any]:
    return pipeline_config().get("ranking") or {}


def _top_pick_sections() -> list[str]:
    """``[ranking].top_pick_sections``: columns an untagged story may still lead from."""
    return [str(k) for k in (_ranking_cfg().get("top_pick_sections") or []) if str(k).strip()]


def _top_pick_topics() -> list[str]:
    """``[ranking].top_pick_topics``: the screen topic keys that mean AI *development*."""
    return [str(t).strip().lower() for t in (_ranking_cfg().get("top_pick_topics") or [])
            if str(t).strip()]


def _top_pick_blocking_topics() -> list[str]:
    """``[ranking].top_pick_blocking_topics``: society topics that keep an outside-column story off the lead."""
    return [str(t).strip().lower() for t in (_ranking_cfg().get("top_pick_blocking_topics") or [])
            if str(t).strip()]


def _top_pick_clause(tier: str = "section") -> tuple[str, list[Any]]:
    """WHERE fragment for a story that may lead the front page (D-034), by tier.

    ``section``: a story filed under one of ``top_pick_sections`` (Models & research, Open source) —
    the development columns themselves. ``topic``: a story from any other column that carries a
    development topic (``top_pick_topics``) and none of ``top_pick_blocking_topics`` (policy, labour,
    censorship, culture): an industry story about inference clusters may lead on a day without a
    development-column story, a customer-service labour story tagged ``agents`` may not. Voices never
    lead. With both lists empty only the Voices exclusion applies (the pre-D-034 rule).
    """
    sections, topics = _top_pick_sections(), _top_pick_topics()
    sql, params = _voices_clause(negate=True)
    if not sections and not topics:
        return sql, params
    if tier == "section":
        if not sections:
            return sql + " AND false", params
        params.append(sections)
        return sql + " AND s.public_doc->>'section' = ANY(%s)", params
    if not topics:
        return sql + " AND false", params
    sql += " AND " + _HAS_TOPIC_N
    params.append(topics)
    blocking = _top_pick_blocking_topics()
    if blocking:
        sql += " AND NOT " + _HAS_TOPIC_N
        params.append(blocking)
    return sql, params


def _lead_floors() -> tuple[float, int]:
    """``[ranking].top_pick_min_appeal`` / ``top_pick_min_chars`` (D-036)."""
    cfg = _ranking_cfg()
    return float(cfg.get("top_pick_min_appeal", 0.6) or 0.0), int(cfg.get("top_pick_min_chars", 1500) or 0)


def _ranked_docs(*, section: str | None, hours: int, exclude_id: str | None, limit: int,
                 require_summary: bool = False, top_pick_tier: str | None = None,
                 lead: bool = False) -> list[dict[str, Any]]:
    where = f" AND {_SORT_TS} >= now() - make_interval(hours => %s)"
    params: list[Any] = [hours]
    if section == "voices":
        # D-034: the Voices column is personal writing from personal blogs, not any outlet's column.
        clause, clause_params = _voices_clause()
        where += clause
        params += clause_params
    elif section:
        where += " AND s.public_doc->>'section' = %s"
        params.append(section)
    if require_summary:
        where += " AND s.public_doc->>'mode' <> 'link_only'"
    if top_pick_tier:
        clause, clause_params = _top_pick_clause(top_pick_tier)
        where += clause
        params += clause_params
    if exclude_id:
        where += " AND s.public_doc->>'id' <> %s"
        params.append(exclude_id)
    if lead:
        # D-036: a lead is a story a non-specialist would want, and a whole article (not a brief/teaser).
        min_appeal, min_chars = _lead_floors()
        where += (" AND (s.public_doc->>'lead_appeal')::double precision >= %s"
                  " AND (s.public_doc->>'body_chars')::int >= %s")
        params += [min_appeal, min_chars]
    # The stored score is fixed at publish time, so the front page decays it by age: a strong story from
    # yesterday still beats a weak one from today, but a backlog batch cannot hold the front page for a week.
    half_life = float(pipeline_config().get("ranking", {}).get("home_half_life_hours", 24) or 24)
    decayed = (f"(s.public_doc->>'score')::double precision * "
               f"power(0.5, GREATEST(extract(epoch FROM now() - {_SORT_TS}), 0) / 3600.0 / %s)")
    if lead:
        decayed += " * (s.public_doc->>'lead_appeal')::double precision"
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


def _top_pick() -> schemas.StoryCard | None:
    """The front-page lead: an AI-development story if one exists (D-034).

    Ladder: a development-column story of the last 48 hours, then a development-topic story from
    another column (no society topics), then the same two over 7 days, and only when nothing
    qualifies the pre-D-034 rule (best decayed story of 48 hours), so a quiet day still has a lead.
    The four development rungs also need lead appeal and length (D-036) and rank by decayed score ×
    lead_appeal, so a rigorous specialist note or a feed teaser no longer leads on depth alone.
    """
    ladder = ((48, "section"), (48, "topic"), (24 * 7, "section"), (24 * 7, "topic"), (48, None))
    for hours, tier in ladder:
        rows = _ranked_docs(section=None, hours=hours, exclude_id=None, limit=1,
                            require_summary=True, top_pick_tier=tier, lead=tier is not None)
        if rows:
            return schemas.StoryCard.model_validate(rows[0]["doc"])
    return None


def home() -> schemas.HomeResponse:
    top_pick = _top_pick()
    top_id = top_pick.id if top_pick else None

    order = pipeline_config().get("sections", {}).get("order", DEFAULT_SECTION_ORDER) \
        or DEFAULT_SECTION_ORDER
    # Each story appears in one column only. Voices picks first (a personal blog's piece belongs in
    # Voices even when the screener filed it under another section), then the rest in display order.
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


def _story_match(q: str) -> tuple[str, list[Any]]:
    """The story-text condition (search_text / search_tsv of a current snapshot) and its parameters."""
    like = f"%{_escape_like(q)}%"
    if has_cjk(q):
        return "s.search_text ILIKE %s ESCAPE '\\'", [like]
    text = "(s.search_tsv @@ websearch_to_tsquery('simple', %s) OR s.search_text ILIKE %s ESCAPE '\\')"
    return text, [q, like]


_ANNOTATED_BY = ("EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(s.public_doc->'annotations', "
                "'[]'::jsonb)) el WHERE el->'glossary'->>'id' = %s)")


class SearchResults(NamedTuple):
    """One search answer: the story page, the glossary hits, and the D-033 extras."""

    page: schemas.Page[schemas.SearchHit]
    glossary: list[dict[str, Any]]
    exact: dict[str, Any] | None
    people: list[schemas.PersonHit]
    story_count: int


def _story_total(where: str, cond: str, cond_params: list[Any]) -> int:
    sql = f"SELECT count(*) AS n {_CURRENT_FROM}{where} AND {cond}"
    with db.conn() as c:
        return int(c.execute(sql, cond_params).fetchone()["n"])


def _annotated_only_count(where: str, cond: str, cond_params: list[Any], exact_id: str) -> int:
    """Stories that annotate the exact term without containing the query text (they join the hits)."""
    sql = (f"SELECT count(*) AS n {_CURRENT_FROM}{where} AND {_ANNOTATED_BY} AND NOT ({cond})")
    with db.conn() as c:
        return int(c.execute(sql, [exact_id, *cond_params]).fetchone()["n"])


def _annotation_rows(entry_id: str, limit: int) -> list[dict[str, Any]]:
    """Current stories that annotate this glossary entry (the exact term's own appearances)."""
    sql = (f"{_select_rows()}, s.search_text AS search_text {_CURRENT_FROM} AND {_ANNOTATED_BY} "
           f"ORDER BY {_SORT_TS} DESC, s.id DESC LIMIT %s")
    with db.conn() as c:
        return c.execute(sql, [entry_id, limit]).fetchall()


def search(q: str, *, cursor: str | None = None, limit: int | None = None) -> SearchResults:
    """Search over CURRENT snapshots (AC-27): stories, glossary hits, the exact term, and people.

    Stories come from snapshot search_text; when the query names a glossary entry exactly, the stories
    that annotate that entry join the list after the text matches (deduped), and their total is
    reported as ``story_count``. The first two result fields stay ``(page, glossary)`` so callers
    written before D-033 keep working.
    """
    q = (q or "").strip()
    if not q:
        return SearchResults(schemas.Page[schemas.SearchHit](items=[], next_cursor=None), [], None, [], 0)

    glossary_hits: list[dict[str, Any]] = []
    exact: dict[str, Any] | None = None
    try:
        from cain.glossary import lookup as glossary_lookup
        glossary_hits, _ = glossary_lookup.search(q, limit=5)
        exact = glossary_lookup.exact_match(q)
    except Exception:  # noqa: BLE001 - search must work even if the glossary module is unavailable
        glossary_hits, exact = [], None
    if exact:
        glossary_hits = [h for h in glossary_hits if h["id"] != exact["id"]]
    exact_id = exact["id"] if exact else None

    limit = _clamp_limit(limit)
    offset = decode_offset_cursor(cursor)
    where, _ = _filter_clause(form=None, topic=None, source=None, section=None)
    cond, cond_params = _story_match(q)
    if has_cjk(q):
        order = f"similarity(s.search_text, %s) DESC, {_SORT_TS} DESC, s.id ASC"
        order_params: list[Any] = [q]
    else:
        order = ("(s.search_tsv @@ websearch_to_tsquery('simple', %s)) DESC, "
                 f"ts_rank(s.search_tsv, websearch_to_tsquery('simple', %s)) DESC NULLS LAST, "
                 f"{_SORT_TS} DESC, s.id ASC")
        order_params = [q, q]
    sql = (f"{_select_rows()}, s.search_text AS search_text {_CURRENT_FROM}{where} AND {cond} "
           f"ORDER BY {order} LIMIT %s OFFSET %s")
    with db.conn() as c:
        rows = c.execute(sql, cond_params + order_params + [limit + 1, offset]).fetchall()
    has_more = len(rows) > limit
    page_rows = rows[:limit]

    items = [schemas.SearchHit.model_validate({**r["doc"], "snippet": _snippet(r["search_text"], q)})
             for r in page_rows]
    if exact_id:
        seen = {hit.id for hit in items}
        for r in _annotation_rows(exact_id, limit * 2):
            if len(items) >= limit:
                break
            if r["doc"]["id"] in seen:
                continue
            seen.add(r["doc"]["id"])
            items.append(schemas.SearchHit.model_validate(
                {**r["doc"], "snippet": _snippet(r["search_text"], q)}))

    if has_more:
        story_count = _story_total(where, cond, cond_params)
    else:
        story_count = offset + len(page_rows)
    if exact_id:
        story_count += _annotated_only_count(where, cond, cond_params, exact_id)

    next_cursor = (encode_offset_cursor(offset + len(page_rows))
                   if has_more and page_rows and offset + len(page_rows) <= MAX_OFFSET else None)
    return SearchResults(
        schemas.Page[schemas.SearchHit](items=items, next_cursor=next_cursor),
        glossary_hits,
        exact,
        people_matching(q),
        story_count,
    )


# ─────────────── latest counts (D-033) ───────────────

def latest_counts(*, days: int = 7) -> schemas.FeedCounts:
    """Stories published (or found) in the last `days` days, in total and per section / form."""
    where, params = _filter_clause(form=None, topic=None, source=None, section=None)
    where += f" AND {_SORT_TS} >= now() - make_interval(days => %s)"
    params.append(days)
    sql = (f"SELECT s.public_doc->>'section' AS section, s.public_doc->'forms' AS forms, "
           f"count(*) AS n {_CURRENT_FROM}{where} GROUP BY 1, 2")
    with db.conn() as c:
        rows = c.execute(sql, params).fetchall()
    by_section: dict[str, int] = {}
    by_form: dict[str, int] = {}
    total = 0
    for r in rows:
        n = int(r["n"])
        total += n
        if r["section"]:
            by_section[r["section"]] = by_section.get(r["section"], 0) + n
        for form in (r["forms"] or []):
            if isinstance(form, str) and form:
                by_form[form] = by_form.get(form, 0) + n
    return schemas.FeedCounts(week_total=total, by_section=by_section, by_form=by_form)


# ─────────────── people matching a query (D-033) ───────────────

PERSON_LIMIT = 4

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])|(?<=[。！？；])\s*")
_ROLE_MAX_CHARS = 80
_ABBREVIATION_MIN_CHARS = 12

_PERSON_IN_PUBLIC = (
    "EXISTS (SELECT 1 FROM publication_snapshots s "
    "JOIN articles a ON a.current_snapshot_id = s.id "
    "WHERE s.withdrawn_at IS NULL AND NOT a.suppressed "
    "AND EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(s.public_doc->'entities', "
    "'[]'::jsonb)) el WHERE el->>'id' = e.id))"
)

_PERSON_LAST_SEEN = (
    "(SELECT max(COALESCE((s.public_doc->>'published_at')::timestamptz, a.discovered_at)) "
    "FROM publication_snapshots s JOIN articles a ON a.current_snapshot_id = s.id "
    "WHERE s.withdrawn_at IS NULL AND NOT a.suppressed "
    "AND EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(s.public_doc->'entities', "
    "'[]'::jsonb)) el WHERE el->>'id' = e.id))"
)


def _first_sentence(text: str, *, limit: int = _ROLE_MAX_CHARS) -> str | None:
    """The first sentence of an intro, capped at `limit` characters (ellipsis when it is cut).

    A leading fragment shorter than ``_ABBREVIATION_MIN_CHARS`` ("Dr.", "Ph.D.") is an abbreviation,
    not a sentence, so the next fragment joins it.
    """
    parts = [p.strip() for p in _SENTENCE_SPLIT.split(text or "") if p.strip()]
    if not parts:
        return None
    sentence = parts[0]
    idx = 1
    while len(sentence) < _ABBREVIATION_MIN_CHARS and idx < len(parts):
        sentence = f"{sentence} {parts[idx]}"
        idx += 1
    if len(sentence) > limit:
        cut = sentence[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:")
        sentence = f"{(cut or sentence[: limit - 1]).rstrip()}…"
    return sentence or None


def _role_from_profile(profile: dict[str, Any]) -> str | None:
    """The newest role as "role, org"; else the first sentence of the sourced intro; else nothing."""
    roles = [r for r in (profile.get("roles") or []) if isinstance(r, dict)]
    if roles:
        newest = max(roles, key=lambda r: str(r.get("as_of") or ""))
        role = str(newest.get("role") or "").strip()
        org = str(newest.get("org") or "").strip()
        label = ", ".join(x for x in (role, org) if x)
        if label:
            return label
    background = profile.get("background")
    if isinstance(background, dict):
        return _first_sentence(str(background.get("text_en") or ""))
    return None


def people_matching(q: str, *, limit: int = PERSON_LIMIT) -> list[schemas.PersonHit]:
    """Up to `limit` people whose name matches the query and who appear in a current published story.

    Only registry-approved people, or ones the pipeline profiled (they carry a sourced intro), are
    offered — an unreviewed name we know nothing about is not a search result.
    """
    like = f"%{_escape_like(q)}%"
    sql = f"""
        SELECT e.id, e.name_en, e.name_zh, e.profile, {_PERSON_LAST_SEEN} AS last_seen
        FROM entities e
        WHERE e.kind = 'person'
          AND (e.status = 'approved' OR jsonb_typeof(e.profile->'background') = 'object')
          AND (e.name_en ILIKE %s ESCAPE '\\' OR e.name_zh ILIKE %s ESCAPE '\\')
          AND {_PERSON_IN_PUBLIC}
        ORDER BY last_seen DESC NULLS LAST, e.name_en ASC NULLS LAST, e.id ASC
        LIMIT %s
    """
    with db.conn() as c:
        rows = c.execute(sql, [like, like, max(1, int(limit))]).fetchall()
    hits = []
    for r in rows:
        hits.append(schemas.PersonHit(
            id=r["id"], name_en=r["name_en"], name_zh=r["name_zh"],
            role=_role_from_profile(r["profile"] or {}),
        ))
    return hits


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


# ─────────────── people photos (D-033) ───────────────

def person_photo(c: Any, entity_id: str) -> schemas.PersonPhoto | None:
    """The licence metadata of a stored Commons photo, or None. The bytes stay behind the /photo URL."""
    row = c.execute(
        "SELECT license, credit, file_page_url FROM entity_photos WHERE entity_id = %s", (entity_id,)
    ).fetchone()
    if row is None:
        return None
    return schemas.PersonPhoto(url=f"/api/people/{entity_id}/photo", license=row["license"],
                               credit=row["credit"], file_page_url=row["file_page_url"])


def person_photo_bytes(c: Any, entity_id: str) -> dict[str, Any] | None:
    """The stored photo itself with its mime type (for /api/people/{id}/photo)."""
    return c.execute("SELECT bytes, mime FROM entity_photos WHERE entity_id = %s", (entity_id,)).fetchone()
