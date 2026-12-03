# Chinese AI News

A self-hostable, English-first window into Chinese-language writing about AI and technology: independent engineers'
blogs, lab announcements, developer communities and journalism. Each item is translated in full, gets a machine-written
TL;DR, and both are checked segment by segment against the original by a second model. Pages say who translated and who
checked each piece and when (provenance), and readers can learn Mandarin terms inline through dotted underlines.

What you will find here is finished work only. **An item is published once its full text has been translated segment by
segment, that translation has passed an independent second-model review, and the summary has passed its own review**
(ADR 0005). Link-only and summary-only cards are not published, and an item still in progress simply isn't on the
page. Sources are used only when their terms allow a full translation (`rights_mode: full`, basis `owner_accepted`);
a source whose terms forbid republication or derivative works is not used at all. Every item links back prominently
to its original. See [ADR 0005](docs/adr/0005-full-translation-publishing.md). The trade the owner accepted is throughput: each story costs a chunked
translation plus two reviews, so fewer items reach the page and the queue finishes what it starts first
(`[stage_priority]`).

| Doc | What it's for |
| --- | --- |
| [Product spec](chinese-ai-news-product-spec.md) | Canonical requirements (IDs like ING-02, AC-20) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Implementation contract: layout, schema, queue, API types |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Operating it: deploy, sources, failures, takedowns, backups |
| [docs/FEEDS.md](docs/FEEDS.md) | Public Atom/RSS feeds: URLs, contents, caching |
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | Requirement → code → test traceability |
| [docs/DECISIONS.md](docs/DECISIONS.md), [docs/adr/](docs/adr/) | Decisions and their rationale |
| [AGENTS.md](AGENTS.md), [.agents/skills/](.agents/skills/) | Instructions and skills for coding agents |

## Stack

- `web/`: Vite + React 19 + TypeScript single-page app (pnpm). Design tokens in `web/src/styles/tokens.css`.
- `server/`: Python 3.14 uv project, package `cain`, with two processes: `cain api` (FastAPI, also serves the built SPA)
  and `cain worker` (scheduler + staged pipeline on a Postgres job queue).
- PostgreSQL 18. Models: the LLM Collective only (`david-birks/qwen3-8-flash-next`, `david-birks/inkling-2-mini`).

## Quick start (Docker Compose)

```sh
git clone https://github.com/dbirks/chinese-ai-news.git && cd chinese-ai-news
cp .env.example .env          # set CAIN_LLM_API_KEY (or CAIN_LLM_PROVIDER=fake for an offline demo) and CAIN_ADMIN_TOKEN
docker compose up --build     # db → migrate (cain bootstrap) → api + worker
open http://127.0.0.1:8080    # admin at /admin (sign in with CAIN_ADMIN_TOKEN)
```

The worker polls the enabled sources in `server/config/sources.yaml` on their cadences (hourly for news and labs,
4–6 hours for blogs) and items flow through the pipeline in a few minutes each. A quiet site on first start is expected:
nothing is invented to fill it.

## Local development

Prerequisites: uv, pnpm, Docker (for Postgres).

Enable the pre-push secret check once per clone: `git config core.hooksPath .githooks`. It runs gitleaks over
the commits being pushed, refuses `.env`/key files, and checks any private patterns you list in the gitignored
`.githooks/denylist.local`.

```sh
docker run -d --name cain-pg -e POSTGRES_USER=cain -e POSTGRES_PASSWORD=cain -e POSTGRES_DB=cain \
  -p 127.0.0.1:55433:5432 postgres:18
cd server
uv sync
uv run cain bootstrap               # migrations + source registry + glossary seed (idempotent)
uv run cain api --port 8000 &       # API on :8000
uv run cain worker                  # pipeline (set CAIN_LLM_API_KEY, or CAIN_LLM_PROVIDER=fake)
cd ../web && pnpm install && pnpm dev   # SPA on :5173, proxies /api to :8000
```

`VITE_FIXTURES=1 pnpm dev` runs the web app on obviously synthetic fixture data without a backend.

## Tests

```sh
cd server && uv run pytest -q          # unit + acceptance (AC-01..AC-29), fake models, local fixture sites; needs cain-pg
cd server && uv run ruff check .
cd web && pnpm exec tsc -b && pnpm exec vitest run
cd e2e && pnpm install && pnpm exec playwright test   # browser e2e, a11y and screenshots against the real stack
```

Tests never call the internet or a real model. CI (`.github/workflows/ci.yml`) runs them and publishes
`ghcr.io/dbirks/chinese-ai-news:main` on green main builds.

## Configuration

- Secrets and URLs: environment variables `CAIN_*` (see `.env.example` and `server/src/cain/config.py`).
- Behaviour: `server/config/pipeline.toml`, re-read live by the worker. It sets the model per role, concurrency per
  model, the publication policy (full translations only, D-038; `[publication]`
  `require_summary`, `max_chars`), daily/monthly token budgets, queue order, cadences, retention windows, ranking and
  trend weights. See the `tune-pipeline` skill.
- Sources: `server/config/sources.yaml`. See the `add-source` skill.
- Prompts: `server/src/cain/prompts/<stage>.vN.md`, versioned; bump N to change one.

## Deployment

Production runs at https://chinese-ai.news on the owner's Kubernetes cluster through Flux (manifests live in a separate
infrastructure repo). Green builds of `main` roll out automatically via Flux image automation. See [docs/RUNBOOK.md](docs/RUNBOOK.md) and the `deploy-home-k8s` skill.

## License

Apache License 2.0 — see [LICENSE](LICENSE). Fonts keep their own licences (see `web/public/fonts/`).
