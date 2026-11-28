# ADR 0002: Durable job queue in PostgreSQL (no external broker)

Date: 2026-11-28 · Status: accepted

**Decision.** A `jobs` table with unique idempotency keys, leases (`lease_expires_at`), attempts with exponential backoff
and jitter, dependency ids, and *resource buckets* (`model:flash`, `model:inkling`, `host:<name>`, `fetch`) whose
concurrency limits come from `config/pipeline.toml`. Claiming uses `FOR UPDATE SKIP LOCKED` plus a per-resource advisory
lock so limits hold across processes.

**Why.** PIPE-01..03 need durability, restart safety, idempotency and bounded concurrency. Postgres is already required;
a broker would add operational weight to a single-VPS deployment. Resource buckets let the owner cap load on the shared
Collective GPU nodes (inkling ≤ 1) without code changes.

**Consequences.** Throughput is bounded by Postgres, which is ample for hundreds of items a day. Exactly-once external
calls are impossible; idempotency keys include the model and prompt version so unchanged inputs are never re-run.
