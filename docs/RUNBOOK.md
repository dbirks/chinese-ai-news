# Operator runbook

All commands accept `--json`. Locally run them from `server/` with `uv run cain …`. In the cluster:

```sh
K="kubectl --context <context> -n <namespace>"   # cluster values: deploy-home-k8s skill
$K exec deploy/chinese-ai-news-worker -- cain jobs stats --json
```

## Health at a glance

- `GET /api/health` → db status, last successful poll, last trend run, queue counts.
- `GET /api/live` → liveness only (no database or DNS): the kubelet's liveness probe uses it, so a DNS or database
  blip takes the API out of rotation (readiness on `/api/health`) instead of restarting it (D-036).
- Postgres restart: readiness can stay 503 until the pool's reconnect budget expires. The API then logs
  `database pool exhausted reconnect attempts; replacing it on next use`; the next connection opens a fresh pool and
  `/api/health` can recover without restarting the API pod. `/api/live` remains independent of Postgres.
- `/admin` → Overview: queue by state, budget, source health, articles by status, publish lag (24 h p50/p90 against the
  two-hour aim, with the source's own delay reported separately), open corrections, recent dead jobs.
- `cain jobs stats --json`: look at `oldest_queued_s` and dead counts.
- Backlog alarm (D-035): `backlogged` in `/api/health`, an amber banner on the admin Overview, a `pipeline_backlogged`
  warning in the worker log (hourly) and a `backlog` block in `cain jobs stats` once any summarize/review/translate/
  annotate/publish job has waited longer than `[schedule].backlog_alert_hours` (3). Usual causes: a reviewer slot
  count too low for the volume (`[concurrency]`), a model outage, or the daily budget.

The public site stays readable during outages; it shows the stale state honestly ("Sources haven't been checked
since…", trending "stale · last updated…"). A *quiet* site is not necessarily an outage: under ADR 0005 an item is
published only when its translation and both reviews are finished — see "Why isn't my article showing?".

## Deploy and roll back

- **Deploy:** push to `main`. CI tests, builds and pushes `ghcr.io/dbirks/chinese-ai-news:main`. Flux image automation in
  the infrastructure repo rewrites the image digest marker in the app manifest and rolls both Deployments within
  about 10 minutes. The `bootstrap` init container runs migrations, source sync and glossary seed (all idempotent).
- **Roll back:** in the infrastructure repo, set the image line to the previous `main@sha256:…` digest (from `git log`). Temporarily
  delete the `$imagepolicy` comment, or suspend the automation with
  `flux suspend image update chinese-ai-news -n <flux namespace>`, then commit and push.
- **Pause the pipeline:** scale `chinese-ai-news-worker` to `replicas: 0` in git. The API keeps serving the last
  snapshots.

## Failed source

1. `cain sources list --json`: check `consecutive_errors`, `last_error`, `backoff_until`.
2. Transient (429/5xx/timeouts) backs off automatically, honouring Retry-After. Access denied (401/403/451) or robots
   disallow are never retried: the source backs off for 24h.
3. Run `cain sources check <id> --json`, a dry run that writes nothing. Fix the feed URL or selectors in
   `config/sources.yaml` (see the `add-source` skill), then run `cain sources sync` and `cain sources poll <id>`.
4. If the site's terms changed, run `cain sources disable <id> --reason "…"` and record why in its `terms_notes` in `server/config/sources.yaml`.

## Model provider outage or overload (LLM Collective)

- Model jobs fail as transient and retry with backoff. Ingestion keeps running, and nothing unreviewed is published.
- To reduce load, lower `[concurrency]` in `config/pipeline.toml` (picked up live). Inkling must stay ≤ 1.
- If one model is down, map its roles to the other model in `[roles]`. Reviews then show as "same model — not an
  independent check" until it is switched back.

### 429 from the Collective

A 429 is not treated as a failed attempt. `pipeline/runs.py` raises `Throttled` with
`wait = max([timeouts].rate_limit_wait_s, the server's Retry-After)`, and `jobs/queue.py` re-queues the job at
`now + wait` **decrementing `attempts` back** — a rate limit costs the article nothing. With the shipped
`rate_limit_wait_s = 120` the job is simply later in the queue two minutes on; the attempt row records
`outcome = 'failed'` and the run records `outcome = 'rate_limited'`.

```sh
cd server && uv run cain jobs list --kind translate --json | head   # state queued, error_class "throttled", attempts unchanged
```

If 429s are constant, lower `[concurrency] "model:flash"` (2 → 1) rather than raising the wait; the wait protects the
article, the concurrency protects the shared GPU node. Never switch to an unapproved model to dodge a limit.

## Why isn't my article showing?

Since ADR 0005 and D-038 an item is publishable only when its **full text is translated, that translation passed
review, and its summary passed its own review** — plus the source's rights are `full`. Anything else is *not* on the
site; there is no summary card, excerpt or link card to fall back to.

1. `/admin` → Articles, or `uv run cain articles list --status enriching --json` / `--status skipped`. The status line
   carries the reason: `status_reason = "incomplete: Still being translated and checked."` means the gate is holding it;
   `reason = too_long` means the article was never going to be translated (see below).
2. `uv run cain articles show <id> --json` (or the admin article page) shows which of the two is missing: a
   `pending_review` / `issues` summary or translation, a translation with `complete: false`, or no translation at all. If
   the story was live and came back down, the snapshots array has a row with `withdrawn_at` set and `current_snapshot_id`
   is null — and `actions` carries the automatic `withdraw` entry whose reason reads "Still being translated and
   checked."
3. `uv run cain article publish <id> --json` re-runs the gate by hand and answers in words — `{published, mode, reason,
   held | withdrawn, incomplete_cause}`. `incomplete_cause: rights` means the source's `rights_mode` is `link_only`, so
   no amount of processing will publish it (see the `add-source` skill for the D-038 rule).
4. `uv run cain article reprocess <id> --stage translate` (or `summarize`) re-queues the missing stage with a manual
   idempotency key.

Throughput guard: an article whose stored text exceeds `[publication].max_chars` (shipped: 20 000) is marked
`skipped` / `too_long` *before* translation, so one huge post cannot hold a shared model slot for hundreds of chunks.
Raising the number is a real trade — 0 disables the guard and lets long articles queue hundreds of chunks.

The accepted consequence of ADR 0005 is low throughput: `[stages].enrich_per_source_daily` (20; 8 until 2026-12-01, when it held back ~150 stories a week from busy outlets) × enabled sources is the
daily ceiling of stories that can even *start* this route, and the queue drains later-stage jobs first
(`[stage_priority]`), so started articles finish before new ones begin.

## Budget reached

Enrichment jobs pause (they stay queued with error class `budget`, attempt not consumed), while polling continues.
There are two ceilings in `[budget]`, both checked against committed usage plus in-flight reservations
(`pipeline/runs.py:_reserve`): `daily_tokens` over today, and `monthly_tokens` over the current UTC calendar
month — a month that is already spent pauses enrichment even on a fresh day. Cost is recorded as tokens only (ADR 0003).

```sh
cd server
uv run cain budget --json     # daily usage by stage and model from the ledger
uv run cain jobs list --json  # last_error: "BudgetPaused: model token budget reached before <stage> (<model>)"
```

Telling the two apart: the job's `last_error` and the Overview budget card name the *daily* limit, so check today's
`tokens_used` against `[budget].daily_tokens` first — a fresh day that is still pausing means the month is spent. The
exact sentence (`monthly token budget reached (<used> used + <reserve> reserved > <monthly>)`) is written to the
`budget_paused` run row's `diagnostics` and to the worker's `budget_paused` log line (with `used`, `daily`, `monthly`);
`cain articles show` does not print diagnostics, so read it from the log or the row.

Raise the number, or wait for the next UTC day / month. Never switch to an unapproved model to save tokens, and never
lower a verification standard to stay inside a budget.

## Rights takedown / withdrawal

- **One article:** `cain article withdraw <id> --reason "…"` (or the admin article page → Withdraw). The article is
  removed from the API, search, feeds, trends evidence and related lists immediately. The URL returns 410.
- **A whole source:** admin → Sources → open a source → *Change rights ceiling* (`POST /api/admin/sources/<id>/rights`,
  reason required; an upgrade needs a `rights_basis` other than `unknown`). Since D-038 the only lowering move is
  `full → link_only`, which withdraws every published article under the source; trends recompute. Editing `rights_mode` in `config/sources.yaml` +
  `cain sources sync` also moves the ceiling (it is not a health column), but that path waits for the daily `reconcile`
  sweep to revalidate the affected snapshots — the admin action does it on the spot. There is no `sources rights` CLI
  command: the CLI reads the registry (`cain sources list/show`) and writes only via `sync/enable/disable/poll/add`.
- **D-038 (rights modes):** the site publishes full translations only. Every live source runs `rights_mode: full` on
  the basis `owner_accepted` (the owner reviewed its terms); a newly registered source starts at `link_only` and
  publishes nothing until then. A source whose terms forbid republication or derivatives is not used: lower it to
  `link_only` and disable it — its published stories come down, and a `link_only` source's pages are not even fetched
  (there is no summary or excerpt fallback). Migration `0007_full_only.sql` mapped every existing
  `summary_only`/`excerpt` row to `link_only`.
- Every action is audited in `editorial_actions`. Clients that already downloaded content cannot be recalled.

## Rolling a story back to an earlier version (PROV-04)

Publication is append-only: every snapshot stays in the table and the article points at one of them. When the newest
version is the wrong one, point back at an earlier **still-eligible** version — history is never edited.

```sh
cd server
uv run cain articles show <id> --json            # the snapshots array: id, mode, published, withdrawn
uv run cain article rollback <id> <snapshot_id> --reason "the first summary was accurate" --json
```

or admin → Articles → the article → *Publication snapshots* → Roll back (reason required). The rollback re-runs the
gate's own rules before it moves the pointer: the snapshot's mode must still fit under the *current* rights ceiling
(min of its revision's decision and the source's live one), and the summary/translation it displays must still be
approved — a version that was lawful to publish in October is refused once the source drops to `link_only`, and so is
any snapshot published as a `summary_only`/`excerpt` card before D-038. It refuses
the current snapshot (409), refuses a snapshot that was itself withdrawn, and refuses a **withdrawn article** —
`state.ALLOWED` allows `withdrawn → eligible`, but no restore action exists in `admin/service.py` yet, so that path is
still raw-SQL territory. The move is recorded in `editorial_actions` with the actor and the reason.

## Translation or summary correction

1. Reports arrive in admin → Corrections through `POST /api/corrections` (5 per hour per salted client hash, categories
   `mistranslation | wrong_name | missing_context | misleading_summary | wrong_trend | rights_concern | source_unavailable |
   other`). Since ADR 0005 the *article* page carries no report control (owner decision, D-023) — the live public form is
   the one on a glossary entry page (`/glossary/:id`), and reports also arrive from readers who found the endpoint. The
   API and the queue are unchanged; a `rights_concern` still deserves the same urgent look as any takedown.
2. Open the article in admin, compare segments side by side, then **Correct translation** (creates a new human-corrected
   version and a human review) or **Reprocess → summarize**. Under the full-translation rule the corrected
   version publishes only once it carries a passing review — `human_corrected` counts.
3. Resolve the correction with a public note if the change is material. The note shows at the top of the article body
   (`corrections[]` is still projected even though the report form is not).

## Backups and restore

Nightly at 03:30 UTC the `chinese-ai-news-backup` CronJob runs `cain backup dump`. It writes a portable gzip
file (one JSON header plus COPY data per table, no `pg_dump` version coupling) to a backup PVC and
keeps 14 days. Run one by hand:

```sh
K="kubectl --context <context> -n <namespace>"
$K create job --from=cronjob/chinese-ai-news-backup backup-manual-$(date +%s)
$K exec deploy/chinese-ai-news-worker -- cain backup dump /tmp/now.cainbak.gz --json   # ad hoc, inside a pod
```

Restore into a fresh, empty database (local or in-cluster). It applies migrations first and refuses to run against a
database that has data, or against a dump from a newer schema:

```sh
CAIN_DATABASE_URL=postgresql://cain:cain@127.0.0.1:55499/cain uv run cain backup restore cain-20261129T033000Z.cainbak.gz --json
```

Admin sessions are not included, so sign in again afterwards. AC-28 (fresh bootstrap, provider outage and
dump/restore round-trip) is automated in `server/tests/acceptance/test_ac28_deploy_outage_restore.py`.

Dumps contain fetched article text. Keep them private and don't copy them off the cluster without need.

## Retention pruning (RIGHTS-04)

Two windows in `[retention]` decide what stops being stored, applied by the daily `reconcile` sweep (every
`[schedule].reconcile_interval_s`) or on demand:

```sh
cd server
uv run cain retention prune --dry-run --json   # what would be cleared, nothing written
uv run cain retention prune --json
```

- `raw_text_days` (90): for revisions whose **own** rights decision was `link_only` (D-038) — text we were never
  allowed to republish — clears `source_segments.text` and sets `article_revisions.stored_text = false`, skipping
  anything in `review_required` (an editor may still need the text to decide). Ids, `text_hash` and `content_hash`
  survive on purpose, so "that summary ran on that text" stays checkable.
- `failed_artifact_days` (30): nulls `processing_runs.diagnostics` (raw model output and error text) on old failed runs.
  The run row keeps its model, prompt hash, outcome and token counts, so provenance does not change shape.

Revisions decided `full` are never touched — that is the text the site is showing. A window of
`0` disables that part; it is an operator kill-switch, not "delete everything". `POST /api/admin/retention/prune` does
the same thing from the UI (admin only, because it deletes). Pruning is always an explicit, inspectable step — nothing
on the write path deletes.

## Entity registry (ENT-01 / ADM-05)

The resolver only ever *reads* `entities`, and only `approved` profiles of the same kind resolve by exact name. Profiles
carry human-attached evidence, so they are written by editors, not by the pipeline:

```sh
cd server
uv run cain entities list --q 梁文锋 --json          # names + aliases; each row reports same_name collisions
uv run cain entities add --file entities.yaml --reason "seeded from the review sheet" --json
uv run cain entities approve <ent_id> --reason "checked the about page" --json
uv run cain entities retire <ent_id> --reason "duplicate of ent_other" --json
```

(`entities.yaml` is yours to write — `{entities: [{id, kind, name_zh, name_en, aliases, disambiguation,
profile: {roles: [{role, org, as_of, source_url}], why_relevant}}]}`; `kind` is one of
`person|organization|model|project|place`, and unknown fields are rejected rather than ignored.)

Rules worth knowing before you file a profile: `approved` is reachable **only** through `approve`, and only if every
`profile.roles` entry has an ISO `as_of` date and an https `source_url`; a profile with no sourced role cannot be
approved; two approved people may share a Chinese name (the resolver leaves such mentions unresolved rather than
merging them — that is AC-15, not a bug to fix by merging). `add` upserts by `id` when the row exists. `retire`d
profiles stop resolving against mentions. Do the same work in the UI at `/admin` → Entities. Every write needs a reason
and lands in `editorial_actions`.

## Key compromise

Rotate the Collective key in the Collective, re-create the app's SOPS-encrypted secret in the infrastructure repo with
`kubectl create secret … --dry-run=client -o yaml | sops encrypt …`, and push. Reloader restarts
the pods. Rotate `CAIN_ADMIN_TOKEN` the same way; existing admin sessions expire within 12h, or truncate `admin_sessions`.

## Suspicious feed or content

Fetched text is untrusted data. It is delimited in prompts, outputs are schema-validated, and publication is a
deterministic gate. If a source starts serving injection attempts or abusive content: disable it, withdraw affected
articles, and note it in its `terms_notes` in `server/config/sources.yaml`.
