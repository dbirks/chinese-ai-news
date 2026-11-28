"""Deterministic fake provider for tests, CI and demos (ARCHITECTURE §5).

No network, no secrets: outputs are derived from a sha256 of the user text, so the same
input always yields the same data. ``script`` lets tests queue exact payloads and failures
per schema name (FIFO); ``generators`` lets a test build data for a schema by hand.
"""
from __future__ import annotations

import hashlib
import random
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from cain.providers.base import InvalidOutput, ModelResult, now_utc, truncate

__all__ = ["FakeProvider"]

Generator = Callable[[str, random.Random], dict[str, Any]]
_SCRIPT_INVALID = "invalid"
_MAX_AUTO_DEPTH = 6


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


class FakeProvider:
    """ModelProvider stand-in. Same input → same output."""

    name = "fake"

    def __init__(self) -> None:
        self.script: dict[str, list[Any]] = {}
        self.generators: dict[str, Generator] = {}

    def reset(self) -> None:
        """Drop queued scripts and custom generators (call between tests)."""
        self.script.clear()
        self.generators.clear()

    # -- ModelProvider API ------------------------------------------------------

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
        key = schema.__name__
        rng = random.Random(int(_digest(user, key)[:16], 16))
        queued = self.script.get(key)
        if queued:
            entry = queued.pop(0)
            if isinstance(entry, BaseException):
                raise entry
            if entry == _SCRIPT_INVALID:
                raise InvalidOutput("fake provider scripted invalid output", raw="not json at all {")
            raw = dict(entry)
        elif key in self.generators:
            raw = self.generators[key](user, rng)
        else:
            raw = self._auto(schema, user, rng)
        try:
            data = schema.model_validate(raw).model_dump(mode="json")
        except ValidationError as exc:  # a scripted/generator payload that cannot validate
            raise InvalidOutput(f"fake output did not match {key}: {exc.title}", raw=str(raw)) from exc
        return ModelResult(
            data=data,
            requested_model=model,
            resolved_model=f"fake/{model}",
            prompt_tokens=len(user) // 4,
            completion_tokens=50,
            request_ref=f"fake_{truncate(_digest(user, key, model), 16)}",
            started_at=started_at,
            completed_at=now_utc(),
        )

    # -- schema filling ---------------------------------------------------------

    def _auto(self, schema: type[BaseModel], user: str, rng: random.Random) -> dict[str, Any]:
        js = schema.model_json_schema()
        return self._fill_object(js, js.get("$defs", {}), user, rng, path=schema.__name__, depth=0)

    def _fill_object(
        self, node: dict[str, Any], defs: dict[str, Any], user: str, rng: random.Random, *, path: str, depth: int
    ) -> dict[str, Any]:
        out: dict[str, Any] = {}
        required = node.get("required", [])
        for name, prop in (node.get("properties") or {}).items():
            if name not in required:
                continue  # optional fields keep their schema default
            out[name] = self._fill(prop, defs, user, rng, path=f"{path}.{name}", depth=depth + 1)
        return out

    def _fill(self, node: dict[str, Any], defs: dict[str, Any], user: str, rng: random.Random, *, path: str, depth: int) -> Any:
        if "$ref" in node:
            ref = node["$ref"].rsplit("/", 1)[-1]
            return self._fill_object(dict(defs.get(ref, {})), defs, user, rng, path=path, depth=depth)
        if node.get("enum"):
            return node["enum"][0]
        if "const" in node:
            return node["const"]
        branches = node.get("anyOf") or node.get("oneOf")
        if branches:
            if any(b.get("type") == "null" for b in branches):
                return None  # Optional → None keeps fake payloads honest about unknowns
            return self._fill(branches[0], defs, user, rng, path=path, depth=depth)

        types = node.get("type")
        kind = types[0] if isinstance(types, list) else types
        if kind == "object" or "properties" in node:
            if depth >= _MAX_AUTO_DEPTH:
                return {}
            return self._fill_object(node, defs, user, rng, path=path, depth=depth)
        if kind == "array":
            low = node.get("minItems", node.get("minLength")) or 1
            high = node.get("maxItems", node.get("maxLength"))
            count = low if high is None else min(low, high)
            items = node.get("items") or {"type": "string"}
            return [
                self._fill(items, defs, user, rng, path=f"{path}[{i}]", depth=depth + 1) for i in range(max(count, 1))
            ]
        if kind == "boolean":
            return True
        if kind == "integer":
            return _num(node, integer=True)
        if kind in ("number",):
            return _num(node, integer=False)
        if kind == "null":
            return None
        return _text(node, user, path)


def _text(node: dict[str, Any], user: str, path: str) -> str:
    fmt = node.get("format")
    value = f"fake {fmt or path.rsplit('.', 1)[-1]} {_digest(user, path)[:4]}"
    if node.get("maxLength") is not None:
        value = value[: node["maxLength"]]
    if node.get("minLength"):
        value = value.ljust(node["minLength"], "x")
    return value


def _num(node: dict[str, Any], *, integer: bool) -> int | float:
    value: float = 1 if integer else 0.5
    low = node.get("minimum", node.get("exclusiveMinimum"))
    high = node.get("maximum", node.get("exclusiveMaximum"))
    if low is not None and value < low:
        value = low
    if high is not None and value > high:
        value = high
    return round(value) if integer else value
