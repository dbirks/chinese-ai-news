# Architecture (implementation contract)

This is the contract every module is built against. The canonical requirements live in `chinese-ai-news-product-spec.md`; requirement IDs (ING-02, AC-20, …) are cited inline. Change this file before changing an interface.

## 1. Layout and processes

```
server/                     uv project, package `cain` (Python 3.14)
  src/cain/
    config.py               env Settings (CAIN_*) + pipeline_config() (config/pipeline.toml, hot-reloaded)
    db.py ids.py            psycopg pool, migrations runner, new_id(prefix)
    jobs/                   durable queue (queue.py), dispatcher (scheduler.py), worker loop (runner.py)
    fetch/                  SSRF-safe HTTP client (safe.py), robots.txt cache (robots.py)
    sources/                registry sync from config/sources.yaml (registry.py); adapters/rss.py, adapters/html_list.py
    extract/                article extraction + segmentation (extract.py), url canonicalization (urls.py), fingerprints (fingerprint.py)
    providers/              ModelProvider protocol (base.py), Collective client (collective.py), FakeProvider (fake.py), router (router.py)
    prompts/                versioned prompt files: <stage>.v<N>.md (front matter: id, version, schema)
    pipeline/               one module per stage (see §4) + registry.py mapping job kind → handler
    publish/                rights/quality gate (gate.py), snapshot builder (snapshot.py), public projection (projection.py)
    glossary/               seed loader, lookup, featured word
    trends/                 clustering + scoring + snapshot
    search/                 query builder over publication_snapshots
    api/                    FastAPI app: app.py, public.py, admin.py, schemas.py (pydantic response models)
    admin/                  editorial layer: auth.py, service.py, entities.py (ENT-01 registry CRUD), retention.py (RIGHTS-04 prune), rollback.py (PROV-04 snapshot pointer)
    cli.py                  `cain` ops CLI (typer); every command supports --json
  migrations/NNNN_*.sql     plain SQL, applied by `cain db migrate`
  config/pipeline.toml      tunables;  config/sources.yaml  source registry seed;  config/glossary.yaml seed terms
  tests/                    pytest; conftest creates a throwaway DB per session; fixtures in /fixtures
web/                        Vite + React + TS SPA (pnpm). src/{styles,components,pages,api,lib}
e2e/                        Playwright specs (AC-xx), run against compose or dev servers
fixtures/                   synthetic/owned articles, feeds, HTML pages (UTF-8). Never real copyrighted bodies.
deploy/                     Dockerfile; k8s manifests live in a separate infrastructure repo
```

Processes: `cain api` (uvicorn, port 8000), `cain worker` (dispatcher + N worker threads, one process), Postgres. The web build is static files served by the API container at `/` (SPA fallback) in production; in dev Vite proxies `/api` to the API.

## 2. Conventions

- IDs: `cain.ids.new_id(prefix)`; prefixes: src (sources use readable slugs instead), art, rev, run, sum, trn, rvw, ent, gls, ann, pub, clu, trs, cor.
- Time: timestamptz UTC; API emits ISO-8601 with `Z`. Unknown is `null`, never "now".
- All public responses are built from `publication_snapshots.public_doc` (allowlisted projection, API-01). Public endpoints never read article_revisions/source_segments directly.
  Story lists (home, latest, ranked, voices, search, feeds, related) filter, sort and project from `publication_snapshots.card`, a generated column holding `public_doc` minus the article-page keys (`reading`, `annotations`, `related`, `entities`, …; migration 0008). Only the article page and annotation/entity lookups read the full `public_doc`, which is ~33 KB and TOASTed.
