"""Pydantic output schemas for every model stage (validated before persistence — SEC-01, API-02).

These are part of the shared contract (docs/ARCHITECTURE.md §5). Prompts live in cain/prompts/<stage>.vN.md.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Score = float | None
SectionKey = Literal["models_research", "voices", "open_source", "industry_society"]
Form = Literal["news", "research", "tutorial", "engineering_blog", "opinion", "interview", "announcement",
               "community", "release", "roundup", "other"]


def _clamp(v: float | None) -> float | None:
    if v is None:
        return None
    return max(0.0, min(1.0, float(v)))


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
    rationale: str = Field(default="", max_length=600)

    _c = field_validator("depth", "originality", "relevance", "cross_cultural", "evidence")(_clamp)


class TldrClaim(BaseModel):
    text: str = Field(min_length=1, max_length=400)
    claim_type: Literal["author_claim", "attributed_opinion", "reported_fact", "research_claim", "announcement"]
    speaker: str | None = None
    segment_ids: list[str] = Field(default_factory=list, max_length=12)


class SummaryEntity(BaseModel):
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
    caveats: list[str] = Field(default_factory=list, max_length=6)
    entities: list[SummaryEntity] = Field(default_factory=list, max_length=20)
    topics: list[str] = Field(default_factory=list, max_length=8)
    event_candidates: list[EventCandidate] = Field(default_factory=list, max_length=6)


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
