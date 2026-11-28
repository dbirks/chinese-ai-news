# ADR 0003: Models — LLM Collective only; author and reviewer on different models

Date: 2026-11-28 · Status: accepted (owner)

**Decision.** The app calls only `david-birks/qwen3-8-flash-next` and `david-birks/inkling-2-mini` through the
OpenAI-compatible Collective endpoint. No Claude/Anthropic or other provider. Default roles: flash-next writes
(classification, summaries, translations, annotations, trend synthesis); inkling-2-mini reviews summaries and
translations. Roles, concurrency and prompt versions live in `config/pipeline.toml`.

**Why.** Owner decision. Different models for author and reviewer give a more independent check (VER-03); when an
operator maps both roles to one model, reviews are stored and displayed as not independent.

**Consequences.** Inkling runs on a shared GPU node: max one concurrent call. Every call records requested and
server-reported model ids, timestamps, prompt id/hash and tokens (PROV-01). Costs are tokens, not dollars (self-hosted).