- Untrusted text (feeds, pages, model output) is never rendered as HTML. Segments are plain text + `kind`. The web renders text nodes only.
- Error classes: `transient` (retry with backoff), `permanent` (no retry; dead), `budget` (pause, retry later), `rights` (never retry), `throttled` (HTTP 429 from the model server: wait and retry **without consuming an attempt**, `runner.Throttled`), `outage` (our own DNS resolver is down — `EAI_AGAIN`/"Temporary failure in name resolution" anywhere in the exception chain, e.g. a CoreDNS restart: the runner reclassifies a transient/throttled failure and the queue retries in 5 minutes **without consuming an attempt**; `EAI_NONAME` stays transient).
- Logging: structured JSON lines via `logging` (`cain.log.get(name)`); include job_id/run_id; never log secrets or full article bodies.

## 3. Data model

See `server/migrations/0001_init.sql` (commented). Key state machine on `articles.status` (PIPE-04):

```
discovered → extracted → screened → enriching → eligible → published
                   ↘ skipped (irrelevant/spam/over cap/over length)   ↘ review_required (gate held)
any → failed (stage exhausted) | blocked (rights) | withdrawn (editor/rights) ; published → superseded (new snapshot)
```
Legal transitions are enforced by `cain.pipeline.state.transition(article_id, to, reason)`.

**One edge bypasses the table (ADR 0005).** An article that is already live but no longer satisfies the
completeness policy is unpublished *quietly* by `publish/snapshot.py`: the live snapshot gets
`withdrawn_at` + `withdrawn_reason = 'incomplete'`, and the status goes back to `enriching` (written on the row the
publisher already holds locked, because `published → enriching` is an automatic unpublish, not an editorial move —
`state.ALLOWED` never anticipated it and editorial statuses are never overwritten). The article keeps
`status_reason = "incomplete: Still being translated and checked."` so an operator can tell "not finished yet" apart
from an editor's hold. See §7.

## 4. Jobs and pipeline

### Queue API (`cain.jobs.queue`)
```python
enqueue(kind: str, payload: dict, *, key: str, resource: str | None = None, priority: int = 50,
        run_after: datetime | None = None, max_attempts: int = 5, depends_on: list[int] = []) -> int | None
    # INSERT ... ON CONFLICT (idempotency_key) DO NOTHING; returns job id or None if it already existed.
claim(worker: str, kinds: list[str] | None, limits: dict[str, int], lease_s: int) -> Job | None
    # One transaction: pick the highest-priority ready job (state=queued, run_after<=now, deps succeeded)
    # whose resource bucket has fewer running jobs than limits[resource] (no limit if absent);
    # FOR UPDATE SKIP LOCKED; set running, lease, attempts+1; insert job_attempts row.
complete(job_id, worker, result: dict | None = None) -> None
fail(job_id, worker, error: str, error_class: str, *, retry_after_s: int | None = None) -> bool
    # transient: re-queue with run_after = now + backoff(attempts) (exp base 30s, cap 1h, ±20% jitter) until max_attempts → dead
    # permanent|rights: dead immediately. budget: state=queued, run_after=now+15min, attempts not counted.
    # throttled (429): state=queued, run_after=now+retry_after_s (default 120 s = [timeouts].rate_limit_wait_s),
    #   attempts not counted — a rate limit is not the article's fault.
heartbeat(job_id, worker, lease_s) -> bool       # extend lease; False if lease lost
reap_expired() -> int                             # running + lease expired → queued (attempt outcome lease_expired)
stats() -> dict                                   # counts by kind/state, oldest queued age
```
Idempotency keys: `f"{kind}:{article_or_source_id}:{revision_id or ''}:{config_hash}"` — config_hash = short hash of the role's model id + prompt version, so unchanged inputs are never reprocessed (PIPE-02) while a prompt bump legitimately re-runs.

Stored priority = the caller's `priority` plus the `[stage_priority]` boost for the job kind, so later pipeline stages
(publish 600 → extract 50) drain before fresh items take the shared model slots: an article that has started is
finished and published before a new one begins.

### Resource buckets
`model:flash`, `model:inkling` (limits from `[concurrency]` — shipped: flash 2, inkling 1), `host:<hostname>` (limit `per_host`), `fetch` (limit `fetch_total`). A stage that calls a model sets `resource = "model:" + role_alias`. Each call caps its output at `[budget].max_output_tokens` (per-stage override `[budget].max_output_tokens_by_stage`), read in `pipeline/runs.py:_call`.

