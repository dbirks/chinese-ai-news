"""LLM Collective client (OpenAI-compatible ``/chat/completions``) — ARCHITECTURE §5.

Only approved model ids (``config/pipeline.toml`` ``[models]``) are ever sent here; the
router resolves aliases. The API key is never logged, nor are full prompts or bodies.
"""
from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from cain import log
from cain.config import settings
from cain.providers.base import (
    InvalidOutput,
    ModelResult,
    ProviderError,
    TransientProviderError,
    extract_json,
    now_utc,
    truncate,
)

logger = log.get("providers.collective")

__all__ = ["CollectiveProvider"]

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
TEMPERATURE = 0.2
REPAIR_TRUNCATE = 1500
_SCHEMA_HINT = "\n\nReturn ONLY a JSON object matching this JSON Schema:\n"


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _retry_after(resp: httpx.Response) -> int | None:
    value = resp.headers.get("retry-after")
    if not value:
        return None
    try:
        seconds = int(float(value.strip()))
    except ValueError:
        return None
    return max(seconds, 0)


class CollectiveProvider:
    """Blocking httpx client with one JSON-repair attempt per call."""

    name = "collective"

    def __init__(self, base_url: str, api_key: str, client: httpx.Client | None = None) -> None:
        if not base_url:
            # No default gateway ships with the code (public repo): the operator sets CAIN_LLM_BASE_URL,
            # or runs with CAIN_LLM_PROVIDER=fake for tests/demos.
            raise ProviderError("CAIN_LLM_BASE_URL is not set")
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._client = client
        self._owns_client = client is None

    # -- plumbing ---------------------------------------------------------------

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client()
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def _post(self, payload: dict[str, Any], timeout_s: float) -> httpx.Response:
        try:
            return self._http().post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {self._api_key}", "User-Agent": settings().llm_user_agent},
                timeout=timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise TransientProviderError(f"collective request timed out after {timeout_s:.0f}s") from exc
        except httpx.TransportError as exc:  # connection reset, DNS, protocol errors
            # Treated like 503 (service unavailable): the gateway is down, not this request.
            raise TransientProviderError(f"collective connection failed: {type(exc).__name__}", status=503) from exc

    def _complete(
        self, messages: list[dict[str, str]], *, model: str, timeout_s: float, max_tokens: int
    ) -> tuple[str, tuple[int | None, int | None], str | None, str | None]:
        payload = {
            "model": model,
            "messages": messages,
            "temperature": TEMPERATURE,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        resp = self._post(payload, timeout_s)
        if resp.status_code in RETRY_STATUSES or resp.status_code >= 500:
            raise TransientProviderError(
                f"collective returned {resp.status_code}",
                status=resp.status_code,
                retry_after_s=_retry_after(resp),
            )
        if resp.status_code == 404 and "not currently available" in resp.text:
            # The model exists but no contributor is serving it right now (GPU busy/restarting). That is an outage,
            # not a bad request: wait and retry like a 503 instead of killing the job.
            raise TransientProviderError(f"collective: {model} not currently available", status=503,
                                         retry_after_s=_retry_after(resp), unavailable=True)
        if resp.status_code >= 400:
            logger.warning("provider_reject", extra={"status": resp.status_code, "model": model})
            raise ProviderError(f"collective returned {resp.status_code}", status=resp.status_code)
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderError("collective response was not JSON", status=resp.status_code) from exc
        if not isinstance(body, dict):
            raise ProviderError("collective response was not an object", status=resp.status_code)
        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("collective response missing choices[0].message", status=resp.status_code) from exc
        if not isinstance(message, dict):
            raise ProviderError("collective response message was not an object", status=resp.status_code)
        content = message.get("content")
        # reasoning_content is the model's private scratchpad: never acceptable as output.
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        tokens = (_int_or_none(usage.get("prompt_tokens")), _int_or_none(usage.get("completion_tokens")))
        if not isinstance(content, str) or not content.strip():
            raise InvalidOutput("collective returned empty content", raw="")
        return content, tokens, body.get("model"), body.get("id")

    @staticmethod
    def _system_with_schema(system: str, schema: type[BaseModel]) -> str:
        return system + _SCHEMA_HINT + json.dumps(schema.model_json_schema(), ensure_ascii=False)

    @staticmethod
    def _validate(content: str, schema: type[BaseModel]) -> dict[str, Any]:
        data = extract_json(content)
        try:
            return schema.model_validate(data).model_dump(mode="json")
        except ValidationError as exc:
            raise InvalidOutput(f"model output did not match {schema.__name__}", raw=content) from exc

    # -- public API -------------------------------------------------------------

    def generate_structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        timeout_s: float,
        max_tokens: int = 4000,
    ) -> ModelResult:
        started_at = now_utc()
        messages: list[dict[str, str]] = [
            {"role": "system", "content": self._system_with_schema(system, schema)},
            {"role": "user", "content": user},
        ]
        content, (prompt_tokens, completion_tokens), resolved_model, request_ref = self._complete(
            messages, model=model, timeout_s=timeout_s, max_tokens=max_tokens
        )
        try:
            data = self._validate(content, schema)
        except InvalidOutput as exc:
            # ONE repair attempt: show the bad output and the validation error, ask for JSON only.
            repair = list(messages) + [
                {"role": "assistant", "content": truncate(content, REPAIR_TRUNCATE)},
                {
                    "role": "user",
                    "content": (
                        "Your previous reply was not usable. Validation error:\n"
                        f"{truncate(str(exc), REPAIR_TRUNCATE)}\nPrevious reply:\n"
                        f"{truncate(exc.raw or content, REPAIR_TRUNCATE)}\n"
                        "Return ONLY a corrected JSON object that matches the schema. No prose, no fences."
                    ),
                },
            ]
            logger.info("repair_attempt", extra={"model": model, "schema": schema.__name__})
            content, second_tokens, resolved_model, request_ref = self._complete(
                repair, model=model, timeout_s=timeout_s, max_tokens=max_tokens
            )
            prompt_tokens = _sum_tokens(prompt_tokens, second_tokens[0])
            completion_tokens = _sum_tokens(completion_tokens, second_tokens[1])
            data = self._validate(content, schema)  # still bad → InvalidOutput propagates

        return ModelResult(
            data=data,
            requested_model=model,
            resolved_model=resolved_model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            request_ref=request_ref,
            started_at=started_at,
            completed_at=now_utc(),
        )


def _sum_tokens(a: int | None, b: int | None) -> int | None:
    if a is None and b is None:
        return None
    return (a or 0) + (b or 0)
