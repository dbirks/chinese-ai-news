# Build plan (DRAFT for owner review, 2026-11-28)

Status: proposal. Nothing here is built yet. Decisions marked **[ASK]** need the owner's answer before work starts.

## 1. What I looked at

- Repo `main` (7 commits): the spec, AGENTS.md, IMPLEMENTATION/SOURCES/DESIGN/DECISIONS docs. No code.
- Claude Design project "Home Concepts" (rounds 1–10, 45 concepts). Rendered 10d, 7b and 6b locally.
- **10d "Column paper"** is the base:
  - Masthead: "Chinese AI News" in Source Serif 4 (700, 30px), nav Top / Latest / Stories / Glossary, with the word of the day on the right (Noto Serif SC 18px, then pinyin).
  - Top pick: three columns (title 36px serif | 3 red bullets | 300px dithered colour band).
  - Four section columns, each capped by a 34px dithered colour band with the section name in a boxed label. Each column lists 3 items: serif title 16.5px, first TL;DR bullet in Plex Sans 13.5px, then source · age in Plex Mono 11.5px.
  - Paper `#fbf9f4`, ink `#1a1715`, accent `#8a1c2b`, rule `#ddd5ca`, muted `#6b635a`.
- Things worth borrowing: 6b's mono meta line (`form / source / age`), its Latest rail with times and its compact Trending list. 7b's coloured section underlines in the nav.

## 2. Gaps between 10d and the spec (my proposed fixes)

| Gap | Proposal |
| --- | --- |
| No trending block. TREND-01 requires one near the top | A thin **Trending** strip between the top pick and the columns. Up to 4 items laid out like 6b's trending list, each with a kind label (event / topic / debate / emerging signal) and "N independent sources · updated HH:MM". When nothing qualifies, it shows an honest empty or stale line. |
| Opinions/Voices must be prominent (OPN-01) | One of the four columns is **Voices**. |
| The dithered "photo" area | Use a deterministic dither pattern generated from the article ID in the section colour. No source photos for now because of image rights. Real photo dithering (10e) comes later. |
| Mobile | ≥1100px: 10d as drawn. 700–1100px: top pick becomes 2 columns with a short dither band, and section columns go 2×2. <700px: nav becomes a scrolling tab row, the word of the day becomes a slim bar under the masthead, the top pick stacks (kicker, title, bullets, 24px dither strip), Trending turns into a horizontal swipe row, and columns stack with the dither band as the divider. Touch targets ≥44px. |
| Fonts undecided | All fonts come from CSS tokens, with two complete pairs: **A** Source Serif 4 + IBM Plex Sans/Mono (10d) and **B** Literata + Public Sans + Plex Mono (10a). A `?type=a\|b` query and a footer toggle let you compare them live. Fonts are self-hosted via @fontsource, so there are no Google Fonts calls (PRIV-01). Noto Serif/Sans SC are subset. |

## 3. Stack (records an ADR that supersedes D-006's Next.js proposal)

- **Frontend**: Vite + TypeScript + React 19 + React Router, plain CSS with tokens (CSS modules), no UI kit. Types are generated from the backend OpenAPI schema (`openapi-typescript`), so the API contract is enforced at compile time. pnpm, with Node pinned via `devEngines`.
- **Backend: Python (recommended) [ASK]**. The Chinese text tooling the spec needs (feedparser, trafilatura, jieba, pypinyin, opencc) is native to Python. Go would mean re-implementing or shelling out for it. Layout: one `uv` project, `server/`, with two entry points sharing one package:
  - `api`: FastAPI with pydantic projections (API-01 allowlists).
  - `worker`: scheduler and stage runners.
- **DB**: PostgreSQL 18 in Docker.
  - The job queue is a hand-rolled `jobs` table (idempotency key, lease, attempts, backoff, `FOR UPDATE SKIP LOCKED`). The spec's PIPE-01..03 map onto it directly, and it is small enough to test exhaustively.
  - Search uses `pg_trgm` plus jieba-segmented tsvector columns (SEARCH-01).
  - Migrations are plain numbered SQL files with a tiny runner.