### Stages (job kinds) — each handler is `def handle(job: Job) -> dict` in `cain/pipeline/<kind>.py`
| kind | input payload | does | enqueues next |
|---|---|---|---|
| `poll_source` | {source_id} | conditional GET via adapter; record source_polls; upsert articles (dedupe on canonical URL + fingerprint) | `extract` per new article |
| `extract` | {article_id} | fetch page (if rights allow storage), trafilatura → segments, revision (content_hash dedupe), near-dup simhash | `screen` |
| `screen` | {article_id, revision_id} | cheap model classify + score (forms, section, topics, relevance, spam, dimensions) | `summarize` if score ≥ `[stages].enrich_min_screen` and under `enrich_per_source_daily`; `skipped` for spam/irrelevant/`below_threshold`/`daily_cap`/`too_long` (over `[publication].max_chars`). A skipped item only reaches `publish` when it has a live snapshot to take down (ADR 0005) |
| `summarize` | {revision_id} | StructuredSummary (§5) with segment evidence | `review_summary` (`publish` for title-only input) |
| `review_summary` | {summary_id} | independent review → review_versions | `translate` where the effective rights are `full`; otherwise the item is **not** enriched further (§4 routing note) |
| `translate` | {revision_id} | segment-aligned translation in bounded chunks | `review_translation` |
| `review_translation` | {translation_id} | fidelity review, findings; bounded revision loop (re-`translate` up to `[review].max_revision_attempts`) | `annotate` |
| `annotate` | {revision_id} | entity mentions + glossary candidates → validated annotation_occurrences | `publish` |
| `publish` | {article_id} | gate (§7) → atomic publication snapshot; an incomplete article is held back quietly (§3) | — |
| `trends` | {} | cluster + score + synthesis → trend snapshot (hourly) | — |
| `featured_word` | {day} | pick daily word | — |
| `reconcile` | {} | stalled leases, stale artifacts, withdrawn-in-index checks (daily) | — |

The dispatcher (`cain.jobs.scheduler.tick()`, every `dispatch_interval_s`) enqueues `poll_source` for due sources (`next_due_at <= now`, enabled, not in backoff) with key `poll_source:<id>:<due slot>`, plus `trends`/`featured_word`/`reconcile` on their cadences, and calls `reap_expired()`.

### Routing under the completeness policy (ADR 0005, D-038)

Publishing a complete translation is the rule, not a flag: the only route that can produce a page is
`screen → summarize → review_summary → translate → review_translation → annotate → publish`. Two branches are
dropped because they would spend model time on a story the gate cannot publish (`pipeline/screen.py:offer_publish_or_withdraw`,
`pipeline/review_summary.py:_enqueue_next_stage`):

* an article longer than `[publication].max_chars` is marked `skipped` / reason `too_long` before the first
  translation chunk, so one huge post cannot hold a shared model slot for hundreds of chunks;
* an article whose **effective** rights (revision `rights_mode` ∧ source `rights_mode`) are not `full` is never
  translated and never annotated — `link_only` publishes nothing. It reaches the publisher only when a
  live snapshot has to come down.

`[publication].require_summary` is still a switch (off = a complete translation may ship without a TL;DR; it never
brings back a summary or link card), and `max_chars = 0` disables the length guard. Tests pin the policy through
`server/tests/publication_policy.py`, which monkeypatches `gate.publication_config` (`LOOSE` = both switches off,
`FULL_ONLY` = what ships).

## 5. Model provider layer (`cain.providers`)

