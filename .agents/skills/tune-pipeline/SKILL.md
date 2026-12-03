---
name: tune-pipeline
description: Adjust the content pipeline without code changes - model per role, concurrency, cadence, budgets, what qualifies for publication ([publication]), queue order ([stage_priority]), ranking weights, prompt versions, retention windows. Use when the pipeline is too slow, too expensive, overloading the Collective, publishing too much or too little, holding back too many stories, or when a prompt needs improving.
---

# Tune the pipeline

All knobs live in `server/config/pipeline.toml`. The worker re-reads it when the file changes (no restart).
After editing run `cd server && uv run cain config check --json` (validates roles → models, allowed model ids).
The publication policy (ADR 0005), the queue order and the retention windows are config, not code — change them here
before anyone reaches for an editor.

| Want to… | Change |
| --- | --- |
| Use a different model for a stage | `[roles] <stage> = "flash" \| "inkling"`. Keep author/reviewer pairs on different models (summarize vs review_summary, translate vs review_translation) so reviews stay independent; a same-model review is still allowed but is disclosed as "self-checked". |
| Change what may be published | Publishing a complete, reviewed translation is the rule, not a switch (D-038): the gate never returns another publishable mode, and there is no `require_full_translation` key any more. `[publication]` still has `require_summary` (on = an approved TL;DR is required too; off = a complete translation may ship without one — it never brings back a summary/link card) and `max_chars` (throughput guard: a story longer than this is marked `skipped`/`too_long` before any translation chunk; `0` disables the guard). |
| Let finished stories outrank new work | `[stage_priority]` — the boost added to a job kind's priority at enqueue (`publish 600, annotate 500, review_translation 450, translate 400, review_summary 350, summarize 300, screen 100, extract 50`). Later stages first, so a started article finishes and publishes before new items take the shared model slots. |
| Ease load on the Collective | lower `[concurrency] "model:flash"` / `"model:qwen27"` / `"model:inkling"`. Owner ceilings (2026-12-01): flash 6, qwen27 4, inkling 4; `worker_threads` must cover their sum plus fetches. |
| Handle 429s | `[timeouts] rate_limit_wait_s` (120). A 429 re-queues the job after `max(rate_limit_wait_s, the server's Retry-After)` **without consuming an attempt**; the provider call itself is capped by `model_call_s` (240). Lower flash concurrency rather than raising the wait if limits are constant. |
| Spend fewer tokens | lower `[budget] daily_tokens` **or** `monthly_tokens` (the UTC-calendar-month ceiling; either one pauses enrichment while ingestion continues), or cut the volume before the model bill: see the next two rows. |
| Stop JSON being cut off | `[budget] max_output_tokens` (8 000) is the output cap per model call — reasoning plus JSON; long articles need room or the JSON truncates and the attempt fails as `invalid_output`. The optional `max_output_tokens_by_stage = { translate = 12000 }` table (read by `pipeline/runs.py:_call`, not in the shipped file) overrides it per stage. Input per call is capped by `stage_max_input_chars`. |
| Set how much is enriched | `[stages] enrich_min_screen` (0..1) and `enrich_per_source_daily` (editorial cap per source per day) — under ADR 0005 this is effectively the site's daily throughput. |
| Poll more/less often | per source `poll_interval_s` in `config/sources.yaml` (then `cain sources sync`). |
| Let stored text expire sooner | `[retention] raw_text_days` (page text of `link_only` revisions, the only ones we may never show — D-038) / `failed_artifact_days` (raw model output on failed runs); `0` disables that part. `cain retention prune --dry-run` shows the effect first. |
| Change ranking | `[ranking]` weights (renormalized over known dimensions). Bump `policy_version` when weights change. |
| Front page feels stale / too churny | `[ranking] home_half_life_hours` (default 24): home top pick and columns rank by score × 0.5^(age/half-life). Lower = fresher. |
| Change trends | `[trends]` windows, `min_independent_sources`, weights, `algorithm_version`. |
| Improve a prompt | copy `server/src/cain/prompts/<stage>.vN.md` to `vN+1`, edit, run the stage tests (`uv run pytest -q tests -k <stage>`). The new version is used automatically; idempotency keys include the prompt id, so items re-run only when reprocessed (`cain article reprocess <id> --stage <stage>`). Pin a version with `[prompts] <stage> = N`. |

Never add a model id other than `david-birks/qwen3-8-flash-next` and `david-birks/inkling-2-mini` (owner decision).
`uv run cain config check` validates the roles→models map and the allowed model ids; it does **not** validate the other
tables, so a typo or a deleted `[publication]` table is silently read as the default — and the default of
`gate.requires_summary()` is `false`, i.e. a complete translation without an approved TL;DR goes out. Only
`cd server && uv run pytest -q tests/test_full_publish.py::test_shipped_config_requires_an_approved_summary_and_a_length_guard` catches that,
so run it after touching `[publication]`. The full-translation rule itself cannot be turned off: the reader never sees
a half-processed story, and if a change makes translations slower, stories sit in `enriching` instead of going out
unfinished (ADR 0005, D-038).
