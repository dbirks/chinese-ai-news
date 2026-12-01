"""D-034 trend themes: a theme developing across *different* stories (docs/DECISIONS.md D-034).

Clustering (:mod:`cain.trends.cluster`) groups articles that share one event or entity, so a week of
honest coverage lands in ~190 clusters of one article each and nothing clears the D-034 floors
(≥2 sources, ≥3 articles). The owner's answer is a different question: not "who reported this launch"
but "what is *developing* here" — *Concerns about recursive self-improvement grow*, *Labs race to cut
inference costs*. That is a model judgement across separate stories, so this module asks for it
directly: one ``trend_themes`` call per snapshot over the window's published articles.

What keeps it honest:

* **Input** (:func:`theme_input`) is our own published English (summary topics, reviewed English
  titles and the first TL;DR bullet), newest first, capped, and still delimited as untrusted data in
  the prompt — a translated headline is model text, not instructions (SEC-01). Rumour-only coverage
  is left out: an event cluster can print ``confirmation: rumor``, a theme has no cluster to carry
  that flag, so a theme would launder it (TREND-05).
* **Validation** (:func:`validate`) maps the model's ``[aN]`` refs back to article ids and drops
  anything it cannot support: unknown refs, a theme resting on one source, a theme with fewer than
  ``[trends].min_articles`` articles, a theme whose title just repeats an article headline, and a
  theme that is only a re-listing of an earlier kept theme (subset). An article may sit in two
  themes; a theme may not be a copy of one.
* **Failure** (a dead model, invalid output) yields *no themes*, logged — never a made-up theme. A
  token-budget pause is systemic and re-raised, exactly as in :mod:`cain.trends.snapshot`.
* **Storage**: a theme item has ``cluster_id`` NULL (migration 0006) and kind ``'topic'``; its score
  is a deterministic size measure (articles × distinct sources, normalised), not the five-component
  cluster score, and its ``components`` stay empty because claiming ``I/B/M/F/E`` numbers we did not
  compute would be a fake explanation.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from cain import db, ids, log
from cain.config import pipeline_config
from cain.jobs.runner import BudgetPaused
from cain.pipeline.runs import run_model
from cain.pipeline.schemas import TrendThemesOutput, _clip_sentences
from cain.prompts import Prompt, render, wrap_untrusted
from cain.prompts import load as load_prompt
from cain.trends import cluster as clustering
from cain.trends import score as scoring

logger = log.get("trends.themes")

__all__ = ["Theme", "compute", "input_text", "item_rows", "max_articles", "theme_input",
           "validate", "window_hours"]

DEFAULT_WINDOW_HOURS = 168
DEFAULT_MAX_ARTICLES = 120
BULLET_MAX_CHARS = 200
MAX_ITEMS = 6
#: the same 24 h emerging horizon the cluster labels use (cain.trends.score)
EMERGING_AFTER = scoring.EMERGING_MAX_AGE
#: articles × distinct sources at which a theme's size score saturates (see :func:`_size_score`)
SCORE_CEILING = 20.0
#: the ``[a3]`` tags the model answers with (it may drop the brackets or the "a")
_REF_PATTERNS = (re.compile(r"^\[?a(\d+)\]?$"), re.compile(r"^#?(\d+)$"))
#: room for the prompt's own scaffolding (`ARTICLES:` + the untrusted delimiters) inside the budget
_PROMPT_RESERVE_CHARS = 200


class Theme:
    """One validated theme: a title, an overview and the articles that support it."""

    def __init__(self, *, title_en: str, title_zh: str | None, synthesis: str,
                 articles: list[dict[str, Any]]) -> None:
        self.title_en = title_en
        self.title_zh = title_zh
        self.synthesis = synthesis
        self.articles = articles  # newest first

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Theme({self.title_en!r}, {len(self.articles)} articles)"

    @property
    def article_ids(self) -> list[str]:
        return [row["article_id"] for row in self.articles]

    @property
    def sources(self) -> set[str]:
        return {row["independent_group"] for row in self.articles}

    @property
    def first_seen_at(self) -> datetime | None:
        times = [row["effective_at"] for row in self.articles if row["effective_at"]]
        return min(times) if times else None

    @property
    def last_seen_at(self) -> datetime | None:
        times = [row["effective_at"] for row in self.articles if row["effective_at"]]
        return max(times) if times else None

    def label(self, now: datetime) -> str:
        """'emerging' while the theme's first article is under a day old, else 'established'."""
        first = self.first_seen_at
        return "emerging" if first is not None and now - first < EMERGING_AFTER else "established"

    def score(self) -> float:
        return _size_score(len(self.articles), len(self.sources))