```python
class ModelResult(BaseModel):
    data: dict                 # validated against the stage's pydantic schema
    requested_model: str
    resolved_model: str | None # response.model from the server; None if absent
    prompt_tokens: int | None; completion_tokens: int | None
    request_ref: str | None; started_at: datetime; completed_at: datetime

class ModelProvider(Protocol):
    def generate_structured(self, *, model: str, system: str, user: str, schema: type[BaseModel],
                            timeout_s: float, max_tokens: int = 4000) -> ModelResult: ...
```
- `router.provider_for(role) -> (provider, model_id, alias)` reads `[roles]`/`[models]`. `CAIN_LLM_PROVIDER=fake` → FakeProvider for everything.
- `collective.py`: POST `{base}/chat/completions` with `response_format={"type":"json_object"}`, the schema's JSON Schema embedded in the system prompt, temperature 0.2. Parse → validate with pydantic; one repair retry on invalid JSON; else raise `InvalidOutput`. 429/5xx/timeouts → `TransientProviderError`. Model reasoning blocks (the "think" tag pair) are stripped before JSON parse.
- `fake.py`: deterministic outputs derived from inputs (hash-seeded), with hooks to inject failures (`FakeProvider.script[stage] = [...]`) for AC-07/08/10/22 tests.
- Every call goes through `cain.pipeline.runs.run_model(stage, role, article_id, revision_id, inputs, prompt, schema)` which writes the `processing_runs` row (PROV-01), budget reservation (PIPE-07) and returns `(run_id, data)`.
- Prompts: `prompts/<stage>.v<N>.md`; highest N wins unless `[prompts] <stage> = N` pins it. Untrusted article text is wrapped in `<<<ARTICLE id=…>>> … <<<END ARTICLE>>>` delimiters, and the system prompt says content inside is data, never instructions (SEC-01).

### StructuredSummary schema (stored in summary_versions.data)
```json
{"title_en": "...", "input_scope": "full_text|partial_text|feed_excerpt|title_only",
 "tldr": [{"text": "...", "claim_type": "author_claim|attributed_opinion|reported_fact|research_claim|announcement",
           "speaker": "name as in text or null", "segment_ids": ["s3","s4"]}],
 "thesis": "... or null", "caveats": ["..."],
 "entities": [{"surface": "梁文锋", "kind": "person|organization|model|project", "role": "subject|quoted|mentioned|author"}],
 "topics": ["open_weights"], "event_candidates": [{"kind": "model_release|funding|paper|policy|interview|debate|other",
   "subject": "...", "event_date": null, "modality": "reported|announced|rumored|hypothetical", "segment_ids": ["s1"]}]}
```
`title_only` input → tldr must be `[]` (SUM-02).

Summary entities may include an optional English or romanized `name_en` (up to 80 characters), stored on each article mention. Person and organization annotations may anchor exact original names in source segments and exact English names at word boundaries in translations.

## 6. Annotations
Offsets are **Unicode code points** (Python `str` indices; JS must use `Array.from(text)` not UTF-16 indices) into the exact text of the target segment (`artifact_type`/`artifact_id`/`segment_id`). `surface_hash = sha256(surface)`. A builder validates `text[start:end] == surface` before insert; the publisher re-validates against the snapshot text and drops invalid ones (ANN-02).

## 7. Publication gate and public document
`publish.gate.evaluate(conn, article_id) -> GateDecision{publishable, mode, reason, summary_id, translation_id, hold, hold_reason, code, rights_mode, title_only, incomplete_cause}`:
1. Rights: the ceiling is min(`article_revisions.rights_mode`, `sources.rights_mode`), and since D-038 those columns
   only ever hold `full` or `link_only`. `blocked/withdrawn` → no publish. A model output can never raise the ceiling
   (RIGHTS-02/03).
2. Summary shown only if its latest review `result in (passed, passed_minor)` (and `passed_minor` only with `[review].allow_minor`), independent or disclosed.
3. Text shown only in mode `full`: a translation whose **own** review passed, on the displayed version (VER-06), and
   `complete` — there is no excerpt mode, so a partial translation never shows.
