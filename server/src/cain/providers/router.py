"""Role → provider/model routing (ARCHITECTURE §5).

Stages name a *role* (``summarize``, ``review_translation``…); ``config/pipeline.toml`` maps
role → model alias → exact provider model id. Nothing else may pick a model, so an
operator changing ``[models]`` cannot silently move a stage to an unapproved model
(PIPE-07 / PROV-01). ``CAIN_LLM_PROVIDER=fake`` swaps in the deterministic fake for tests.
"""
from __future__ import annotations

import hashlib

from cain.config import pipeline_config, settings
from cain.providers.base import ModelProvider
from cain.providers.collective import CollectiveProvider
from cain.providers.fake import FakeProvider

__all__ = ["config_hash", "fake_provider", "model_id_for", "outage_fallback_alias", "provider_for", "resource_for"]

_fake: FakeProvider | None = None
_collective: CollectiveProvider | None = None
_collective_url: str = ""


def _resolve(role: str) -> tuple[str, str]:
    """(alias, exact model id) for a role; ValueError on an unconfigured role."""
    cfg = pipeline_config()
    alias = (cfg.get("roles") or {}).get(role)
    if not alias:
        raise ValueError(f"unknown model role: {role}")
    model_id = (cfg.get("models") or {}).get(alias)
    if not model_id:
        raise ValueError(f"model role {role!r} points at unknown alias {alias!r}")
    return str(alias), str(model_id)


def model_id_for(role: str) -> str:
    return _resolve(role)[1]


def outage_fallback_alias(alias: str) -> str | None:
    """``[outage_fallback]``: the alias to use while ``alias``'s model is offline on the Collective, if any."""
    cfg = pipeline_config()
    fallback = (cfg.get("outage_fallback") or {}).get(alias)
    if not fallback or fallback == alias or not (cfg.get("models") or {}).get(fallback):
        return None
    return str(fallback)


def provider_for(role: str, *, alias_override: str | None = None) -> tuple[ModelProvider, str, str]:
    """(provider, exact model id, alias) for a stage role (or, during an outage, for ``alias_override``)."""
    global _fake, _collective, _collective_url
    alias, model_id = _resolve(role)
    if alias_override:
        alias, model_id = alias_override, str(pipeline_config()["models"][alias_override])
    s = settings()
    if settings().llm_provider == "fake":
        if _fake is None:
            _fake = FakeProvider()
        return _fake, model_id, alias
    if _collective is None or _collective_url != s.llm_base_url:
        _collective = CollectiveProvider(s.llm_base_url, s.llm_api_key)
        _collective_url = s.llm_base_url
    return _collective, model_id, alias


def fake_provider() -> FakeProvider:
    """The module-level fake singleton (tests script it; ``reset()`` between cases)."""
    global _fake
    if _fake is None:
        _fake = FakeProvider()
    return _fake


def resource_for(role: str) -> str:
    """Queue resource bucket for the role's model alias (§4 concurrency limits)."""
    return "model:" + _resolve(role)[0]


def config_hash(role: str, prompt_id: str) -> str:
    """Short idempotency fingerprint: reruns only when the model or prompt version changes."""
    model_id = model_id_for(role)
    return hashlib.sha256(f"{model_id}{prompt_id}".encode()).hexdigest()[:10]