def _cfg() -> dict[str, Any]:
    return pipeline_config().get("trends") or {}


def window_hours() -> int:
    """``[trends].theme_window_hours`` — the window the theme pass reads (default 168 = 7 days)."""
    try:
        return max(1, int(_cfg().get("theme_window_hours", DEFAULT_WINDOW_HOURS)))
    except (TypeError, ValueError):
        return DEFAULT_WINDOW_HOURS


def max_articles() -> int:
    """``[trends].theme_max_articles`` — how many articles one call may see (newest first)."""
    try:
        return max(3, int(_cfg().get("theme_max_articles", DEFAULT_MAX_ARTICLES)))
    except (TypeError, ValueError):
        return DEFAULT_MAX_ARTICLES


def _max_input_chars() -> int:
    budget = pipeline_config().get("budget") or {}
    try:
        return max(2000, int(budget.get("stage_max_input_chars", 24000)))
    except (TypeError, ValueError):
        return 24000


# ───────────────────────────── input ─────────────────────────────


def _rows(c: Any, since: datetime, limit: int) -> list[dict[str, Any]]:
    """Published, non-withdrawn, non-suppressed articles with a reviewed English summary, newest first.

    Same evidence rules as :func:`cain.trends.cluster.fetch_evidence` (the summary must have passed
    its own review, so a theme is never built on unreviewed text); time is the source publication
    time with discovery time as the fallback. Syndicated copies stay in the list (they are published
    coverage), and the prompt is explicit that one launch repeated by several sources is not a theme.
    """
    return c.execute(
        """
        SELECT a.id AS article_id, a.source_id, s.name AS source_name, s.affiliation,
               sv.id AS summary_id, sv.title_en, sv.data AS summary_data,
               COALESCE(a.published_at, a.discovered_at) AS effective_at
        FROM articles a
        JOIN publication_snapshots ps
          ON ps.id = a.current_snapshot_id AND ps.withdrawn_at IS NULL
        JOIN sources s ON s.id = a.source_id
        JOIN summary_versions sv ON sv.id = ps.summary_id AND sv.status IN ('passed', 'passed_minor')
        WHERE a.status NOT IN ('withdrawn', 'blocked') AND NOT a.suppressed
          AND COALESCE(a.published_at, a.discovered_at) >= %s
        ORDER BY COALESCE(a.published_at, a.discovered_at) DESC, a.id
        LIMIT %s
        """,
        (since, limit),
    ).fetchall()


def _bullet(data: dict[str, Any]) -> str:
    for claim in data.get("tldr") or []:
        text = re.sub(r"\s+", " ", str(claim.get("text") or "")).strip()
        if text:
            return text[:BULLET_MAX_CHARS]
    return ""


def _topics(data: dict[str, Any]) -> list[str]:
    return [str(t).strip() for t in (data.get("topics") or []) if str(t).strip()][:8]


def _independent_group(row: dict[str, Any]) -> str:
    """The same independence rule the cluster path uses: affiliated sources count as one voice."""
    return row["affiliation"] or f"source:{row['source_id']}"


