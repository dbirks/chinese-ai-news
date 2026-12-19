---
name: operate-pipeline
description: Inspect and operate the running pipeline with the cain ops CLI - queue health, failed jobs, source health, budget, reprocessing, withdrawing an article, rights changes. Use when something looks stuck, stale, wrong or needs an editorial action.
---

# Operate the pipeline

Every command prints JSON with `--json`. Locally: `cd server && uv run cain …`. In the cluster:
`kubectl --context <context> exec deploy/chinese-ai-news-worker -- cain … --json`.

- Health: `cain jobs stats --json`, `curl -s <site>/api/health`.
- Postgres restart / persistent 503: after Postgres is reachable, allow the pool reconnect budget to expire. The API
  logs `database pool exhausted reconnect attempts; replacing it on next use`; the next `/api/health` probe should
  recover with `db: true`. Do not restart the API pod for this alone; if it persists, check DB connectivity and logs.
- Stuck/failed: `cain jobs list --state dead --json`, then `cain jobs retry <id>`. Leases expire on their own
  (`[schedule].lease_s`); the dispatcher reaps them.
- Sources: `cain sources list --json` (consecutive_errors, backoff_until, last_error), `cain sources poll <id>`,
  `cain sources disable <id> --reason "…"`.
- Budget: `cain budget --json`. If paused, wait for the next UTC day or raise `[budget].daily_tokens`.
- Article: `cain articles show <id> --json` (revisions, runs with exact model ids, reviews, snapshots),
  `cain article reprocess <id> --stage summarize`, `cain article withdraw <id> --reason "…"` (removes it from every public
  surface immediately).
- Rights change / takedown: admin UI → Sources → Rights (or `POST /api/admin/sources/<id>/rights`); since D-038 the
  only lowering move is `full → link_only`, which withdraws every published article under that source.
- Trends: `cain trends recompute`.

Rules: never edit the database by hand for normal operations; every editorial action needs a reason and is audited in
`editorial_actions`.

To give recently published articles name underlines and Wikipedia backgrounds (D-030), run `uv run cain entities backfill --days N --json`: it re-runs annotate (one flash call per article), which enqueues `profile_entities` and a republish. `CAIN_ENTITY_PROFILES=0` turns the Wikipedia lookups off. To redo every name's intro with the current prompt (D-031: web search + in-context check), add `--reprofile --tag <new>`; it drops those articles' automatic profiles and well-known marks first. D-033 model passes, each idempotent: `cain extras backfill --days N [--kind title_words|voice_quote]` (title word split, Voices pull quote), `cain glossary chars --missing --limit N` (character breakdowns), `cain glossary recategorise [--dry-run]` (one-off, old value kept in `category_legacy`), `cain entities photos --missing` (Commons photos; prints each decision, e.g. `license_or_thumb_rejected`, `no_infobox_image`). If intros stop appearing, check the `chinese-ai-news-search` pod and look for `web_search_unanswered` in the worker logs (engines throttled).

Model outages: when the Collective says a model is "not currently available", `[outage_fallback]` in pipeline.toml routes its calls to the other model (inkling → flash); the worker logs `model_outage_fallback` and reviews show as self-checked. Remove the line to wait instead.
