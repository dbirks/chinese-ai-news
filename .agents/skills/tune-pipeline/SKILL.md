---
name: tune-pipeline
description: Adjust the content pipeline without code changes - model per role, concurrency, cadence, budgets, ranking weights, prompt versions. Use when the pipeline is too slow, too expensive, overloading the Collective, publishing too much or too little, or when a prompt needs improving.
---

# Tune the pipeline

All knobs live in `server/config/pipeline.toml`. The worker re-reads it when the file changes (no restart).
After editing run `cd server && uv run cain config check --json` (validates roles → models, allowed model ids).

| Want to… | Change |
| --- | --- |
| Use a different model for a stage | `[roles] <stage> = "flash" \| "inkling"`. Keep author/reviewer pairs on different models (summarize vs review_summary, translate vs review_translation) so reviews stay independent; the UI discloses same-model review honestly. |
| Ease load on the Collective | lower `[concurrency] "model:flash"` / `"model:inkling"` (inkling must stay ≤ 1: shared GPU node). |
| Spend fewer tokens | lower `[budget] daily_tokens`, raise `[stages] enrich_min_screen`, lower `enrich_per_source_daily`. When the budget is hit, enrichment pauses and ingestion continues. |
| Poll more/less often | per source `poll_interval_s` in `config/sources.yaml` (then `cain sources sync`). |
| Change ranking | `[ranking]` weights (renormalized over known dimensions). Bump `policy_version` when weights change. |
| Change trends | `[trends]` windows, `min_independent_sources`, weights, `algorithm_version`. |
| Improve a prompt | copy `server/src/cain/prompts/<stage>.vN.md` to `vN+1`, edit, run the stage tests (`uv run pytest -q tests -k <stage>`). The new version is used automatically; idempotency keys include the prompt id, so items re-run only when reprocessed (`cain article reprocess <id> --stage <stage>`). Pin a version with `[prompts] <stage> = N`. |

Never add a model id other than `david-birks/qwen3-8-flash-next` and `david-birks/inkling-2-mini` (owner decision).