def input_text(c: Any, since: datetime, limit: int) -> tuple[str, list[dict[str, Any]]]:
    """The delimited article list plus the rows behind it (index 0 = ``[a1]``).

    Lines are emitted newest first; when the list would overrun ``[budget].stage_max_input_chars`` the
    **oldest** lines are dropped, so the freshest coverage is always in front of the model.
    """
    rows = _rows(c, since, limit)
    # Rumour-only coverage is not evidence for a theme (TREND-05): an event cluster can print
    # ``confirmation: rumor``, a theme item has no cluster to carry that flag, so folding a rumour
    # into a theme would launder it. Those articles stay in the cluster path, out of this input.
    rumors = [row for row in rows if clustering.rumor_only(row["summary_data"])]
    if rumors:
        rows = [row for row in rows if not clustering.rumor_only(row["summary_data"])]
        logger.info("trend_theme_input_rumors_dropped", extra={"dropped": len(rumors)})
    used = _PROMPT_RESERVE_CHARS + 1
    kept: list[dict[str, Any]] = []
    lines: list[str] = []
    ceiling = _max_input_chars()
    for index, row in enumerate(rows, start=1):
        data = row["summary_data"] or {}
        topics = ", ".join(_topics(data)) or "none"
        title = re.sub(r"\s+", " ", str(row["title_en"] or "")).strip()[:200]
        bullet = _bullet(data)
        line = (f"[a{index}] source: {row['source_name']} | topics: {topics} | {title}"
                + (f" — {bullet}" if bullet else ""))
        if kept and used + len(line) + 2 > ceiling:
            logger.info("trend_theme_input_capped",
                        extra={"kept": len(kept), "dropped": len(rows) - index + 1})
            break
        used += len(line) + 2
        kept.append({**row, "ref": f"a{index}", "independent_group": _independent_group(row),
                     "topics": _topics(data), "bullet": bullet})
        lines.append(line)
    return "\n".join(lines), kept


def theme_input(c: Any, window: int | None = None, now: datetime | None = None) -> tuple[str, list[dict[str, Any]]]:
    """``(input text, rows)`` for one theme pass; the text is empty when there is nothing to read."""
    moment = now or datetime.now(UTC)
    hours = window_hours() if window is None else int(window)
    return input_text(c, moment - timedelta(hours=hours), max_articles())


# ───────────────────────────── validation ─────────────────────────────


