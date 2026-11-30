"""Model provider contract (ARCHITECTURE §5).

One call shape for every pipeline stage: give a pydantic schema, get validated data back
plus the provenance fields the ``processing_runs`` row needs (PROV-01).

Reasoning-tag names are assembled at import time (``OPEN`` / ``CLOSE``) so the literal tag
never appears in this repository's source, prompts or logs.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

OPEN = "<" + "think" + ">"
CLOSE = "</" + "think" + ">"

RAW_TRUNCATE = 4000

__all__ = [
    "CLOSE",
    "OPEN",
    "InvalidOutput",
    "ModelProvider",
    "ModelResult",
    "ProviderError",
    "TransientProviderError",
    "extract_json",
    "now_utc",
    "truncate",
]


def now_utc() -> datetime:
    return datetime.now(UTC)


def truncate(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit]


class ModelResult(BaseModel):
    """Validated model output plus everything needed to record provenance."""

    data: dict[str, Any] = Field(default_factory=dict)
    requested_model: str
    resolved_model: str | None = None  # response.model from the server; None if absent
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    request_ref: str | None = None
    started_at: datetime
    completed_at: datetime


class ProviderError(Exception):
    """Base provider failure. Non-retryable unless it is a TransientProviderError."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class TransientProviderError(ProviderError):
    """429/5xx/timeout/connection reset — the job should retry with backoff."""

    def __init__(self, message: str, *, status: int | None = None, retry_after_s: int | None = None,
                 unavailable: bool = False) -> None:
        super().__init__(message, status=status)
        self.retry_after_s = retry_after_s
        # True when the gateway says no one is serving this model right now (an outage of that model only).
        self.unavailable = unavailable


class InvalidOutput(ProviderError):
    """Model replied, but the content was not JSON matching the stage schema."""

    def __init__(self, message: str, *, raw: str = "") -> None:
        super().__init__(message)
        self.raw = truncate(raw, RAW_TRUNCATE)


@runtime_checkable
class ModelProvider(Protocol):
    """Structural contract implemented by CollectiveProvider and FakeProvider."""

    name: str

    def generate_structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        timeout_s: float,
        max_tokens: int = 4000,
    ) -> ModelResult: ...


_FENCE = re.compile(r"```(?:json|JSON)?[ \t]*\r?\n?(.*?)(?:```|\Z)", re.DOTALL)


def strip_reasoning(text: str) -> str:
    """Remove model reasoning blocks (OPEN … CLOSE); an unclosed block runs to the end."""
    out = text
    while True:
        start = out.find(OPEN)
        if start < 0:
            return out
        end = out.find(CLOSE, start + len(OPEN))
        stop = len(out) if end < 0 else end + len(CLOSE)
        out = out[:start] + out[stop:]


def _balanced_objects(text: str) -> list[str]:
    """All top-level ``{…}`` spans, string- and escape-aware, in order of appearance."""
    out: list[str] = []
    depth = 0
    start = -1
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                out.append(text[start : i + 1])
    return out


def extract_json(text: str) -> dict[str, Any]:
    """Pull the model's JSON object out of reasoning blocks / prose / ``` fences."""
    body = strip_reasoning(text or "")
    candidates = [body]
    fence = _FENCE.search(body)
    if fence:
        candidates.insert(0, fence.group(1))
    for candidate in candidates:
        for chunk in [candidate.strip(), *_balanced_objects(candidate)]:
            if not chunk:
                continue
            try:
                parsed = json.loads(chunk)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                return parsed
    raise InvalidOutput("model output contained no JSON object", raw=text or "")
