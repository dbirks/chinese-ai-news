"""``run_model``: the only way a stage calls a model (ARCHITECTURE §5).

Wraps every call with the two cross-cutting guarantees the product spec demands:

* **PROV-01** — one ``processing_runs`` row per attempt with provider, requested/resolved
  model, prompt id + hash, timestamps, tokens, request ref and output hash.
* **PIPE-07** — a daily *and* monthly token budget checked against *committed usage plus
  in-flight reservations* under an advisory lock; over either raises ``BudgetPaused`` (the queue
  parks the job for 15 minutes instead of burning the cap).

Failures are translated into the queue's error classes (§2): provider trouble, invalid
output and timeouts are transient (retried with backoff, bounded by the job's attempts),
a provider rejection is permanent.
"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any, NoReturn

from pydantic import BaseModel, ValidationError

from cain import db, ids, log
from cain.config import pipeline_config
from cain.jobs.runner import BudgetPaused, PermanentError, Throttled, TransientError
from cain.prompts import Prompt
from cain.providers import router
from cain.providers.base import InvalidOutput, ModelResult, ProviderError, TransientProviderError, truncate

logger = log.get("pipeline.runs")

__all__ = ["BudgetPaused", "ModelResult", "run_model"]

BUDGET_LOCK_KEY = 7262002  # serialises the budget check + reservation across workers
GRACE_S = 30.0  # wall-clock slack over the provider's own http timeout
DIAGNOSTIC_TRUNCATE = 2000

_BUDGET_DEFAULTS = {
    "daily_tokens": 4_000_000,
    "monthly_tokens": 60_000_000,
    "stage_max_input_chars": 24_000,
    "reserve_per_call_tokens": 6_000,
}
_TIMEOUT_DEFAULTS = {"model_call_s": 240, "rate_limit_wait_s": 120}


def _cfg_value(section: str, key: str) -> Any:
    cfg = pipeline_config()
    table = cfg.get(section) or {}
    fallback = {"budget": _BUDGET_DEFAULTS, "timeouts": _TIMEOUT_DEFAULTS}[section]
    return table.get(key, fallback[key])


def _canonical_hash(data: dict[str, Any]) -> str:
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def _reserve(*, stage: str, provider_name: str, model_id: str, article_id: str | None, revision_id: str | None,
             input_artifact_ids: list[str], initiator: str) -> tuple[str, int | None]:
    """Lock, check the day's and month's budgets, write the run row + reservation.

    Returns ``(run_id, ledger_id)``; ``ledger_id`` is ``None`` when a budget pause was recorded.
    """
    reserve = int(_cfg_value("budget", "reserve_per_call_tokens"))
    daily = int(_cfg_value("budget", "daily_tokens"))
    monthly = int(_cfg_value("budget", "monthly_tokens"))
    run_id = ids.new_id("run")
    now = datetime.now(UTC)
    with db.conn() as c:
        c.execute("SELECT pg_advisory_xact_lock(%s)", (BUDGET_LOCK_KEY,))
        used = c.execute(
            """
            SELECT COALESCE(SUM(tokens + reserved_tokens), 0) AS n
            FROM budget_ledger
            WHERE day = (now() AT TIME ZONE 'utc')::date
            """
        ).fetchone()["n"]
        reason = None
        if used + reserve > daily:
            reason = f"daily token budget reached ({used} used + {reserve} reserved > {daily})"
        elif monthly > 0:
            # PIPE-07: the month ceiling is checked over the same ledger, one calendar (UTC) month.
            month_used = c.execute(
                """
                SELECT COALESCE(SUM(tokens + reserved_tokens), 0) AS n
                FROM budget_ledger
                WHERE day >= (date_trunc('month', now() AT TIME ZONE 'utc')::date)::date
                """
            ).fetchone()["n"]
            if month_used + reserve > monthly:
                reason = f"monthly token budget reached ({month_used} used + {reserve} reserved > {monthly})"
        if reason is not None:
            logger.warning("budget_paused", extra={"stage": stage, "run_id": run_id,
                                                   "used": used, "daily": daily, "monthly": monthly})
            c.execute(
                """
                INSERT INTO processing_runs (id, stage, article_id, revision_id, input_artifact_ids, provider,
                                             requested_model, started_at, completed_at, outcome, error_class,
                                             initiator, diagnostics)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'budget_paused', 'budget', %s, %s)
                """,
                (
                    run_id, stage, article_id, revision_id, input_artifact_ids, provider_name, model_id,
                    now, now, initiator, reason,
                ),
            )
            return run_id, None  # committed with the context manager; caller raises BudgetPaused
        c.execute(
            """
            INSERT INTO processing_runs (id, stage, article_id, revision_id, input_artifact_ids, provider,
                                         requested_model, started_at, outcome, initiator)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s)
            """,
            (run_id, stage, article_id, revision_id, input_artifact_ids, provider_name, model_id, now, initiator),
        )
        ledger_id = c.execute(
            "INSERT INTO budget_ledger (stage, model, reserved_tokens, run_id) VALUES (%s, %s, %s, %s) RETURNING id",
            (stage, model_id, reserve, run_id),
        ).fetchone()["id"]
        return run_id, ledger_id


def _finish(
    run_id: str,
    ledger_id: int | None,
    *,
    outcome: str,
    error_class: str | None,
    result: ModelResult | None = None,
    prompt: Prompt | None = None,
    output_hash: str | None = None,
    diagnostics: str | None = None,
) -> None:
    """Write the terminal provenance state and settle the budget reservation."""
    tokens = 0
    if result is not None:
        tokens = (result.prompt_tokens or 0) + (result.completion_tokens or 0)
    with db.conn() as c:
        c.execute(
            """
            UPDATE processing_runs
               SET completed_at = now(), outcome = %s, error_class = %s,
                   resolved_model = %s, prompt_tokens = %s, completion_tokens = %s,
                   request_ref = %s, output_hash = %s, prompt_id = %s, prompt_hash = %s,
                   policy_version = %s, diagnostics = %s
             WHERE id = %s
            """,
            (
                outcome, error_class,
                result.resolved_model if result else None,
                result.prompt_tokens if result else None,
                result.completion_tokens if result else None,
                result.request_ref if result else None,
                output_hash,
                prompt.id if prompt else None,
                prompt.hash if prompt else None,
                prompt.id if prompt else None,
                diagnostics[:DIAGNOSTIC_TRUNCATE] if diagnostics else None,
                run_id,
            ),
        )
        if ledger_id is not None:
            c.execute("UPDATE budget_ledger SET tokens = %s, reserved_tokens = 0 WHERE id = %s", (tokens, ledger_id))


def _call(provider: Any, *, model_id: str, prompt: Prompt, schema: type[BaseModel], user: str,
          timeout_s: float) -> ModelResult:
    """Provider call with a wall-clock guard so a wedged connection cannot hold the worker forever."""

    def invoke() -> ModelResult:
        budget = pipeline_config().get("budget") or {}
        stage_max = (budget.get("max_output_tokens_by_stage") or {}).get(prompt.stage)
        max_tokens = int(stage_max or budget.get("max_output_tokens", 8000))
        return provider.generate_structured(
            model=model_id, system=prompt.system, user=user, schema=schema, timeout_s=timeout_s,
            max_tokens=max_tokens,
        )

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="model-call")
    future = executor.submit(invoke)
    try:
        return future.result(timeout=timeout_s + GRACE_S)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def run_model(
    *,
    stage: str,
    role: str,
    schema: type[BaseModel],
    prompt: Prompt,
    user: str,
    article_id: str | None = None,
    revision_id: str | None = None,
    input_artifact_ids: list[str] | tuple[str, ...] = (),
    initiator: str = "scheduler",
) -> tuple[str, BaseModel, ModelResult]:
    """Budget-checked, fully recorded model call. Returns (run_id, validated model, ModelResult).

    If the role's model is offline on the Collective ("not currently available") and ``[outage_fallback]`` names
    another alias for it, the call is made once more on that model. The run records the model that actually
    answered, so reviews computed from it are disclosed as self-checked when author and reviewer coincide.
    """
    kwargs = {"stage": stage, "role": role, "schema": schema, "prompt": prompt, "user": user, "article_id": article_id,
                  "revision_id": revision_id, "input_artifact_ids": input_artifact_ids, "initiator": initiator}
    try:
        return _run_model_once(**kwargs)
    except _ModelUnavailable as exc:
        fallback = router.outage_fallback_alias(exc.alias)
        if not fallback:
            raise exc.throttled from exc.__cause__
        logger.warning("model_outage_fallback", extra={"stage": stage, "alias": exc.alias, "fallback": fallback})
        return _run_model_once(**kwargs, alias_override=fallback)


class _ModelUnavailable(Exception):
    def __init__(self, alias: str, throttled: Throttled) -> None:
        super().__init__(str(throttled))
        self.alias = alias
        self.throttled = throttled


def _run_model_once(
    *,
    stage: str,
    role: str,
    schema: type[BaseModel],
    prompt: Prompt,
    user: str,
    article_id: str | None,
    revision_id: str | None,
    input_artifact_ids: list[str] | tuple[str, ...],
    initiator: str,
    alias_override: str | None = None,
) -> tuple[str, BaseModel, ModelResult]:
    provider, model_id, alias = router.provider_for(role, alias_override=alias_override)
    provider_name = getattr(provider, "name", "unknown")
    artifacts = list(input_artifact_ids)
    run_id, ledger_id = _reserve(
        stage=stage,
        provider_name=provider_name,
        model_id=model_id,
        article_id=article_id,
        revision_id=revision_id,
        input_artifact_ids=artifacts,
        initiator=initiator,
    )
    if ledger_id is None:
        raise BudgetPaused(f"model token budget reached before {stage} ({model_id})")

    diagnostics: list[str] = []
    max_chars = int(_cfg_value("budget", "stage_max_input_chars"))
    if len(user) > max_chars:
        user = user[:max_chars]
        diagnostics.append("input_truncated")
    timeout_s = float(_cfg_value("timeouts", "model_call_s"))

    def fail(outcome: str, error_class: str, cause: Exception, *, raw: str | None = None,
             retry_after_s: int | None = None) -> NoReturn:
        """Record the failed attempt, settle the reservation, raise the queue's error class."""
        diagnostics.append(truncate(raw or str(cause), DIAGNOSTIC_TRUNCATE))
        _finish(
            run_id,
            ledger_id,
            outcome=outcome,
            error_class=error_class,
            prompt=prompt,
            diagnostics="\n".join(diagnostics),
        )
        logger.warning(
            "model_call_failed",
            extra={"run_id": run_id, "stage": stage, "outcome": outcome, "model": model_id},
        )
        if error_class == "permanent":
            raise PermanentError(f"{stage}: {cause}") from cause
        if error_class == "throttled":
            raise Throttled(f"{stage}: {cause}", retry_after_s=retry_after_s or 120) from cause
        raise TransientError(f"{stage}: {cause}") from cause

    try:
        result = _call(provider, model_id=model_id, prompt=prompt, schema=schema, user=user, timeout_s=timeout_s)
    except TransientProviderError as exc:
        # 429 and gateway-side failures (502/503/504, connection refused): the Collective is busy or briefly down.
        # Wait and retry without spending the job's attempts, so an outage can't kill the backlog.
        if getattr(exc, "status", None) in (429, 502, 503, 504):
            wait = max(int(_cfg_value("timeouts", "rate_limit_wait_s")), int(exc.retry_after_s or 0))
            if getattr(exc, "unavailable", False) and alias_override is None:
                try:
                    fail("rate_limited", "throttled", exc, retry_after_s=wait)
                except Throttled as throttled:
                    raise _ModelUnavailable(alias, throttled) from exc
            fail("rate_limited", "throttled", exc, retry_after_s=wait)
        fail("provider_error", "transient", exc)
    except TimeoutError as exc:
        fail("timeout", "transient", exc)
    except InvalidOutput as exc:
        fail("invalid_output", "transient", exc, raw=exc.raw)
    except ProviderError as exc:
        fail("provider_error", "permanent", exc)

    try:
        instance = schema.model_validate(result.data)
    except ValidationError as exc:
        fail("invalid_output", "transient", exc, raw=str(exc))

    _finish(
        run_id,
        ledger_id,
        outcome="ok",
        error_class=None,
        result=result,
        prompt=prompt,
        output_hash=_canonical_hash(instance.model_dump(mode="json")),
        diagnostics="\n".join(diagnostics) or None,
    )
    logger.info(
        "model_call_ok",
        extra={
            "run_id": run_id,
            "stage": stage,
            "prompt_id": prompt.id,
            "resolved_model": result.resolved_model,
        },
    )
    return run_id, instance, result