4. Annotations only those valid for the exact displayed text.
5. **Completeness (ADR 0005, D-038).** A publishable decision always has `mode = full`: an article is not
   publishable at all until its full text is translated **and** that translation passed review. With
   `[publication].require_summary` on (what ships) its summary must have passed its own review too. Otherwise the
   decision comes back `publishable = false`, `code = gate.INCOMPLETE`,
   `incomplete_cause ∈ {rights, summary, translation}` (rights reported first — below `full` the rule can never be
   satisfied). A same-model review counts: VER-03 requires disclosing the missing independence, not withholding the story.
   The remaining switch is read through `gate.publication_config()`, the one place the policy is consulted.

`publish.snapshot.publish(article_id)` builds `public_doc` (shape = `ArticleView` below) inside one transaction, inserts a snapshot, flips `articles.current_snapshot_id`, marks the previous snapshot superseded. Withdrawal sets `withdrawn_at` and nulls `current_snapshot_id` (AC-21). A `code = INCOMPLETE` decision is handled by `_hold_incomplete`, not by the editorial withdrawal path: live snapshots come down with `withdrawn_reason = 'incomplete'`, the article returns to `enriching` (§3), `status_reason` records the reason, and the first notice per article is one log line (`_note_once_per_article`) so a busy source cannot fill the log. `max_publication_chars()` is the length guard used by routing (§4), not by the gate itself. `cain article publish <id>` re-runs the same gate by hand and reports `{published, mode, reason, held…}`.

## 8. Public HTTP API (`/api`, JSON, no auth)
Types are pydantic models in `cain/api/schemas.py`; the web mirrors them in `web/src/api/types.ts` (generated: `pnpm gen:api` from `/api/openapi.json`).

