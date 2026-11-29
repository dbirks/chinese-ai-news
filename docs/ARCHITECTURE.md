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
    cli.py                  `cain` ops CLI (typer); every command supports --json
  migrations/NNNN_*.sql     plain SQL, applied by `cain db migrate`
  config/pipeline.toml      tunables;  config/sources.yaml  source registry seed;  config/glossary.yaml seed terms
  tests/                    pytest; conftest creates a throwaway DB per session; fixtures in /fixtures
web/                        Vite + React + TS SPA (pnpm). src/{styles,components,pages,api,lib}
e2e/                        Playwright specs (AC-xx), run against compose or dev servers
fixtures/                   synthetic/owned articles, feeds, HTML pages (UTF-8). Never real copyrighted bodies.
deploy/                     Dockerfiles; k8s manifests live in ~/dev/home-k8s
```

Processes: `cain api` (uvicorn, port 8000), `cain worker` (dispatcher + N worker threads, one process), Postgres. The web build is static files served by the API container at `/` (SPA fallback) in production; in dev Vite proxies `/api` to the API.

## 2. Conventions

- IDs: `cain.ids.new_id(prefix)`; prefixes: src (sources use readable slugs instead), art, rev, run, sum, trn, rvw, ent, gls, ann, pub, clu, trs, cor.
- Time: timestamptz UTC; API emits ISO-8601 with `Z`. Unknown is `null`, never "now".
- All public responses are built from `publication_snapshots.public_doc` (allowlisted projection, API-01). Public endpoints never read article_revisions/source_segments directly.
- Untrusted text (feeds, pages, model output) is never rendered as HTML. Segments are plain text + `kind`. The web renders text nodes only.
- Error classes: `transient` (retry with backoff), `permanent` (no retry; dead), `budget` (pause, retry later), `rights` (never retry).
- Logging: structured JSON lines via `logging` (`cain.log.get(name)`); include job_id/run_id; never log secrets or full article bodies.

## 3. Data model

See `server/migrations/0001_init.sql` (commented). Key state machine on `articles.status` (PIPE-04):

```
discovered → extracted → screened → enriching → eligible → published
                   ↘ skipped (irrelevant/spam/over cap)     ↘ review_required (gate held)
any → failed (stage exhausted) | blocked (rights) | withdrawn (editor/rights) ; published → superseded (new snapshot)
```
Legal transitions are enforced by `cain.pipeline.state.transition(article_id, to, reason)`.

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
fail(job_id, worker, error: str, error_class: str) -> None
    # transient: re-queue with run_after = now + backoff(attempts) (exp base 30s, cap 1h, ±20% jitter) until max_attempts → dead
    # permanent|rights: dead immediately. budget: state=queued, run_after=now+15min, attempts not counted.
heartbeat(job_id, worker, lease_s) -> bool       # extend lease; False if lease lost
reap_expired() -> int                             # running + lease expired → queued (attempt outcome lease_expired)
stats() -> dict                                   # counts by kind/state, oldest queued age
```
Idempotency keys: `f"{kind}:{article_or_source_id}:{revision_id or ''}:{config_hash}"` — config_hash = short hash of the role's model id + prompt version, so unchanged inputs are never reprocessed (PIPE-02) while a prompt bump legitimately re-runs.

### Resource buckets
`model:flash`, `model:inkling` (limits from `[concurrency]`), `host:<hostname>` (limit `per_host`), `fetch` (limit `fetch_total`). A stage that calls a model sets `resource = "model:" + role_alias`.

### Stages (job kinds) — each handler is `def handle(job: Job) -> dict` in `cain/pipeline/<kind>.py`
| kind | input payload | does | enqueues next |
|---|---|---|---|
| `poll_source` | {source_id} | conditional GET via adapter; record source_polls; upsert articles (dedupe on canonical URL + fingerprint) | `extract` per new article |
| `extract` | {article_id} | fetch page (if rights allow storage), trafilatura → segments, revision (content_hash dedupe), near-dup simhash | `screen` |
| `screen` | {article_id, revision_id} | cheap model classify + score (forms, section, topics, relevance, spam, dimensions) | `summarize` if score ≥ enrich_min_screen and under cap, else status skipped |
| `summarize` | {revision_id} | StructuredSummary (§5) with segment evidence | `review_summary` |
| `review_summary` | {summary_id} | independent review → review_versions | `translate` (if rights excerpt/full) else `annotate` |
| `translate` | {revision_id} | segment-aligned translation in bounded chunks | `review_translation` |
| `review_translation` | {translation_id} | fidelity review, findings; bounded revision loop | `annotate` |
| `annotate` | {revision_id} | entity mentions + glossary candidates → validated annotation_occurrences | `publish` |
| `publish` | {article_id} | gate (§7) → atomic publication snapshot | — |
| `trends` | {} | cluster + score + synthesis → trend snapshot (hourly) | — |
| `featured_word` | {day} | pick daily word | — |
| `reconcile` | {} | stalled leases, stale artifacts, withdrawn-in-index checks (daily) | — |

The dispatcher (`cain.jobs.scheduler.tick()`, every `dispatch_interval_s`) enqueues `poll_source` for due sources (`next_due_at <= now`, enabled, not in backoff) with key `poll_source:<id>:<due slot>`, plus `trends`/`featured_word`/`reconcile` on their cadences, and calls `reap_expired()`.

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