- **LLM providers**: an OpenAI-compatible provider interface with separate translator, verifier, summarizer, summary-reviewer and annotator roles. Each role is configured independently, and every call records the requested and resolved model ID, timestamps, prompt hash and usage. CI and all tests use a deterministic fake provider.
- **Ops**: `compose.yaml` runs postgres, api, worker and web. Local only, no deployment yet.
- **Tests**: pytest, vitest, Playwright e2e (`pnpx @playwright/cli` for visual checks), and screenshots at 390, 768 and 1280 widths on every UI change.

## 4. Repository layout (the contract workers build against)

```
docs/ARCHITECTURE.md   schema, API shapes, state machine, component list, ports  ← I write this first
docs/adr/              0001-stack.md, 0002-queue.md, 0003-rights-default.md …
docs/REQUIREMENTS.md   requirement-ID → code/test traceability matrix
server/                uv project: cain/{db,jobs,sources,fetch,extract,pipeline,providers,api,publish,search,glossary,trends}
server/migrations/     0001_init.sql …
server/tests/          pytest, fixture-driven
fixtures/              synthetic zh-Hans/zh-Hant articles (negation, sarcasm, code, 推理 senses, 内卷/996, same-name people…)
web/                   Vite app: src/{tokens,components,pages,api}
e2e/                   Playwright specs mapped to AC-xx
compose.yaml, .env.example, Makefile/justfile
```

## 5. Public pages, in build order

1. **Home (10d)**: top pick, trending strip, four columns (proposed: Models & Research · Voices · Open Source & Engineering · Industry & Society **[ASK]**), word of the day.
2. **Latest**: reverse-chronological list in the 6b rail style that shows both "published" and "found" times (ING-05).
3. **Article**:
   - English and Chinese titles, mono meta line, original link, labelled TL;DR, and a reading-mode badge (link-only / summary-only / excerpt / full).
   - A body with dotted-underline annotation triggers that open a popover on desktop and a bottom sheet on mobile.
   - A Mandarin highlights toggle, a pinyin toggle, a provenance panel and a correction-report form.
4. **Voices**, **Trending** (with evidence), **Glossary**, **Saved words** (local, with a review/reveal mode), **Sources** (directory and methodology), **People** (minimal), **Search**.
5. **Admin** (minimal, behind auth):
   - Sources CRUD and health.
   - Pipeline and job inspector.
   - Review queue with side-by-side segments.
   - Rights decisions, budget, trend merge/split, and featured-word override.

## 6. Pipeline (spec §10), vertical slice first

poll (ETag/Last-Modified, SSRF-safe fetcher) → normalize/dedupe (canonical URL plus fingerprint) → rights decision → extract revision + segments → classify/screen (cheap) → TL;DR + structured summary → **independent** summary review → [translation → **independent** fidelity review, only where rights allow] → entity/glossary candidates → annotations (validated offsets) → publication gate → atomic `PublicationSnapshot` → hourly trend snapshot, plus a daily featured word.

Rights default: **summary-only/link-only** for every live source (RIGHTS-02). The full bilingual mode is exercised only with owned or synthetic fixtures until you approve specific sources.

## 7. Orchestration

- **Me**: contracts (ARCHITECTURE.md, migration 0001, the OpenAPI skeleton, design tokens, `_rules.md`), slicing, briefs, review, visual checks, commits and pushes to `main`.
- **pi (qwen3-8-flash-next)**: 4–6 workers, the main labour pool. Kept busy first.
- **pi (inkling-2-mini)**: exactly 1 worker (shared node rule).
- **agy gemini-4-hydrogen-high**: 2–3 workers for source feasibility research (feeds, terms, robots), a11y audits, and tasks pi failed twice.
- **codex gpt-6.1-terra**: 1–2 workers for verify passes (security and rights leakage tests, AC-xx reviews) and hard bugs.
- Throttling: start with 6 concurrent workers and raise to 8 if there are no 429s. Back off on 429s or 502s.
- **Machine limit**: 15 GB RAM and 8 cores. Each worker gets its own port block (`51xx` api, `52xx` vite, its own Postgres database in one shared container) so tests don't collide. No more than 2 Playwright runs at a time.
- Every brief owns a disjoint set of files, and shared index files are pre-created by me. Workers never touch git.

