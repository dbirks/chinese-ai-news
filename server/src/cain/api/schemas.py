"""Pydantic v2 response models mirroring docs/ARCHITECTURE.md §8 exactly.

Every model uses ``extra="ignore"``: public_doc is an allowlisted projection (API-01) and any
unexpected key stored in a snapshot document is DROPPED here, never echoed to clients.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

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
    dither_seed: int = 0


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


class ArticleView(StoryCard):
    model_config = _ALLOW

    tldr: Tldr | None = None
    reading: Reading
    annotations: list[Annotation] = Field(default_factory=list)
    entities: list[EntityCard] = Field(default_factory=list)
    provenance: Provenance
    corrections: list[CorrectionPublic] = Field(default_factory=list)
    related: list[StoryCard] = Field(default_factory=list)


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


class PersonResponse(EntityCard):
    model_config = _ALLOW

    articles: list[StoryCard] = Field(default_factory=list)


class SearchHit(StoryCard):
    model_config = _ALLOW

    snippet: str = ""


class SearchResponse(BaseModel):
    model_config = _ALLOW

    items: list[SearchHit] = Field(default_factory=list)
    next_cursor: str | None = None
    glossary: list[GlossaryEntry] = Field(default_factory=list)


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_type: str = Field(pattern="^(article|term|trend|source)$")
    target_id: str = Field(min_length=1)
    target_version: str | None = None
    segment_id: str | None = None
    category: str = Field(
        pattern="^(mistranslation|wrong_name|missing_context|misleading_summary|"
        "wrong_trend|rights_concern|source_unavailable|other)$"
    )
    message: str = Field(min_length=5, max_length=2000)
    contact: str | None = None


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
    queue: dict[str, Any] = Field(default_factory=dict)