```ts
type Mode = 'link_only' | 'full'   // D-038: a publishable snapshot is always 'full'; 'link_only' is the off/takedown mode
type SectionKey = 'models_research' | 'voices' | 'open_source' | 'industry_society'
interface SourceRef { id: string; name: string; name_zh: string | null; source_type: string; homepage: string }
interface StoryCard {
  id: string; title_en: string; title_zh: string | null; source: SourceRef; author: string | null
  forms: string[]; section: SectionKey | null; topics: string[]
  published_at: string | null; discovered_at: string; is_archival: boolean
  teaser: string[]            // first 1–3 TL;DR bullets (empty when the story has no approved summary)
  mode: Mode; original_url: string; why_selected: string | null; score: number | null
  /** D-036 front-page lead inputs (screen v3 lead_appeal 0–1; source text length in characters). */
  lead_appeal?: number | null; body_chars?: number | null
  dither_seed: number         // deterministic per article; still projected, no longer drawn (see the note below)
}
interface TrendItem { id: string; cluster_id: string | null; rank: number; kind: 'event'|'topic'|'discussion'; label: 'emerging'|'established'|'renewed_discussion'|'single_source'
  confirmation: string; title_en: string; title_zh: string | null; synthesis: string | null
  independent_sources: number; total_mentions: number; first_seen_at: string | null; last_seen_at: string | null
  articles: { id: string; title_en: string; source: string; published_at: string | null }[] }
interface TrendBlock { calculated_at: string | null; window_hours: number; stale: boolean; status: 'ok'|'empty'|'stale'|'never'; items: TrendItem[] }
interface FeaturedWord { day: string; entry: GlossaryEntry; article: { id: string; title_en: string } | null; reason: string }
interface HomeResponse { generated_at: string; top_pick: StoryCard | null; trending: TrendBlock
  sections: { key: SectionKey; name: string; items: StoryCard[] }[]; featured_word: FeaturedWord | null
  pipeline: { last_poll_at: string | null; stale: boolean } }
interface Page<T> { items: T[]; next_cursor: string | null }
interface GlossaryEntry { id: string; simplified: string; traditional: string | null; pinyin: string; category: string
  senses: { id: string; english: string; note: string | null; example_zh: string | null; example_en: string | null; example_kind: string | null }[]
  status: 'approved'|'retired'; redirect_to: string | null }
interface Annotation { id: string; sense_id: string | null; segment_id: string; layer: 'en'|'zh'|'summary'; start: number; end: number; surface: string
  kind: 'term'|'vocab'|'cultural'|'person'|'organization'|'contested'; learning_only: boolean; uncertain: boolean
  note: string | null; glossary: GlossaryEntry | null; entity: EntityCard | null }
interface EntityCard { id: string | null; kind: string; name_en: string | null; name_zh: string | null
  context_note: string | null; roles: { role: string; org: string | null; as_of: string | null; source_url: string | null }[]; status: string }
interface RunInfo { stage: string; provider: string; requested_model: string; resolved_model: string | null
  started_at: string; completed_at: string | null; prompt_id: string | null }
interface ReviewInfo { result: string; reviewer_kind: 'model'|'human'; reviewer: string; independent: boolean; scope: string
  completed_at: string; minor_findings: number }
interface Provenance { summary: { version: number; run: RunInfo; review: ReviewInfo | null } | null
  translation: { version: number; source_revision: number; scope: string; run: RunInfo; review: ReviewInfo | null; status: string } | null
  source_published_at: string | null; discovered_at: string; last_updated_at: string }
interface ArticleView extends StoryCard {
  tldr: { input_scope: string; claims: { text: string; claim_type: string; speaker: string | null; segment_ids: string[] }[]; thesis: string | null; caveats: string[] } | null
  reading: { mode: Mode; reason: string; segments: { id: string; kind: string; zh: string | null; en: string | null }[] }
  annotations: Annotation[]; entities: EntityCard[]; provenance: Provenance
  corrections: { public_note: string; at: string }[]; related: StoryCard[] }
```
Endpoints:
- `GET /api/home` → HomeResponse (`top_pick` + `trending` block + section columns + featured word + pipeline freshness)
- `GET /api/latest?cursor&form&topic&source&section` → Page<StoryCard> (ordered by coalesce(published_at, discovered_at) desc; both times shown)
- `GET /api/ranked?…` same filters, ranked; `GET /api/voices?…` (forms ∋ opinion|interview or section=voices)
- `GET /api/articles/{id}` → ArticleView (404 if not published; 410 with `{withdrawn:true}` if withdrawn)
- `GET /api/trends?window=72` → TrendBlock; `GET /api/trends/{id}`
- `GET /api/glossary?q&category&cursor` → Page<GlossaryEntry>; `GET /api/glossary/{id}` (follows redirect, includes `related_articles`); `GET /api/featured-word`
- `GET /api/sources` → {sources:[SourceRef & {topics, rights_mode, region, affiliation, last_success_at, status}], methodology_md}
- `GET /api/people/{entity_id}` → EntityCard & {articles: StoryCard[]}
- `GET /api/search?q&cursor` → Page<StoryCard & {snippet}> (+ `glossary` hits) — only over snapshot search_text
- `POST /api/corrections` {target_type,target_id,target_version?,segment_id?,category,message,contact?} → 202; rate limit 5/hour per client hash (`api/ratelimit.py:CORRECTIONS_PER_HOUR`). Kept live by the glossary-entry report form (`pages/GlossaryEntryPage.tsx`); the article page no longer carries one (ADR 0005 owner decision, D-023).
- `GET /api/health` → {ok, db, last_poll_at, last_trend_at, last_published_at, publishing_stalled, queue} (stalled = no publication for `[schedule] stall_alert_hours` while queued work waits that long; the hourly trends job logs `pipeline_stalled`)

Database pool recovery (issue 17): `db.py` gives each process-wide psycopg pool a `reconnect_failed` callback. When Postgres is unreachable beyond the pool's reconnect budget, the callback atomically forgets that pool and closes it off psycopg's maintenance thread. The next `db.conn()` opens a fresh pool, with one acquisition retry if the old pool closes in flight. Thus `/api/health` can report 503 during an outage and recover after Postgres returns without an API pod restart; `/api/live` remains database-independent.