### Waves

| Wave | Work (one line = one worker brief) |
| --- | --- |
| **0 (me)** | ADRs, ARCHITECTURE.md, migration 0001 (sources, articles, revisions, segments, runs, jobs, snapshots, glossary…), repo skeleton, compose, tokens.css from 10d, `_rules.md`, pi-orch init and shims |
| **1** | (a) job queue + leases + tests (AC-23) · (b) SSRF-safe fetcher + RSS/Atom adapter + conditional GET (AC-01/02/22) · (c) web shell: masthead, nav, responsive grid, font-pair toggle · (d) home components: TopPick, TrendingStrip, SectionColumn+DitherBand, StoryItem, WordOfDay (fixture JSON) · (e) synthetic fixture corpus + fake provider · (f) provider interface + structured-output validation + ProcessingRun provenance · (agy) feasibility check of ~10 candidate feeds → docs/SOURCES report |
| **2** | extract/segment + dedupe/fingerprints · classify/screen + ranking rubric · TL;DR + summary review · publication gate + snapshots + API projections (AC-20) · public API endpoints (home/latest/article/voices/sources) · Latest + Article (summary mode) + Voices pages · (codex) rights-leak verify |
| **3** | translation + fidelity review + version graph (AC-06/07/08) · bilingual reading view + provenance panel · glossary model + seed terms + featured word · annotation builder + offset validation (AC-14) · ContextCard popover/sheet + a11y (AC-13) · Saved words + review mode (AC-18) · Mandarin highlights/pinyin toggles (AC-17) |
| **4** | trend clustering + scoring + snapshot (AC-11/12) · Trending page + home strip wiring · search (zh/en/pinyin, AC-27) · admin: auth, sources, jobs, review queue, rights, budget (AC-24/26) · corrections flow (AC-25) |
| **5** | acceptance pass AC-01..29, a11y audit (agy), security tests (codex), mobile screenshot review, compose clean-install + backup/restore doc (AC-28), operator runbook, requirement traceability |

After each wave I'll push to `main` and send you a short report with home-page screenshots at desktop and phone widths.

## 8. Owner answers (2026-11-28)

- Backend: **Python, a uv project** (`uv init --package`, uv-managed deps/lockfile, `uv run` everywhere).
- App models: **only** `david-birks/qwen3-8-flash-next` and `david-birks/inkling-2-mini` via the LLM Collective (OpenAI-compatible). **No Claude API anywhere.** Different model per author/reviewer role where possible (e.g. flash-next translates and inkling reviews, or the reverse), with honest disclosure.
- Content: a mix of real public RSS/Atom feeds **and** permitted HTML scraping adapters where feeds don't cover a source (robots/terms respected, polite rate limits, no paywall/auth bypass).
- Concurrency: ~3 dev workers at once in orchestration. The app pipeline runs 1–2 concurrent model calls. Inkling stays ≤1 concurrent call overall.
- Pipeline: a queued, staged pipeline whose concurrency, cadence, prompts and model-per-role can be adjusted gradually through config. No code changes needed.
- "Agentic": the repo is built to be maintained by agents. That means AGENTS.md, project skills, a JSON-emitting ops CLI, versioned prompt files, declarative source adapters, and fixture-based tests an agent can run.
- Fonts: Source Serif 4 + IBM Plex Sans/Mono, final (2026-11-28); the Literata/Public Sans switcher was removed.
- Columns: Models & Research · Voices · Open Source & Engineering · Industry & Society (approved).
- Scope: complete working P0 product, deployed to home k8s (Flux, `~/dev/home-k8s`) with a Tailscale ingress address.