## 6. Annotations
Offsets are **Unicode code points** (Python `str` indices; JS must use `Array.from(text)` not UTF-16 indices) into the exact text of the target segment (`artifact_type`/`artifact_id`/`segment_id`). `surface_hash = sha256(surface)`. A builder validates `text[start:end] == surface` before insert; the publisher re-validates against the snapshot text and drops invalid ones (ANN-02).

## 7. Publication gate and public document
`publish.gate.evaluate(article_id) -> GateDecision{mode, reason, summary_id, translation_id, hold: bool}`:
1. Rights: mode ≤ `article_revisions.rights_mode`; `link_only` if no passing summary; `blocked/withdrawn` → no publish.
2. Summary shown only if its latest review `result in (passed, passed_minor)`, independent or disclosed.
3. Translation shown only if mode ∈ {excerpt, full}, translation `complete` (or scope=excerpt), review passed (minor allowed per config) and reviewed version == displayed version (VER-06).
4. Annotations only those valid for the exact displayed text.
`publish.snapshot.publish(article_id)` builds `public_doc` (shape = `ArticleView` below) inside one transaction, inserts a snapshot, flips `articles.current_snapshot_id`, marks the previous snapshot superseded. Withdrawal sets `withdrawn_at` and nulls `current_snapshot_id` (AC-21).

## 8. Public HTTP API (`/api`, JSON, no auth)
Types are pydantic models in `cain/api/schemas.py`; the web mirrors them in `web/src/api/types.ts` (generated: `pnpm gen:api` from `/api/openapi.json`).

```ts
type Mode = 'link_only' | 'summary_only' | 'excerpt' | 'full'
type SectionKey = 'models_research' | 'voices' | 'open_source' | 'industry_society'
interface SourceRef { id: string; name: string; name_zh: string | null; source_type: string; homepage: string }
interface StoryCard {
  id: string; title_en: string; title_zh: string | null; source: SourceRef; author: string | null
  forms: string[]; section: SectionKey | null; topics: string[]
  published_at: string | null; discovered_at: string; is_archival: boolean
  teaser: string[]            // first 1–3 TL;DR bullets (empty for link_only)
  mode: Mode; original_url: string; why_selected: string | null; score: number | null
  dither_seed: number         // deterministic per article, for the dither art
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
- `GET /api/home` → HomeResponse
- `GET /api/latest?cursor&form&topic&source&section` → Page<StoryCard> (ordered by coalesce(published_at, discovered_at) desc; both times shown)
- `GET /api/ranked?…` same filters, ranked; `GET /api/voices?…` (forms ∋ opinion|interview or section=voices)
- `GET /api/articles/{id}` → ArticleView (404 if not published; 410 with `{withdrawn:true}` if withdrawn)
- `GET /api/trends?window=72` → TrendBlock; `GET /api/trends/{id}`
- `GET /api/glossary?q&category&cursor` → Page<GlossaryEntry>; `GET /api/glossary/{id}` (follows redirect, includes `related_articles`); `GET /api/featured-word`
- `GET /api/sources` → {sources:[SourceRef & {topics, rights_mode, region, affiliation, last_success_at, status}], methodology_md}
- `GET /api/people/{entity_id}` → EntityCard & {articles: StoryCard[]}
- `GET /api/search?q&cursor` → Page<StoryCard & {snippet}> (+ `glossary` hits) — only over snapshot search_text
- `POST /api/corrections` {target_type,target_id,target_version?,segment_id?,category,message,contact?} → 202; rate limit 5/hour per client hash
- `GET /api/health` → {ok, db, last_poll_at, last_trend_at, queue}

Admin (`/api/admin/*`): `POST /api/admin/login {token}` sets an HttpOnly SameSite=Strict session cookie; all other admin routes require it plus header `X-CSRF: 1` on writes. Routes: sources (list/create/update/enable/disable/poll-now), articles (list by status, detail with revisions/segments/runs/reviews/translations), review queue (approve/hold/reject with reason), rights change, reprocess (stage), withdraw, pins/suppress, trends (merge/split/pin/rumor), glossary CRUD + feature word, corrections (list/resolve), jobs (stats/list/retry/cancel), budget (today/usage).

## 9. Web
- Routes: `/` home · `/latest` · `/voices` · `/a/:id` article · `/trending` · `/glossary` · `/glossary/:id` · `/saved` · `/sources` · `/people/:id` · `/search` · `/admin/*`.
- Styling: plain CSS. `src/styles/tokens.css` defines every colour/font/spacing token; components use CSS modules (`Component.module.css`) and tokens only — no raw hex outside tokens.css. Fonts: Source Serif 4 + IBM Plex Sans/Mono, self-hosted via @fontsource (owner decision 2026-11-28; the A/B switcher was removed).
- Data: `src/api/client.ts` (`getHome()`, `getLatest(params)`, …) returning typed results; `src/api/fixtures/*.json` for component dev/tests.
- Saved vocabulary: `src/lib/vocab.ts` — localStorage key `cain.vocab.v1` `{version:1, entries:{[glossaryId]: {saved_at, sense_id?, article_id?}}}`; graceful when storage throws; emits a `cain:vocab` window event so all views stay in sync (SAVE-01..05).
- Breakpoints: `--bp-md: 700px`, `--bp-lg: 1100px` (see PLAN §2 mobile rules). Touch targets ≥ 44px.
- Test ids: `data-testid` on every interactive element and major region (listed in each page brief).

## 10. Ports (dev)
API 8000, Vite 5173, Postgres 55433 (docker `cain-pg`). Workers in parallel use their own ports from their brief and their own test database (conftest creates one per session).
