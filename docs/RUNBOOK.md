# Operator runbook

All commands accept `--json`. Locally run them from `server/` with `uv run cain …`. In the cluster:

```sh
K="kubectl --context admin@home -n default"
$K exec deploy/chinese-ai-news-worker -- cain jobs stats --json
```

## Health at a glance

- `GET /api/health` → db status, last successful poll, last trend run, queue counts.
- `/admin` → Overview: queue by state, budget, source health, articles by status, open corrections, recent dead jobs.
- `cain jobs stats --json`: look at `oldest_queued_s` and dead counts.

The public site stays readable during outages; it shows the stale state honestly ("Sources haven't been checked
since…", trending "stale · last updated…").

## Deploy and roll back

- **Deploy:** push to `main`. CI tests, builds and pushes `ghcr.io/dbirks/chinese-ai-news:main`. Flux image automation in
  home-k8s rewrites the digest marker in `apps/chinese-ai-news/chinese-ai-news.yaml` and rolls both Deployments within
  about 10 minutes. The `bootstrap` init container runs migrations, source sync and glossary seed (all idempotent).
- **Roll back:** in home-k8s, set the image line to the previous `main@sha256:…` digest (from `git log`). Temporarily
  delete the `$imagepolicy` comment, or suspend the automation with
  `flux suspend image update chinese-ai-news -n flux-system`, then commit and push.
- **Pause the pipeline:** scale `chinese-ai-news-worker` to `replicas: 0` in git. The API keeps serving the last
  snapshots.

## Failed source

1. `cain sources list --json`: check `consecutive_errors`, `last_error`, `backoff_until`.
2. Transient (429/5xx/timeouts) backs off automatically, honouring Retry-After. Access denied (401/403/451) or robots
   disallow are never retried: the source backs off for 24h.
3. Run `cain sources check <id> --json`, a dry run that writes nothing. Fix the feed URL or selectors in
   `config/sources.yaml` (see the `add-source` skill), then run `cain sources sync` and `cain sources poll <id>`.
4. If the site's terms changed, run `cain sources disable <id> --reason "…"` and record it in docs/SOURCES.md.

## Model provider outage or overload (LLM Collective)

- Model jobs fail as transient and retry with backoff. Ingestion keeps running, and nothing unreviewed is published.
- To reduce load, lower `[concurrency]` in `config/pipeline.toml` (picked up live). Inkling must stay ≤ 1.
- If one model is down, map its roles to the other model in `[roles]`. Reviews then show as "same model — not an
  independent check" until it is switched back.

## Budget reached

Enrichment jobs pause (they stay queued with error class `budget`), and polling continues. Overview shows the reason. Raise
`[budget].daily_tokens` or wait for the next UTC day. Never switch to an unapproved model to save tokens.

## Rights takedown / withdrawal

- **One article:** `cain article withdraw <id> --reason "…"` (or the admin article page → Withdraw). The article is
  removed from the API, search, feeds, trends evidence and related lists immediately. The URL returns 410.
- **A whole source:** admin → Sources → Rights, or `cain sources rights <id> link_only --reason "…"`. Every article from
  the source is republished in the lower mode or withdrawn. Trends recompute.
- Every action is audited in `editorial_actions`. Clients that already downloaded content cannot be recalled.

## Translation or summary correction

1. Reader reports arrive in admin → Corrections.
2. Open the article in admin, compare segments side by side, then **Correct translation** (creates a new human-corrected
   version and a human review) or **Reprocess → summarize**.
3. Resolve the correction with a public note if the change is material. The note shows on the article.

## Backups and restore

Postgres is the only state. Daily dump (run from a machine with cluster access):

```sh
$K exec deploy/chinese-ai-news-postgres -- pg_dump -U cain -Fc cain > cain-$(date +%F).dump
```

Restore into a fresh environment:

```sh
docker run -d --name cain-restore -e POSTGRES_USER=cain -e POSTGRES_PASSWORD=cain -e POSTGRES_DB=cain -p 127.0.0.1:55499:5432 postgres:18
docker cp cain-2026-11-28.dump cain-restore:/tmp/d.dump
docker exec cain-restore pg_restore -U cain -d cain --clean --if-exists /tmp/d.dump
CAIN_DATABASE_URL=postgresql://cain:cain@127.0.0.1:55499/cain uv run cain bootstrap --json   # applies newer migrations
```

Retention: dumps contain source text used for summaries. Keep them private and delete them after 30 days.

## Key compromise

Rotate the Collective key in the Collective, re-create `apps/chinese-ai-news/chinese-ai-news-secrets.enc.yaml` with
`kubectl create secret … --dry-run=client -o yaml | sops encrypt …` (see home-k8s AGENTS.md), and push. Reloader restarts
the pods. Rotate `CAIN_ADMIN_TOKEN` the same way; existing admin sessions expire within 12h, or truncate `admin_sessions`.

## Suspicious feed or content

Fetched text is untrusted data. It is delimited in prompts, outputs are schema-validated, and publication is a
deterministic gate. If a source starts serving injection attempts or abusive content: disable it, withdraw affected
articles, and note it in docs/SOURCES.md.