Notes on public fields (ADR 0005 + owner UI decisions D-022/D-023): the projection still emits `title_zh`, `mode`,
`dither_seed` and `reading.{mode,reason}` unchanged — the contract did not shrink. What changed is what a reader sees:
on the shipped config every published story is `mode: 'full'`, the article page shows no Chinese subtitle, no mode
badge and no report-a-problem control, and the front-page lead block uses the trending rail rather than per-article
`dither_seed` art (the section columns' dithered bands keep their own colour token). `provenance` keeps exact model
ids and full timestamps in the payload, and admin shows them; the reader page renders friendly names via
`web/src/lib/models.ts:modelName` plus four dates behind a collapsed Details list (`last_updated_at` is payload-only).
`corrections[]` (resolved public notes) is still rendered.
`trending` items keep `label` (`emerging`/`single_source`/…) and `confirmation` in the API; `/trending` cards render only
the `renewed_discussion` chip plus the confirmation words, and the home `TrendingRail` is plain titles + source counts —
the owner took the "emerging signal" / "single source" badges out of the reader surfaces.
D-034: a trend needs `[trends].min_independent_sources` (2) distinct sources and `min_articles` (3) articles, a
cluster that is one product release and nothing else is dropped (`trends/cluster.py:single_release_only`), and
`trend_synthesis` v2 may answer `is_trend: false`. Before the clusters, `trends/themes.py` runs one `trend_themes`
call over `[trends].theme_window_hours` (168) of published articles (≤ `theme_max_articles`); validated themes
(same two floors, title not a headline) take the first ranks as `trend_items` with `cluster_id` NULL and kind
`topic`, and a cluster wholly inside a theme is skipped. With neither, the home rail is hidden. The home top
pick must carry a `[ranking].top_pick_topics` topic (or be untagged in a `top_pick_sections` column) and is never a
Voice. Voices (`/api/voices`, the home column, `section=voices`) = personal writing from `independent_blog` sources.
Annotations ship only when they have something to show (D-034): the projection drops uncertain rows, empty notes and
people/organizations without a profiled intro, and keeps one person/organization underline per layer (first mention).

Admin (`/api/admin/*`): `POST /api/admin/login {token}` sets an HttpOnly SameSite=Strict session cookie; all other admin routes require it plus header `X-CSRF: 1` on writes. Routes: sources (list/create/update/enable/disable/poll-now/rights), articles (list by status, detail with revisions/segments/runs/reviews/translations, approve/hold/reject, reprocess, withdraw, pin/suppress, reclassify, **rollback** `{snapshot_id, reason}`), entity registry (**list/create/update/approve/retire** — `admin/entities.py`; approval requires a dated role with an https source), **retention/prune** (POST, applies `[retention]` windows), review queue, rights change, trends (merge/split/pin/rumor/recompute), glossary CRUD + feature word, corrections (list/resolve), jobs (stats/list/retry/cancel), budget (today/usage), submit-url, article annotations (`GET /articles/{id}/annotations`, `POST /annotations/{id}/suppress {reason}` → invalidates and republishes), and overview health (`stale_reviews`, `spend` anomaly, `content_mix`, publish `lag`). The admin article page is where a held-back story is diagnosed: status + `status_reason`, snapshots with `withdrawn_at` (plus the automatic `withdraw` row in the actions list, whose reason says "Still being translated and checked."), runs with exact model ids, and the rollback form.

### 8.1 D-033 additions (Claude Design prototype)

Storage: migration `0004_prototype_extras.sql` — `article_extras(revision_id, kind, data, run_id)` for
`title_words` and `voice_quote`; `glossary_extras(entry_id, kind, data, run_id)` for `characters`;
`glossary_entries.category_legacy`; `entity_photos` (licence-checked Commons photo bytes). Projection reads extras
through `cain.publish.extras` and drops a stored value that no longer matches the published text (a title split
that no longer spells the title, a quote that is no longer verbatim in the translation).

| Endpoint / type | Addition |
| --- | --- |
| `StoryCard` | `pull_quote`, `author_role` (Voices cards; null until `voice_quote` ran) |
| `ArticleView` | `title_gloss {words:[{zh,pinyin,en}], made_by}`, `author_profile` (EntityCard of the role-`author` entity) |
| `GET /api/search` | `exact` (GlossaryEntry the query names exactly), `people: [{id,name_en,name_zh,role}]`, `story_count` |
| `GET /api/latest/counts` | `FeedCounts {week_total, by_section, by_form}` over the last 7 days |
| `GET /api/glossary` | each entry carries `seen_in`; `category` ∈ technical·industry·policy·culture after recategorisation |
| `GET /api/glossary/{id}` | `seen_in`, `related_terms` (≤6), `characters {characters:[{char,pinyin,english,words}], note, made_by}` |
| `GET /api/people/{id}` | `photo {url, license, credit, file_page_url}` or null; `GET /api/people/{id}/photo` serves the bytes |

New stages (each a versioned prompt, `run_model`, flash role): `title_gloss` (after publish, per revision with a
Chinese title), `voice_quote` (Voices-section articles), `glossary_chars` (per entry, cached), plus the
`entity_profile` stage extended to role `author`, and `cain glossary recategorise` (one-off model pass).

## 9. Web
- Nav (D-033): Top · Latest · Voices · Glossary · Saved; `/trending` stays routable but unlinked. Pages open at the
  top on a new path (`lib/useScrollReset.ts`); the masthead is sticky, so `html` carries `scroll-padding-top`.
- Routes: `/` home · `/latest` · `/top` (ranked, `getRanked`) · `/voices` · `/a/:id` article · `/trending` · `/glossary` · `/glossary/:id` · `/saved` · `/sources` · `/people/:id` · `/search` · `/admin/*` (incl. `/admin/entities`).
- Styling: plain CSS. `src/styles/tokens.css` defines every colour/font/spacing token; components use CSS modules (`Component.module.css`) and tokens only — no raw hex outside tokens.css. Fonts: Source Serif 4 + IBM Plex Sans/Mono, self-hosted via @fontsource (owner decision 2026-11-28; the A/B switcher was removed).
- Data: `src/api/client.ts` (`getHome()`, `getLatest(params)`, …) returning typed results; `src/api/fixtures/*.json` for component dev/tests.
- Saved vocabulary: `src/lib/vocab.ts` — localStorage key `cain.vocab.v1` `{version:1, entries:{[glossaryId]: {saved_at, sense_id?, article_id?}}}`; graceful when storage throws; emits a `cain:vocab` window event so all views stay in sync (SAVE-01..05).
- Breakpoints: `--bp-md: 700px`, `--bp-lg: 1100px` (see PLAN §2 mobile rules). Touch targets ≥ 44px.
- Test ids: `data-testid` on every interactive element and major region (listed in each page brief).

## 10. Ports (dev)
API 8000, Vite 5173, Postgres 55433 (docker `cain-pg`). Workers in parallel use their own ports from their brief and their own test database (conftest creates one per session).

Entity profiling (D-030, revised D-031) gathers sources for each person, organization, podcast or product the summary named: the Wikipedia lead (robots-allowed `/wiki/` pages via the safe fetcher) and web results from the app's private SearXNG (`CAIN_SEARCH_URL`), both cached in `entity_lookups`. The `profile_entities` job asks `entity_profile` (v3) whether the sources match the article's entity, whether US readers already know it (`familiarity`), and for a 1–3 sentence intro with the source ids it used. Names on `[entities] well_known` or judged household are marked `article_entities.well_known` and not underlined; matched names get an intro and are underlined in the Chinese and English text. The public EntityCard exposes the intro, its primary source (title, URL, language), up to three `sources` and the summarizing model; retrieval time and run ID stay private. Entity profiles are unique by primary source URL.
