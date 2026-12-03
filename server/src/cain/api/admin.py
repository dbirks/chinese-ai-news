"""Admin HTTP endpoints (docs/ARCHITECTURE.md §8 "Admin", ADM-01..06, AC-24/25/26).

Every route except ``/login`` sits behind :func:`cain.admin.auth.require_admin`: a valid
``cain_admin`` session cookie, and — on unsafe methods — the ``X-CSRF: 1`` header. Business logic
lives entirely in :mod:`cain.admin.service`, which the ops CLI calls too, so behaviour and the
editorial audit trail are identical whether an action arrives over HTTP or the command line.

Errors: service ``AdminError`` maps to its ``status``; FastAPI validation is handled app-wide. The
shared router is attached by :func:`cain.api.app.create_app` when this module is importable.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from cain.admin import auth, service
from cain.admin.service import AdminError

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ─────────────── request bodies ───────────────

class LoginBody(BaseModel):
    token: str = ""


class ReasonBody(BaseModel):
    reason: str = Field(min_length=1)


class SourceCreate(BaseModel):
    reason: str = Field(min_length=1)
    id: str
    name: str
    homepage: str
    adapter: str
    adapter_config: dict[str, Any] = Field(default_factory=dict)
    name_zh: str | None = None
    source_type: str = "other"
    languages: list[str] | None = None
    topics: list[str] | None = None
    region: str | None = None
    section_hint: str | None = None
    rights_mode: str = "link_only"  # D-038: a new source publishes nothing until its terms are checked
    rights_basis: str = "unknown"
    enabled: bool = False
    poll_interval_s: int | None = None
    priority: int | None = None
    max_excerpt_chars: int | None = None
    allow_model_processing: bool | None = None
    attribution: str | None = None


class SourcePatch(BaseModel):
    reason: str = Field(min_length=1)
    name: str | None = None
    name_zh: str | None = None
    homepage: str | None = None
    adapter: str | None = None
    adapter_config: dict[str, Any] | None = None
    source_type: str | None = None
    languages: list[str] | None = None
    topics: list[str] | None = None
    region: str | None = None
    section_hint: str | None = None
    rights_mode: str | None = None
    rights_basis: str | None = None
    enabled: bool | None = None
    poll_interval_s: int | None = None
    priority: int | None = None
    max_excerpt_chars: int | None = None
    allow_model_processing: bool | None = None
    attribution: str | None = None

    def changes(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "reason" and v is not None}


class EnableBody(BaseModel):
    reason: str = Field(min_length=1)


class SubmitUrlBody(BaseModel):
    url: str
    source_id: str | None = None
    reason: str = Field(min_length=1)


class ApproveBody(BaseModel):
    target_type: str
    target_id: str
    reason: str = Field(min_length=1)


class HoldBody(BaseModel):
    reason: str = Field(min_length=1)
    target_type: str | None = None
    target_id: str | None = None


class ReprocessBody(BaseModel):
    stage: str
    reason: str = Field(min_length=1)


class RollbackBody(BaseModel):
    snapshot_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class EntityCreate(BaseModel):
    reason: str = Field(min_length=1)
    kind: str
    name_zh: str | None = None
    name_en: str | None = None
    aliases: list[str] | None = None
    disambiguation: str | None = None
    # The profile shape (dated, sourced roles) is validated by cain.admin.entities, which the
    # CLI drives with the same rules — one validator, two entry points.
    profile: dict[str, Any] | None = None
    status: str | None = None
    id: str | None = None

    def data(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "reason" and v is not None}


class EntityPatch(BaseModel):
    reason: str = Field(min_length=1)
    kind: str | None = None
    name_zh: str | None = None
    name_en: str | None = None
    aliases: list[str] | None = None
    disambiguation: str | None = None
    profile: dict[str, Any] | None = None
    status: str | None = None

    def data(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "reason" and v is not None}


class ApproveEntityBody(BaseModel):
    reason: str = Field(min_length=1)


class PinBody(BaseModel):
    reason: str = Field(min_length=1)
    until: str | None = None


class SuppressBody(BaseModel):
    reason: str = Field(min_length=1)
    suppressed: bool = True


class ReclassifyBody(BaseModel):
    reason: str = Field(min_length=1)
    section: str | None = None
    forms: list[str] | None = None


class SegmentFix(BaseModel):
    id: str
    text: str


class CorrectBody(BaseModel):
    reason: str = Field(min_length=1)
    segments: list[SegmentFix] = Field(min_length=1)


class RightsBody(BaseModel):
    reason: str = Field(min_length=1)
    rights_mode: str
    rights_basis: str = "unknown"


class MergeBody(BaseModel):
    reason: str = Field(min_length=1)
    into: str


class SplitBody(BaseModel):
    reason: str = Field(min_length=1)
    article_ids: list[str] = Field(min_length=1)


class MarkBody(BaseModel):
    reason: str = Field(min_length=1)
    confirmation: str


class PinClusterBody(BaseModel):
    reason: str = Field(min_length=1)
    pinned: bool = True


class Sense(BaseModel):
    english: str
    note: str | None = None
    example_zh: str | None = None
    example_en: str | None = None
    example_kind: str | None = None
    example_source_url: str | None = None


class GlossaryCreate(BaseModel):
    reason: str = Field(min_length=1)
    simplified: str
    pinyin: str
    traditional: str | None = None
    category: str = "vocab"
    status: str = "approved"
    senses: list[Sense] | None = None


class GlossaryPatch(BaseModel):
    reason: str = Field(min_length=1)
    simplified: str | None = None
    pinyin: str | None = None
    traditional: str | None = None
    category: str | None = None
    status: str | None = None
    senses: list[Sense] | None = None


class RetireBody(BaseModel):
    reason: str = Field(min_length=1)
    redirect_to: str | None = None


class FeatureBody(BaseModel):
    reason: str = Field(min_length=1)
    day: str
    entry_id: str


class ResolveBody(BaseModel):
    status: str
    resolution: str = Field(min_length=1)
    public_note: str | None = None


class JobReasonBody(BaseModel):
    reason: str = Field(min_length=1)


# ─────────────── helpers ───────────────

def _err(exc: AdminError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": _code_for(exc.status),
                                                          "message": exc.message})


def _code_for(status: int) -> str:
    return {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
            409: "conflict", 422: "validation_error"}.get(status, "error")


def _parse_until(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "validation_error",
                                                     "message": "until must be an ISO-8601 datetime"}) from exc
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


Actor = Depends(auth.require_admin)


# ─────────────── auth ───────────────

@router.post("/login")
def login(body: LoginBody, request: Request, response: Response) -> dict[str, Any]:
    """Exchange the bootstrap admin token for a session cookie (ADM-01)."""
    raw, expires = auth.login(request, body.token)
    response.set_cookie(
        key=auth.COOKIE_NAME, value=raw, httponly=True, secure=auth.cookie_secure(request),
        samesite="strict", path="/api/admin", max_age=int(auth.SESSION_TTL.total_seconds()),
        expires=int(expires.timestamp()),
    )
    return {"ok": True, "actor": "admin", "expires_at": expires.astimezone(UTC).isoformat()}


@router.post("/logout")
def logout(request: Request, response: Response, _: str = Actor) -> dict[str, Any]:
    token = request.cookies.get(auth.COOKIE_NAME)
    revoked = auth.revoke_session(token) if token else False
    response.delete_cookie(auth.COOKIE_NAME, path="/api/admin")
    return {"ok": True, "revoked": revoked}


# ─────────────── overview ───────────────

@router.get("/overview")
def overview(_: str = Actor) -> dict[str, Any]:
    return service.overview()


# ─────────────── sources ───────────────

@router.get("/sources")
def list_sources(_: str = Actor) -> dict[str, Any]:
    return service.list_sources()


@router.post("/sources")
def create_source(body: SourceCreate, actor: str = Actor) -> dict[str, Any]:
    data = body.model_dump()
    reason = data.pop("reason")
    try:
        return service.create_source({k: v for k, v in data.items() if v is not None},
                                      actor=actor, reason=reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.patch("/sources/{source_id}")
def update_source(source_id: str, body: SourcePatch, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.update_source(source_id, body.changes(), actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/sources/{source_id}/enable")
def enable_source(source_id: str, body: EnableBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.enable_source(source_id, actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/sources/{source_id}/disable")
def disable_source(source_id: str, body: EnableBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.disable_source(source_id, actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/sources/{source_id}/poll")
def poll_source(source_id: str, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.poll_source_now(source_id, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/sources/{source_id}/rights")
def source_rights(source_id: str, body: RightsBody, actor: str = Actor) -> dict[str, Any]:
    """Raise or lower a source's rights ceiling (RIGHTS-03/04, AC-21)."""
    try:
        return service.right(source_id=source_id, rights_mode=body.rights_mode,
                             rights_basis=body.rights_basis, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/submit-url")
def submit_url(body: SubmitUrlBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.submit_url(body.url, source_id=body.source_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


# ─────────────── articles ───────────────

@router.get("/articles")
def list_articles(status: str | None = None, source: str | None = None,
                  cursor: str | None = None, limit: int = Query(default=25, ge=1, le=100),
                  _: str = Actor) -> dict[str, Any]:
    try:
        return service.list_articles(status=status, source=source, cursor=cursor, limit=limit)
    except AdminError as exc:
        raise _err(exc) from exc


@router.get("/articles/{article_id}")
def article_detail(article_id: str, _: str = Actor) -> dict[str, Any]:
    try:
        return service.get_article_detail(article_id)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/approve")
def approve(article_id: str, body: ApproveBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.approve_review(article_id, target_type=body.target_type,
                                      target_id=body.target_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/hold")
def hold(article_id: str, body: HoldBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.hold_review(article_id, target_type=body.target_type,
                                   target_id=body.target_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/reject")
def reject(article_id: str, body: HoldBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.reject_review(article_id, target_type=body.target_type,
                                     target_id=body.target_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/reprocess")
def reprocess(article_id: str, body: ReprocessBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.reprocess_article(article_id, stage=body.stage, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/withdraw")
def withdraw(article_id: str, body: ReasonBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.withdraw_article(article_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/pin")
def pin(article_id: str, body: PinBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.pin_article(article_id, until=_parse_until(body.until),
                                    reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/suppress")
def suppress(article_id: str, body: SuppressBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.suppress_article(article_id, suppressed=body.suppressed,
                                        reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/reclassify")
def reclassify(article_id: str, body: ReclassifyBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.reclassify_article(article_id, section=body.section, forms=body.forms,
                                          reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/articles/{article_id}/rollback")
def rollback_article(article_id: str, body: RollbackBody, actor: str = Actor) -> dict[str, Any]:
    """PROV-04: point the article back at an earlier version that is *still* eligible."""
    from cain.admin import rollback

    try:
        return rollback.rollback(article_id, body.snapshot_id, actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


# ─────────────── annotations (ANN-07) ───────────────

@router.get("/articles/{article_id}/annotations")
def article_annotations(article_id: str, _: str = Actor) -> dict[str, Any]:
    """The article's annotation occurrences, valid or suppressed (the ANN-07 review surface)."""
    try:
        return service.list_article_annotations(article_id)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/annotations/{annotation_id}/suppress")
def suppress_annotation(annotation_id: str, body: ReasonBody, actor: str = Actor) -> dict[str, Any]:
    """ANN-07: mark one questionable annotation invalid and republish the article without it."""
    try:
        return service.suppress_annotation(annotation_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


# ─────────────── entities (ENT-01, ADM-05) ───────────────

@router.get("/entities")
def list_entities(q: str | None = None, kind: str | None = None, status: str | None = None,
                  limit: int = Query(default=25, ge=1, le=100), _: str = Actor) -> dict[str, Any]:
    from cain.admin import entities

    return entities.list_entities(q=q, kind=kind, status=status, limit=limit)


@router.post("/entities")
def create_entity(body: EntityCreate, actor: str = Actor) -> dict[str, Any]:
    """Insert an unreviewed profile; approval is a separate, evidence-checked action (ENT-01)."""
    from cain.admin import entities

    try:
        return entities.create(body.data(), actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.patch("/entities/{entity_id}")
def update_entity(entity_id: str, body: EntityPatch, actor: str = Actor) -> dict[str, Any]:
    from cain.admin import entities

    try:
        return entities.update(entity_id, body.data(), actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/entities/{entity_id}/approve")
def approve_entity(entity_id: str, body: ApproveEntityBody, actor: str = Actor) -> dict[str, Any]:
    from cain.admin import entities

    try:
        return entities.approve(entity_id, actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/entities/{entity_id}/retire")
def retire_entity(entity_id: str, body: ApproveEntityBody, actor: str = Actor) -> dict[str, Any]:
    from cain.admin import entities

    try:
        return entities.retire(entity_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


# ─────────────── retention (RIGHTS-04) ───────────────

@router.post("/retention/prune")
def retention_prune(_: str = Actor) -> dict[str, Any]:
    """Apply the retention windows now instead of waiting for tonight's sweep (admin only: this
    deletes stored text). The windows live in ``[retention]``; see ``cain retention prune``."""
    from cain.admin import retention

    return retention.prune()


# ─────────────── translation correction (AC-25) ───────────────

@router.post("/translations/{translation_id}/correct")
def correct_translation(translation_id: str, body: CorrectBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.correct_translation(translation_id,
                                           segments=[s.model_dump() for s in body.segments],
                                           reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


# ─────────────── trends ───────────────

@router.post("/trends/clusters/{cluster_id}/merge")
def merge_cluster(cluster_id: str, body: MergeBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.merge_cluster(cluster_id, into=body.into, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/trends/clusters/{cluster_id}/split")
def split_cluster(cluster_id: str, body: SplitBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.split_cluster(cluster_id, article_ids=body.article_ids,
                                     reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/trends/clusters/{cluster_id}/mark")
def mark_cluster(cluster_id: str, body: MarkBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.mark_cluster(cluster_id, confirmation=body.confirmation,
                                    reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/trends/clusters/{cluster_id}/pin")
def pin_cluster(cluster_id: str, body: PinClusterBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.pin_cluster(cluster_id, pinned=body.pinned, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/trends/recompute")
def recompute_trends(_: str = Actor) -> dict[str, Any]:
    return service.recompute_trends()


# ─────────────── glossary ───────────────

@router.post("/glossary")
def glossary_create(body: GlossaryCreate, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.update_glossary(
            entry_id=None, simplified=body.simplified, pinyin=body.pinyin,
            senses=[s.model_dump() for s in body.senses] if body.senses is not None else None,
            category=body.category, traditional=body.traditional, status=body.status,
            actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.patch("/glossary/{entry_id}")
def glossary_patch(entry_id: str, body: GlossaryPatch, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.update_glossary(
            entry_id=entry_id, simplified=body.simplified, pinyin=body.pinyin,
            senses=[s.model_dump() for s in body.senses] if body.senses is not None else None,
            category=body.category, traditional=body.traditional, status=body.status,
            actor=actor, reason=body.reason)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/glossary/{entry_id}/retire")
def glossary_retire(entry_id: str, body: RetireBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.retire_glossary(entry_id, redirect_to=body.redirect_to,
                                       reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/featured-word")
def featured_word(body: FeatureBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.feature_word(body.day, body.entry_id, reason=body.reason, actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


# ─────────────── corrections ───────────────

@router.get("/corrections")
def list_corrections(status: str | None = None, cursor: str | None = None,
                     limit: int = Query(default=25, ge=1, le=100),
                     _: str = Actor) -> dict[str, Any]:
    try:
        return service.list_corrections(status=status, cursor=cursor, limit=limit)
    except AdminError as exc:
        raise _err(exc) from exc


@router.post("/corrections/{correction_id}/resolve")
def resolve_correction(correction_id: str, body: ResolveBody, actor: str = Actor) -> dict[str, Any]:
    try:
        return service.update_correction(correction_id, status=body.status,
                                         resolution=body.resolution, public_note=body.public_note,
                                         actor=actor)
    except AdminError as exc:
        raise _err(exc) from exc


# ─────────────── jobs & budget ───────────────

@router.get("/jobs")
def jobs(state: str | None = None, kind: str | None = None,
         limit: int = Query(default=50, ge=1, le=200), _: str = Actor) -> dict[str, Any]:
    return service.jobs_overview(state=state, kind=kind, limit=limit)


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: int, body: JobReasonBody, actor: str = Actor) -> dict[str, Any]:
    return service.retry_job(job_id, reason=body.reason, actor=actor)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: int, body: JobReasonBody, actor: str = Actor) -> dict[str, Any]:
    return service.cancel_job(job_id, reason=body.reason, actor=actor)


@router.get("/budget")
def budget(days: int = Query(default=14, ge=1, le=90), _: str = Actor) -> dict[str, Any]:
    return service.budget_usage(days=days)

