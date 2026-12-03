"""Admin HTTP endpoints (docs/ARCHITECTURE.md §8 "Admin", ADM-01..06, AC-24/25/26).

Every route except ``/login`` sits behind :func:`cain.admin.auth.require_admin`: a valid
``cain_admin`` session cookie, and — on unsafe methods — the ``X-CSRF: 1`` header. Business logic
lives entirely in :mod:`cain.admin.service`, which the ops CLI calls too, so behaviour and the
editorial audit trail are identical whether an action arrives over HTTP or the command line.

Errors: service ``AdminError`` maps to its ``status``; FastAPI validation is handled app-wide. The
shared router is attached by :func:`cain.api.app.create_app` when this module is importable.

Hardening (security review 2026-12-03): every body field carries an explicit length/count ceiling,
list query filters are length-bounded, job ids must be positive, and logout replays the cookie
attributes so the session really dies. Destructive routes without an editorial reason (retention
prune, trend recompute, logout) log the acting admin.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, Field, field_validator

from cain import log
from cain.admin import auth, service
from cain.admin.service import AdminError

router = APIRouter(prefix="/api/admin", tags=["admin"])
logger = log.get("api.admin")

# Input ceilings (SEC, 2026-12-03). Every admin write is audited and stored as text, so an unbounded
# string/array is a storage + memory DoS on an unauthenticated-reachable (token-gated) endpoint.
# The limits are far above anything the admin UI or CLI produces.
_REASON = Field(min_length=1, max_length=4000)
_TEXT_R = Field(min_length=1, max_length=2000)
_TEXT_O = Field(default=None, max_length=2000)
_NAME_R = Field(min_length=1, max_length=200)
_NAME_O = Field(default=None, max_length=200)
_URL_R = Field(min_length=1, max_length=2048)
_URL_O = Field(default=None, max_length=2048)
_ID_R = Field(min_length=1, max_length=64)
_ID_O = Field(default=None, max_length=64)
_TAG_ITEM = Annotated[str, Field(max_length=32)]
_ALIAS_ITEM = Annotated[str, Field(max_length=200)]
_FORM_ITEM = Annotated[str, Field(max_length=40)]
_ID_ITEM = Annotated[str, Field(max_length=64)]
_TAGS_O = Field(default=None, max_length=40)
_TOKEN_MAX = 4096
_CONFIG_MAX_BYTES = 16_384


def _json_within_limit(value: Any, limit: int = _CONFIG_MAX_BYTES) -> Any:
    """Cap the serialized size of a free-form JSON blob before it reaches a jsonb column."""
    if value is not None and len(json.dumps(value, ensure_ascii=False, default=str)) > limit:
        raise ValueError(f"value exceeds the {limit} byte limit")
    return value


# ─────────────── request bodies ───────────────

class LoginBody(BaseModel):
    token: str = Field(default="", max_length=_TOKEN_MAX)


class ReasonBody(BaseModel):
    reason: str = _REASON


class SourceCreate(BaseModel):
    reason: str = _REASON
    id: str = Field(min_length=1, max_length=64)
    name: str = _NAME_R
    homepage: str = _URL_R
    adapter: str = Field(min_length=1, max_length=20)
    adapter_config: dict[str, Any] = Field(default_factory=dict)
    name_zh: str | None = _NAME_O
    source_type: str = Field(default="other", max_length=40)
    languages: list[_TAG_ITEM] | None = _TAGS_O
    topics: list[_TAG_ITEM] | None = _TAGS_O
    region: str | None = Field(default=None, max_length=60)
    section_hint: str | None = Field(default=None, max_length=40)
    rights_mode: str = "link_only"  # D-038: a new source publishes nothing until its terms are checked
    rights_basis: str = Field(default="unknown", max_length=200)
    enabled: bool = False
    poll_interval_s: int | None = Field(default=None, ge=1, le=604_800)
    priority: int | None = Field(default=None, ge=0, le=1000)
    max_excerpt_chars: int | None = Field(default=None, ge=0, le=100_000)
    allow_model_processing: bool | None = None
    attribution: str | None = _TEXT_O

    @field_validator("adapter_config")
    @classmethod
    def _config_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _json_within_limit(value)


class SourcePatch(BaseModel):
    reason: str = _REASON
    name: str | None = _NAME_O
    name_zh: str | None = _NAME_O
    homepage: str | None = _URL_O
    adapter: str | None = Field(default=None, max_length=20)
    adapter_config: dict[str, Any] | None = None
    source_type: str | None = Field(default=None, max_length=40)
    languages: list[_TAG_ITEM] | None = _TAGS_O
    topics: list[_TAG_ITEM] | None = _TAGS_O
    region: str | None = Field(default=None, max_length=60)
    section_hint: str | None = Field(default=None, max_length=40)
    rights_mode: str | None = Field(default=None, max_length=20)
    rights_basis: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None
    poll_interval_s: int | None = Field(default=None, ge=1, le=604_800)
    priority: int | None = Field(default=None, ge=0, le=1000)
    max_excerpt_chars: int | None = Field(default=None, ge=0, le=100_000)
    allow_model_processing: bool | None = None
    attribution: str | None = _TEXT_O

    @field_validator("adapter_config")
    @classmethod
    def _config_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _json_within_limit(value)

    def changes(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "reason" and v is not None}


class EnableBody(BaseModel):
    reason: str = _REASON


class SubmitUrlBody(BaseModel):
    url: str = _URL_R
    source_id: str | None = _ID_O
    reason: str = _REASON


class ApproveBody(BaseModel):
    target_type: str = Field(min_length=1, max_length=40)
    target_id: str = _ID_R
    reason: str = _REASON


class HoldBody(BaseModel):
    reason: str = _REASON
    target_type: str | None = Field(default=None, max_length=40)
    target_id: str | None = _ID_O


class ReprocessBody(BaseModel):
    stage: str = Field(min_length=1, max_length=40)
    reason: str = _REASON


class RollbackBody(BaseModel):
    snapshot_id: str = Field(min_length=1, max_length=64)
    reason: str = _REASON


class EntityCreate(BaseModel):
    reason: str = _REASON
    kind: str = Field(min_length=1, max_length=40)
    name_zh: str | None = _NAME_O
    name_en: str | None = _NAME_O
    aliases: list[_ALIAS_ITEM] | None = _TAGS_O
    disambiguation: str | None = _TEXT_O
    # The profile shape (dated, sourced roles) is validated by cain.admin.entities, which the
    # CLI drives with the same rules — one validator, two entry points.
    profile: dict[str, Any] | None = None
    status: str | None = Field(default=None, max_length=40)
    id: str | None = _ID_O

    @field_validator("profile")
    @classmethod
    def _profile_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _json_within_limit(value)

    def data(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "reason" and v is not None}


class EntityPatch(BaseModel):
    reason: str = _REASON
    kind: str | None = Field(default=None, max_length=40)
    name_zh: str | None = _NAME_O
    name_en: str | None = _NAME_O
    aliases: list[_ALIAS_ITEM] | None = _TAGS_O
    disambiguation: str | None = _TEXT_O
    profile: dict[str, Any] | None = None
    status: str | None = Field(default=None, max_length=40)

    @field_validator("profile")
    @classmethod
    def _profile_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _json_within_limit(value)

    def data(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "reason" and v is not None}


class ApproveEntityBody(BaseModel):
    reason: str = _REASON


class PinBody(BaseModel):
    reason: str = _REASON
    until: str | None = Field(default=None, max_length=64)


class SuppressBody(BaseModel):
    reason: str = _REASON
    suppressed: bool = True


class ReclassifyBody(BaseModel):
    reason: str = _REASON
    section: str | None = Field(default=None, max_length=40)
    forms: list[_FORM_ITEM] | None = Field(default=None, max_length=20)


class SegmentFix(BaseModel):
    id: str = _ID_R
    text: str = Field(max_length=20_000)


class CorrectBody(BaseModel):
    reason: str = _REASON
    segments: list[SegmentFix] = Field(min_length=1, max_length=500)


class RightsBody(BaseModel):
    reason: str = _REASON
    rights_mode: str = Field(min_length=1, max_length=20)
    rights_basis: str = Field(default="unknown", max_length=200)


class MergeBody(BaseModel):
    reason: str = _REASON
    into: str = _ID_R


class SplitBody(BaseModel):
    reason: str = _REASON
    article_ids: list[_ID_ITEM] = Field(min_length=1, max_length=500)


class MarkBody(BaseModel):
    reason: str = _REASON
    confirmation: str = Field(min_length=1, max_length=40)


class PinClusterBody(BaseModel):
    reason: str = _REASON
    pinned: bool = True


class Sense(BaseModel):
    english: str = Field(min_length=1, max_length=1000)
    note: str | None = Field(default=None, max_length=1000)
    example_zh: str | None = Field(default=None, max_length=1000)
    example_en: str | None = Field(default=None, max_length=1000)
    example_kind: str | None = Field(default=None, max_length=40)
    example_source_url: str | None = _URL_O


class GlossaryCreate(BaseModel):
    reason: str = _REASON
    simplified: str = Field(min_length=1, max_length=200)
    pinyin: str = Field(min_length=1, max_length=200)
    traditional: str | None = Field(default=None, max_length=200)
    category: str = Field(default="vocab", max_length=40)
    status: str = Field(default="approved", max_length=40)
    senses: list[Sense] | None = Field(default=None, max_length=40)


class GlossaryPatch(BaseModel):
    reason: str = _REASON
    simplified: str | None = Field(default=None, max_length=200)
    pinyin: str | None = Field(default=None, max_length=200)
    traditional: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=40)
    status: str | None = Field(default=None, max_length=40)
    senses: list[Sense] | None = Field(default=None, max_length=40)


class RetireBody(BaseModel):
    reason: str = _REASON
    redirect_to: str | None = _ID_O


class FeatureBody(BaseModel):
    reason: str = _REASON
    day: str = Field(min_length=1, max_length=40)
    entry_id: str = _ID_R


class ResolveBody(BaseModel):
    status: str = Field(min_length=1, max_length=40)
    resolution: str = _REASON
    public_note: str | None = _TEXT_O


class JobReasonBody(BaseModel):
    reason: str = _REASON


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
    """Exchange the bootstrap admin token for a session cookie (ADM-01).

    The cookie is ``HttpOnly`` (no script can read it), ``SameSite=Strict`` + ``X-CSRF`` (AC-26),
    scoped to ``/api/admin`` only, and ``Secure`` whenever the request arrived over TLS — force it
    with ``CAIN_ADMIN_COOKIE_SECURE=1`` (SEC, 2026-12-03).
    """
    raw, expires = auth.login(request, body.token)
    response.set_cookie(
        key=auth.COOKIE_NAME, value=raw, httponly=True, secure=auth.cookie_secure(request),
        samesite="strict", path="/api/admin", max_age=int(auth.SESSION_TTL.total_seconds()),
        expires=int(expires.timestamp()),
    )
    return {"ok": True, "actor": "admin", "expires_at": expires.astimezone(UTC).isoformat()}


@router.post("/logout")
def logout(request: Request, response: Response, actor: str = Actor) -> dict[str, Any]:
    token = request.cookies.get(auth.COOKIE_NAME)
    revoked = auth.revoke_session(token) if token else False
    # The removal cookie must repeat the original Path/SameSite/HttpOnly attributes or the browser
    # keeps the live session cookie and "logout" silently does nothing.
    response.delete_cookie(auth.COOKIE_NAME, path="/api/admin", httponly=True,
                           secure=auth.cookie_secure(request), samesite="strict")
    logger.info("admin logout", extra={"actor": actor, "revoked": revoked})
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
def list_articles(status: str | None = Query(default=None, max_length=40),
                  source: str | None = Query(default=None, max_length=64),
                  cursor: str | None = Query(default=None, max_length=512), limit: int = Query(default=25, ge=1, le=100),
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
def list_entities(q: str | None = Query(default=None, max_length=200),
                  kind: str | None = Query(default=None, max_length=40),
                  status: str | None = Query(default=None, max_length=40),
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
def retention_prune(actor: str = Actor) -> dict[str, Any]:
    """Apply the retention windows now instead of waiting for tonight's sweep (admin only: this
    deletes stored text). The windows live in ``[retention]``; see ``cain retention prune``."""
    from cain.admin import retention

    result = retention.prune()
    # Destructive and reasonless by design (the windows are the policy), so the actor at least goes
    # to the application log (SEC, 2026-12-03).
    logger.info("admin retention prune", extra={"actor": actor, "revisions": result.get("revisions")})
    return result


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
def recompute_trends(actor: str = Actor) -> dict[str, Any]:
    result = service.recompute_trends()
    logger.info("admin trends recomputed", extra={"actor": actor})
    return result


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
def list_corrections(status: str | None = Query(default=None, max_length=40),
                     cursor: str | None = Query(default=None, max_length=512),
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
def jobs(state: str | None = Query(default=None, max_length=40),
         kind: str | None = Query(default=None, max_length=40),
         limit: int = Query(default=50, ge=1, le=200), _: str = Actor) -> dict[str, Any]:
    return service.jobs_overview(state=state, kind=kind, limit=limit)


@router.post("/jobs/{job_id}/retry")
def retry_job(body: JobReasonBody, job_id: int = Path(ge=1, le=9_007_199_254_740_991),
              actor: str = Actor) -> dict[str, Any]:
    return service.retry_job(job_id, reason=body.reason, actor=actor)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(body: JobReasonBody, job_id: int = Path(ge=1, le=9_007_199_254_740_991),
               actor: str = Actor) -> dict[str, Any]:
    return service.cancel_job(job_id, reason=body.reason, actor=actor)


@router.get("/budget")
def budget(days: int = Query(default=14, ge=1, le=90), _: str = Actor) -> dict[str, Any]:
    return service.budget_usage(days=days)