def _by_ref(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {row["ref"]: row for row in rows}


def _tag_to_ref(tag: Any) -> str | None:
    """``"[a3]"``/``"a3"``/``"3"`` → ``"a3"``; anything else is not a ref we can honour."""
    text = re.sub(r"\s+", "", str(tag or "")).lower()
    for pattern in _REF_PATTERNS:
        match = pattern.match(text)
        if match:
            return f"a{match.group(1)}"
    return None


def _size_score(articles: int, sources: int) -> float:
    """Deterministic theme size on the 0..1 scale the rail already stores: articles × sources."""
    return round(min(1.0, (articles * sources) / SCORE_CEILING), 4)


def _title_is_an_article_headline(title: str, rows: list[dict[str, Any]]) -> bool:
    """True when the theme title is just one of the window's article titles, case/punctuation aside."""
    wanted = re.sub(r"[^0-9a-z一-鿿]+", "", title.lower())
    if not wanted:
        return True  # nothing left of the title: it explains nothing
    for row in rows:
        other = re.sub(r"[^0-9a-z一-鿿]+", "", str(row["title_en"] or "").lower())
        if other and other == wanted:
            return True
    return False


def validate(data: TrendThemesOutput, rows: list[dict[str, Any]], *,
             minimum_sources: int | None = None, minimum_articles: int | None = None) -> list[Theme]:
    """The themes the model actually supported, in the model's own order.

    Floors are the same ``[trends]`` knobs the cluster path uses (a theme is a trend, so it must clear
    the same bar); refs that do not exist are dropped before counting, never guessed at.
    """
    index = _by_ref(rows)
    floors = (scoring.min_independent_sources() if minimum_sources is None else minimum_sources,
              scoring.min_articles() if minimum_articles is None else minimum_articles)
    min_sources, min_articles = floors
    kept: list[Theme] = []
    for raw in data.themes[:MAX_ITEMS]:
        seen: set[str] = set()
        members: list[dict[str, Any]] = []
        for tag in raw.article_refs:
            ref = _tag_to_ref(tag)
            row = index.get(ref or "")
            if row is None or row["article_id"] in seen:
                continue
            seen.add(row["article_id"])
            members.append(row)
        members.sort(key=lambda r: r["effective_at"] or datetime.min.replace(tzinfo=UTC), reverse=True)
        sources = {row["independent_group"] for row in members}
        if len(members) < min_articles or len(sources) < min_sources:
            logger.info("trend_theme_dropped",
                        extra={"title_en": raw.title_en[:80], "articles": len(members),
                               "sources": len(sources), "min_articles": min_articles,
                               "min_sources": min_sources})
            continue
        if _title_is_an_article_headline(raw.title_en, rows):
            # the model copied one article's headline instead of naming a theme (any headline in the
            # window, not only its own members: the rail must never read as a duplicated story)
            logger.info("trend_theme_dropped", extra={"title_en": raw.title_en[:80],
                                                     "reason": "title_repeats_an_article"})
            continue
        theme = Theme(title_en=raw.title_en.strip()[:120], title_zh=raw.title_zh,
                      synthesis=_clip_sentences(raw.synthesis, 900), articles=members)
        ids_now = set(theme.article_ids)
        if any(ids_now <= set(earlier.article_ids) for earlier in kept):
            # not a new theme, just a shorter list of the same articles (D-034)
            logger.info("trend_theme_dropped", extra={"title_en": theme.title_en[:80],
                                                     "reason": "subset_of_earlier_theme"})
            continue
        kept.append(theme)
    return kept


# ───────────────────────────── the pass ─────────────────────────────


def _synthesize(text: str, rows: list[dict[str, Any]], prompt: Prompt) -> tuple[str, list[Theme]]:
    """One model call → (run_id, validated themes). Raises; the caller decides what a failure means."""
    user = render(prompt, articles=wrap_untrusted("theme-window", text))
    run_id, data, _result = run_model(
        stage="trend_themes",
        role="trend_themes",
        schema=TrendThemesOutput,
        prompt=prompt,
        user=user,
        input_artifact_ids=[row["summary_id"] for row in rows if row["summary_id"]],
    )
    return run_id, validate(data, rows)


def compute(window: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Run the theme pass once; returns ``{"themes": [...], "run_id": ..., "articles": n, "note": ...}``.

    Never raises for a model problem: an outage, an invalid answer or a missing prompt all mean *no
    themes* with a log line (TREND-06/07 — inventing a theme is worse than showing none). A
    ``BudgetPaused`` is re-raised: it is a systemic stop, and the trends job must park rather than
    publish a rail that silently lost its theme pass.
    """
    moment = now or datetime.now(UTC)
    with db.conn() as c:
        text, rows = theme_input(c, window, moment)
    out: dict[str, Any] = {"themes": [], "run_id": None, "articles": len(rows)}
    groups = {row["independent_group"] for row in rows}
    if len(rows) < scoring.min_articles() or len(groups) < scoring.min_independent_sources():
        # the floors are known up front: no model call can be needed for a window this thin
        out["note"] = (f"not enough published coverage in the window "
                       f"({len(rows)} articles from {len(groups)} sources)")
        return out
    try:
        prompt = load_prompt("trend_themes")
    except FileNotFoundError as exc:  # a deployment without the prompt: honest, not fatal
        out["note"] = f"prompt unavailable: {exc}"
        logger.warning("trend_themes_prompt_missing", extra={"detail": str(exc)[:300]})
        return out
    try:
        run_id, themes = _synthesize(text, rows, prompt)
    except BudgetPaused:
        raise  # every item would lose its theme pass; park the job (PIPE-07)
    except Exception as exc:  # noqa: BLE001 - contained: the cluster path still runs
        out["note"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        logger.warning("trend_themes_failed", extra={"error": type(exc).__name__,
                                                     "detail": str(exc)[:300]})
        return out
    out["run_id"] = run_id
    out["themes"] = themes
    if not themes:
        out["note"] = "model found no theme"
    logger.info("trend_themes_pass", extra={"articles": len(rows), "themes": len(themes),
                                            "run_id": run_id})
    return out


def item_rows(themes: list[Theme], run_id: str | None, now: datetime) -> list[dict[str, Any]]:
    """Theme items in the shape ``snapshot`` inserts (rank assigned by the caller)."""
    return [
        {
            "id": ids.new_id("tri"),
            "cluster_id": None,  # a theme is not an event cluster (migration 0006)
            "kind": "topic",
            "label": theme.label(now),
            "title_en": theme.title_en[:120],
            "title_zh": theme.title_zh,
            "synthesis": _clip_sentences(theme.synthesis, 900),
            "synthesis_run_id": run_id,
            "score": theme.score(),
            # no I/B/M/F/E for a theme: those components belong to the cluster scorer (see module doc)
            "components": {},
            "independent_sources": len(theme.sources),
            "total_mentions": len(theme.article_ids),
            "first_seen_at": theme.first_seen_at,
            "last_seen_at": theme.last_seen_at,
            "article_ids": theme.article_ids,
        }
        for theme in themes
    ]
