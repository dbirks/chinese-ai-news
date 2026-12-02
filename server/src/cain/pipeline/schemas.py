"""Pydantic output schemas for every model stage (validated before persistence — SEC-01, API-02).

These are part of the shared contract (docs/ARCHITECTURE.md §5). Prompts live in cain/prompts/<stage>.vN.md.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Score = float | None
SectionKey = Literal["models_research", "voices", "open_source", "industry_society"]
Form = Literal["news", "research", "tutorial", "engineering_blog", "opinion", "interview", "announcement",
               "community", "release", "roundup", "other"]


def _clamp(v: float | None) -> float | None:
    if v is None:
        return None
    return max(0.0, min(1.0, float(v)))


# ─── leniency: repair near-miss model output instead of discarding a whole summary over one field ───
_CLAIM_TYPES = {"author_claim", "attributed_opinion", "reported_fact", "research_claim", "announcement"}
_ENTITY_KINDS = {"person", "organization", "model", "project"}
_ROLES = {"author", "subject", "quoted", "mentioned", "interviewer"}
_EVENT_KINDS = {"model_release", "funding", "paper", "policy", "interview", "debate", "other"}
_MODALITIES = {"reported", "announced", "rumored", "hypothetical"}


def _clip(v, n):
    return v[:n] if isinstance(v, str) else v


def _clip_sentences(v: str, n: int) -> str:
    """Shorten prose to at most ``n`` characters at a sentence end, never mid-word (D-035: trend overviews were
    cut at a fixed length — "toward self-im"). Falls back to the last word boundary with an ellipsis."""
    v = v.strip()
    if len(v) <= n:
        return v
    head = v[:n]
    end = max(head.rfind(mark) for mark in (". ", "! ", "? ", "。", "！", "？"))
    if end >= n // 2:
        return head[: end + 1].rstrip()
    if head.endswith((".", "!", "?", "。")):
        return head
    return head[: head.rfind(" ")].rstrip(" ,;:") + "…" if " " in head else head[: n - 1] + "…"


def _repair_summary(d: dict) -> dict:
    """Clamp lengths, map unknown enum values to safe defaults, drop unusable items.

    Content is never invented: unknown claim types become "author_claim" (still attributed and still reviewed
    by the independent summary review), entities of unknown kind are dropped, events of unknown kind become
    "other" and unknown modality becomes "reported".
    """
    d = dict(d)
    d["title_en"] = _clip(d.get("title_en") or "", 300)
    claims = []
    for c in (d.get("tldr") or [])[:6]:
        if not isinstance(c, dict) or not str(c.get("text") or "").strip():
            continue
        c = dict(c)
        c["text"] = _clip(str(c["text"]), 400)
        if c.get("claim_type") not in _CLAIM_TYPES:
            c["claim_type"] = "author_claim"
        c["segment_ids"] = [str(x) for x in (c.get("segment_ids") or [])][:12]
        claims.append(c)
    d["tldr"] = claims
    d["thesis"] = _clip(d.get("thesis"), 400)
    # D-034: the reader's TL;DR carries at most two caveats (see summarize.v4 rule 6).
    d["caveats"] = [c for c in (_clip(str(x), 400) for x in (d.get("caveats") or [])) if c.strip()][:2]
    ents = []
    for e in d.get("entities") or []:
        if not isinstance(e, dict) or e.get("kind") not in _ENTITY_KINDS or not str(e.get("surface") or "").strip():
            continue
        e = dict(e)
        e["surface"] = _clip(str(e["surface"]), 80)
        if e.get("name_en") is not None:
            e["name_en"] = _clip(str(e["name_en"]), 80)
        if e.get("role") not in _ROLES:
            e["role"] = "mentioned"
        ents.append(e)
    d["entities"] = ents[:20]
    d["topics"] = [str(t) for t in (d.get("topics") or [])][:8]
    evs = []
    for ev in d.get("event_candidates") or []:
        if not isinstance(ev, dict):
            continue
        ev = dict(ev)
        if ev.get("kind") not in _EVENT_KINDS:
            ev["kind"] = "other"
        if ev.get("modality") not in _MODALITIES:
            ev["modality"] = "reported"
        ev["subject"] = _clip(str(ev.get("subject") or ""), 120)
        ev["segment_ids"] = [str(x) for x in (ev.get("segment_ids") or [])][:12]
        evs.append(ev)
    d["event_candidates"] = evs[:6]
    return d


class ScreenOutput(BaseModel):
    title_en: str = Field(max_length=300)
    forms: list[Form] = Field(min_length=1, max_length=4)
    source_relationship: Literal["firsthand", "institutional", "original_reporting", "secondary", "syndication",
                                 "commentary", "community", "unknown"] = "unknown"
    section: SectionKey
    topics: list[str] = Field(default_factory=list, max_length=8)
    has_stance: bool | None = None
    relevant: bool = True
    spam: bool = False
    depth: Score = None
    originality: Score = None
    relevance: Score = None
    cross_cultural: Score = None
    evidence: Score = None
    # screen v3 (D-036): fit as the front-page lead for a non-specialist reader; not part of `score`
    lead_appeal: Score = None
    rationale: str = Field(default="", max_length=600)

    _c = field_validator("depth", "originality", "relevance", "cross_cultural", "evidence",
                         "lead_appeal")(_clamp)


class TldrClaim(BaseModel):
    text: str = Field(min_length=1, max_length=400)
    claim_type: Literal["author_claim", "attributed_opinion", "reported_fact", "research_claim", "announcement"]
    speaker: str | None = None
    segment_ids: list[str] = Field(default_factory=list, max_length=12)


class SummaryEntity(BaseModel):
    name_en: str | None = Field(default=None, max_length=80)
    surface: str = Field(min_length=1, max_length=80)
    kind: Literal["person", "organization", "model", "project"]
    role: Literal["author", "subject", "quoted", "mentioned", "interviewer"] = "mentioned"


class EventCandidate(BaseModel):
    kind: Literal["model_release", "funding", "paper", "policy", "interview", "debate", "other"]
    subject: str = Field(max_length=120)
    event_date: str | None = None  # YYYY-MM-DD only if stated
    modality: Literal["reported", "announced", "rumored", "hypothetical"]
    segment_ids: list[str] = Field(default_factory=list, max_length=12)


class StructuredSummary(BaseModel):
    title_en: str = Field(max_length=300)
    input_scope: Literal["full_text", "partial_text", "feed_excerpt", "title_only"]
    tldr: list[TldrClaim] = Field(default_factory=list, max_length=6)
    thesis: str | None = Field(default=None, max_length=400)
    caveats: list[str] = Field(default_factory=list, max_length=2)
    entities: list[SummaryEntity] = Field(default_factory=list, max_length=20)
    topics: list[str] = Field(default_factory=list, max_length=8)
    event_candidates: list[EventCandidate] = Field(default_factory=list, max_length=6)

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data):
        return _repair_summary(data) if isinstance(data, dict) else data


class Finding(BaseModel):
    severity: Literal["critical", "major", "minor", "note"]
    category: str = Field(default="other", max_length=40)
    segment_ids: list[str] = Field(default_factory=list)
    translation_segment_ids: list[str] = Field(default_factory=list)
    explanation: str = Field(max_length=800)
    suggestion: str | None = Field(default=None, max_length=800)


class ReviewOutput(BaseModel):
    result: Literal["passed", "passed_minor", "issues", "failed"]
    covered_segment_ids: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list, max_length=40)


class TranslatedSegment(BaseModel):
    id: str = Field(max_length=40)  # translation segment id, e.g. "t1"
    source_segment_ids: list[str] = Field(min_length=1)
    text: str


class TranslationOutput(BaseModel):
    segments: list[TranslatedSegment]
    warnings: list[str] = Field(default_factory=list, max_length=40)


class AnnotationPick(BaseModel):
    kind: Literal["term", "vocab", "cultural", "person", "organization", "contested"]
    glossary_entry_id: str | None = None
    sense_id: str | None = None
    surface: str = Field(max_length=80)  # Chinese surface (terms) or name as written (people/orgs)
    contextual_note: str | None = Field(default=None, max_length=400)
    uncertain: bool = False


class AnnotateOutput(BaseModel):
    picks: list[AnnotationPick] = Field(default_factory=list, max_length=16)
    learning_term_ids: list[str] = Field(default_factory=list, max_length=40)


class TrendSynthesisOutput(BaseModel):
    title_en: str = Field(max_length=120)
    title_zh: str | None = Field(default=None, max_length=40)
    synthesis: str = Field(max_length=500)
    # D-034 (prompt v2): the model may find no theme connecting the articles; the job then drops that
    # cluster instead of publishing a single release as a "trend". Default True = keep.
    is_trend: bool = True


class TrendTheme(BaseModel):
    """One theme the model found across *different* stories (D-034, trends/themes.py).

    ``article_refs`` are the ``[aN]`` tags of the input lines; unknown tags are dropped in code and a
    theme is kept only when the surviving refs still clear the two floors in ``[trends]``.
    """

    title_en: str = Field(min_length=1, max_length=120)
    title_zh: str | None = Field(default=None, max_length=40)
    # An empty overview is kept (title + articles only), never a validation failure that would cost
    # the whole pass its themes; the prompt asks for 2–3 sentences.
    synthesis: str = Field(default="", max_length=900)
    article_refs: list[str] = Field(default_factory=list, max_length=12)


class TrendThemesOutput(BaseModel):
    """trend_themes (D-034): up to six themes, or ``{"themes": []}`` when nothing converges."""

    themes: list[TrendTheme] = Field(default_factory=list, max_length=6)

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data):
        """Clip near-miss output instead of losing every theme over one long field (see _repair_summary).

        Only formatting is repaired — the number of themes and their refs are the model's answer, and
        code validates the refs against the input list afterwards.
        """
        if not isinstance(data, dict):
            return data
        themes = []
        for theme in (data.get("themes") or [])[:6]:
            if not isinstance(theme, dict) or not str(theme.get("title_en") or "").strip():
                continue
            theme = dict(theme)
            theme["title_en"] = _clip(str(theme["title_en"]).strip(), 120)
            theme["synthesis"] = _clip_sentences(str(theme.get("synthesis") or ""), 900)
            if theme.get("title_zh") is not None:
                theme["title_zh"] = _clip(str(theme["title_zh"]), 40) or None
            theme["article_refs"] = [str(r) for r in (theme.get("article_refs") or [])][:12]
            themes.append(theme)
        return {**data, "themes": themes}


class EntityProfileOutput(BaseModel):
    same_entity: Literal["yes", "no", "unsure"]
    summary_en: str = Field(max_length=480)
    name_en: str | None = Field(default=None, max_length=80)
    # v3 (D-031): would most US readers of tech news already know this name? "household" → no underline.
    familiarity: Literal["household", "niche"] = "niche"
    # v3: which numbered sources (w = the Wikipedia page, r1… = web results) the intro relies on.
    source_ids: list[str] = Field(default_factory=list, max_length=6)
    # v4 (D-034): is this a name a reader benefits from knowing? Default "yes" keeps v1–v3 outputs valid.
    notable: Literal["yes", "no"] = "yes"
    notable_reason: str | None = Field(default=None, max_length=120)


# ─────────────── D-033 stages ───────────────

class TitleWordOut(BaseModel):
    zh: str = Field(min_length=1, max_length=40)
    pinyin: str | None = Field(default=None, max_length=80)
    en: str | None = Field(default=None, max_length=80)


class TitleGlossOutput(BaseModel):
    """title_gloss: the Chinese title as consecutive tokens (joined they must spell the title exactly)."""
    words: list[TitleWordOut] = Field(min_length=1, max_length=60)


class VoiceQuoteOutput(BaseModel):
    """voice_quote: one sentence copied verbatim from the English translation, and the author's role as the
    article itself states it (null when the article does not say)."""
    quote: str = Field(default="", max_length=300)
    author_role: str | None = Field(default=None, max_length=80)


class CharacterWordOut(BaseModel):
    zh: str = Field(min_length=1, max_length=8)
    en: str = Field(min_length=1, max_length=40)


class CharacterOut(BaseModel):
    char: str = Field(min_length=1, max_length=1)
    pinyin: str = Field(min_length=1, max_length=12)
    english: str = Field(min_length=1, max_length=80)
    words: list[CharacterWordOut] = Field(default_factory=list, max_length=3)


class GlossaryCharsOutput(BaseModel):
    """glossary_chars: one item per character of the entry, in order, and a one-sentence note on how they combine."""
    characters: list[CharacterOut] = Field(min_length=1, max_length=8)
    note: str | None = Field(default=None, max_length=240)


class GlossaryCategoryOutput(BaseModel):
    """glossary_category (D-033 one-off): the reader-facing category for one entry."""
    category: Literal["technical", "industry", "policy", "culture"]
