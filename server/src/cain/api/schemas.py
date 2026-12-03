"""Pydantic v2 response models mirroring docs/ARCHITECTURE.md §8 exactly.

Every model uses ``extra="ignore"``: public_doc is an allowlisted projection (API-01) and any
unexpected key stored in a snapshot document is DROPPED here, never echoed to clients.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ALLOW = ConfigDict(extra="ignore")


class SourceRef(BaseModel):
    model_config = _ALLOW

    id: str
    name: str
    name_zh: str | None = None
    source_type: str = ""
    homepage: str = ""


class StoryCard(BaseModel):
    model_config = _ALLOW

    id: str
    title_en: str
    title_zh: str | None = None
    source: SourceRef
    author: str | None = None
    forms: list[str] = Field(default_factory=list)
    section: str | None = None
    topics: list[str] = Field(default_factory=list)
    published_at: str | None = None
    discovered_at: str
    is_archival: bool = False
    teaser: list[str] = Field(default_factory=list)
    mode: str = "link_only"
    original_url: str = ""
    why_selected: str | None = None
    score: float | None = None
    # D-036 front-page lead inputs: screen v3's fit for a non-specialist reader, and the source length
    lead_appeal: float | None = None
    body_chars: int | None = None
    dither_seed: int = 0
    # D-033 Voices cards: one sentence copied verbatim from the English translation (validated as a substring),
    # and the author's role as the article states it. Both null until the voice_quote stage has run.
    pull_quote: str | None = None
    author_role: str | None = None


class TrendArticle(BaseModel):
    model_config = _ALLOW

    id: str
    title_en: str
    source: str
    published_at: str | None = None


class TrendItem(BaseModel):
    model_config = _ALLOW

    id: str
    cluster_id: str | None = None  # stable event cluster id (editor merge/split targets)
    rank: int
    kind: str
    label: str
    confirmation: str
    title_en: str
    title_zh: str | None = None
    synthesis: str | None = None
    independent_sources: int
    total_mentions: int
    first_seen_at: str | None = None
    last_seen_at: str | None = None
    articles: list[TrendArticle] = Field(default_factory=list)


class TrendBlock(BaseModel):
    model_config = _ALLOW

    calculated_at: str | None = None
    window_hours: int = 72
    stale: bool = False
    status: str = "never"  # ok|empty|stale|never
    items: list[TrendItem] = Field(default_factory=list)


class Sense(BaseModel):
    model_config = _ALLOW

    id: str
    english: str
    note: str | None = None
    example_zh: str | None = None
    example_en: str | None = None
    example_kind: str | None = None


class GlossaryEntry(BaseModel):
    model_config = _ALLOW

    id: str
    simplified: str
    traditional: str | None = None
    pinyin: str
    category: str
    senses: list[Sense] = Field(default_factory=list)
    status: str = "approved"
    redirect_to: str | None = None
    # D-033: how many current published articles annotate this entry (computed at request time on the glossary
    # list and entry endpoints; null where it was not computed, e.g. inside an article's annotations).
    seen_in: int | None = None


class CharacterWord(BaseModel):
    model_config = _ALLOW

    zh: str
    en: str


class GlossaryCharacter(BaseModel):
    model_config = _ALLOW

    char: str
    pinyin: str
    english: str
    words: list[CharacterWord] = Field(default_factory=list)


class GlossaryCharacters(BaseModel):
    """D-033: character-by-character breakdown of a multi-character entry, model-written and cached."""
    model_config = _ALLOW

    characters: list[GlossaryCharacter] = Field(default_factory=list)
    note: str | None = None
    made_by: str = ""


class GlossaryDetail(GlossaryEntry):
    model_config = _ALLOW

    related_articles: list[StoryCard] = Field(default_factory=list)
    related_terms: list[GlossaryEntry] = Field(default_factory=list)
    characters: GlossaryCharacters | None = None


class FeedCounts(BaseModel):
    """D-033 Latest sidebar: published stories in the last 7 days, in total and per section / form."""
    model_config = _ALLOW

    week_total: int = 0
    by_section: dict[str, int] = Field(default_factory=dict)
    by_form: dict[str, int] = Field(default_factory=dict)


class FeaturedArticle(BaseModel):
    model_config = _ALLOW

    id: str
    title_en: str


class FeaturedWord(BaseModel):
    model_config = _ALLOW

    day: str
    entry: GlossaryEntry
    article: FeaturedArticle | None = None
    reason: str


class PipelineInfo(BaseModel):
    model_config = _ALLOW

    last_poll_at: str | None = None
    stale: bool = False


class SectionBlock(BaseModel):
    model_config = _ALLOW

    key: str
    name: str
    items: list[StoryCard] = Field(default_factory=list)


class HomeResponse(BaseModel):
    model_config = _ALLOW

    generated_at: str
    top_pick: StoryCard | None = None
    trending: TrendBlock
    sections: list[SectionBlock] = Field(default_factory=list)
    featured_word: FeaturedWord | None = None
    pipeline: PipelineInfo = Field(default_factory=PipelineInfo)


class Page[T](BaseModel):
    model_config = _ALLOW

    items: list[T] = Field(default_factory=list)
    next_cursor: str | None = None


class EntityRole(BaseModel):
    model_config = _ALLOW

    role: str
    org: str | None = None
    as_of: str | None = None
    source_url: str | None = None


class EntitySource(BaseModel):
    title: str
    url: str


class EntityBackground(BaseModel):
    text_en: str
    source_title: str
    source_url: str
    source_lang: str
    summarized_by: str
    sources: list[EntitySource] = []


class EntityCard(BaseModel):
    model_config = _ALLOW

    id: str | None = None
    kind: str
    name_en: str | None = None
    name_zh: str | None = None
    # D-034: tone-marked pinyin of name_zh (people: surname first), shown under the Chinese name.
    name_pinyin: str | None = None
    context_note: str | None = None
    roles: list[EntityRole] = Field(default_factory=list)
    status: str = "unreviewed"
    background: EntityBackground | None = None


class Annotation(BaseModel):
    model_config = _ALLOW

    id: str
    sense_id: str | None = None
    segment_id: str
    layer: str  # en|zh|summary
    start: int
    end: int
    surface: str
    kind: str
    learning_only: bool = False
    uncertain: bool = False
    note: str | None = None
    glossary: GlossaryEntry | None = None
    entity: EntityCard | None = None


class RunInfo(BaseModel):
    model_config = _ALLOW

    stage: str
    provider: str
    requested_model: str
    resolved_model: str | None = None
    started_at: str
    completed_at: str | None = None
    prompt_id: str | None = None


class ReviewInfo(BaseModel):
    model_config = _ALLOW

    result: str
    reviewer_kind: str  # model|human
    reviewer: str
    independent: bool
    scope: str
    completed_at: str
    minor_findings: int = 0


class TldrClaim(BaseModel):
    model_config = _ALLOW

    text: str
    claim_type: str
    speaker: str | None = None
    segment_ids: list[str] = Field(default_factory=list)


class Tldr(BaseModel):
    model_config = _ALLOW

    input_scope: str
    claims: list[TldrClaim] = Field(default_factory=list)
    thesis: str | None = None
    caveats: list[str] = Field(default_factory=list)


class ReadingSegment(BaseModel):
    model_config = _ALLOW

    id: str
    kind: str
    zh: str | None = None
    en: str | None = None


class Reading(BaseModel):
    model_config = _ALLOW

    mode: str
    reason: str
    segments: list[ReadingSegment] = Field(default_factory=list)


class ProvenanceRun(BaseModel):
    model_config = _ALLOW

    version: int
    run: RunInfo
    review: ReviewInfo | None = None


class ProvenanceTranslation(BaseModel):
    model_config = _ALLOW

    version: int
    source_revision: int
    scope: str
    run: RunInfo
    review: ReviewInfo | None = None
    status: str


class Provenance(BaseModel):
    model_config = _ALLOW

    summary: ProvenanceRun | None = None
    translation: ProvenanceTranslation | None = None
    source_published_at: str | None = None
    discovered_at: str
    last_updated_at: str


class CorrectionPublic(BaseModel):
    model_config = _ALLOW

    public_note: str
    at: str


class TitleWord(BaseModel):
    model_config = _ALLOW

    zh: str
    pinyin: str | None = None  # null for tokens that are not Chinese words (Latin names, punctuation)
    en: str | None = None


class TitleGloss(BaseModel):
    """D-033: the Chinese title split into words with pinyin and a short gloss (one model call, provenance)."""
    model_config = _ALLOW

    words: list[TitleWord] = Field(default_factory=list)
    made_by: str = ""


class ArticleView(StoryCard):
    model_config = _ALLOW

    tldr: Tldr | None = None
    reading: Reading
    annotations: list[Annotation] = Field(default_factory=list)
    entities: list[EntityCard] = Field(default_factory=list)
    provenance: Provenance
    corrections: list[CorrectionPublic] = Field(default_factory=list)
    related: list[StoryCard] = Field(default_factory=list)
    title_gloss: TitleGloss | None = None
    # D-033: the article's author, with the D-031 web-sourced intro when one passed the context check.
    author_profile: EntityCard | None = None


class SourceInfo(SourceRef):
    model_config = _ALLOW

    topics: list[str] = Field(default_factory=list)
    rights_mode: str = "link_only"
    region: str | None = None
    affiliation: str | None = None
    last_success_at: str | None = None
    status: str = "active"  # active|paused|error


class SourcesResponse(BaseModel):
    model_config = _ALLOW

    sources: list[SourceInfo] = Field(default_factory=list)
    methodology_md: str = ""


class PersonPhoto(BaseModel):
    """D-033: a Wikimedia Commons photo with a reusable licence, served from our own /api (never hotlinked)."""
    model_config = _ALLOW

    url: str              # /api/people/{id}/photo
    license: str
    credit: str
    file_page_url: str


class PersonResponse(EntityCard):
    model_config = _ALLOW

    articles: list[StoryCard] = Field(default_factory=list)
    photo: PersonPhoto | None = None


class PersonHit(BaseModel):
    model_config = _ALLOW

    id: str
    name_en: str | None = None
    name_zh: str | None = None
    role: str | None = None   # "Founder & CEO, Example Lab" from the newest role, else the context note


class SearchHit(StoryCard):
    model_config = _ALLOW

    snippet: str = ""


class SearchResponse(BaseModel):
    model_config = _ALLOW

    items: list[SearchHit] = Field(default_factory=list)
    next_cursor: str | None = None
    glossary: list[GlossaryEntry] = Field(default_factory=list)
    # D-033: the glossary entry the query names exactly (hanzi, toneless pinyin, or one English sense), if any;
    # it is not repeated in ``glossary``. ``people`` are entities (approved, or auto with an intro) by name.
    exact: GlossaryEntry | None = None
    people: list[PersonHit] = Field(default_factory=list)
    story_count: int = 0      # total story hits (first page shows up to limit)


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_type: str = Field(pattern="^(article|term|trend|source)$")
    target_id: str = Field(min_length=1, max_length=120)
    target_version: str | None = Field(default=None, max_length=120)
    segment_id: str | None = Field(default=None, max_length=120)
    category: str = Field(
        pattern="^(mistranslation|wrong_name|missing_context|misleading_summary|"
        "wrong_trend|rights_concern|source_unavailable|other)$"
    )
    message: str = Field(min_length=5, max_length=2000)
    # contact / version / segment are attacker-controlled free text inserted straight into the
    # corrections table and later shown to the editor: bound every field so one 202 cannot store a
    # multi-hundred-kilobyte row (a storage/admin-UI-fill DoS).
    contact: str | None = Field(default=None, max_length=320)

    @field_validator("target_id", "target_version", "segment_id", "message", "contact")
    @classmethod
    def _reject_nul(cls, v: str | None) -> str | None:
        # Postgres text cannot hold a NUL byte; a crafted body would otherwise reach the INSERT and
        # raise an unhandled DataError (500). Reject it as a clean 422 instead.
        if isinstance(v, str) and "\x00" in v:
            raise ValueError("field contains a disallowed character")
        return v


class CorrectionReceipt(BaseModel):
    model_config = _ALLOW

    id: str
    status: str


class Health(BaseModel):
    model_config = _ALLOW

    ok: bool
    db: bool
    last_poll_at: str | None = None
    last_trend_at: str | None = None
    last_published_at: str | None = None
    # True when nothing has been published for [schedule] stall_alert_hours while work waits in the queue.
    publishing_stalled: bool = False
    # True when the oldest queued enrichment job is older than [schedule] backlog_alert_hours (owner 2026-12-01).
    backlogged: bool = False
    backlog_jobs: int = 0
    queue: dict[str, Any] = Field(default_factory=dict)


