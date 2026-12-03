# Instructions for coding agents

## Orientation

- Canonical requirements: `chinese-ai-news-product-spec.md` (requirement IDs like ING-02, VER-04, AC-20).
- Implementation contract: `docs/ARCHITECTURE.md` (layout, schema, queue, model layer, API types). Change it before
  changing an interface. Decisions: `docs/DECISIONS.md` and `docs/adr/`.
- Traceability: `docs/REQUIREMENTS.md` maps requirement IDs to code and tests; keep it current when you change behaviour.
- Operating: `docs/RUNBOOK.md`. Sources: `server/config/sources.yaml` (each entry carries its terms notes).

## Skills (in `.agents/skills/`, also linked as `.claude/skills`)

| Skill | Use it to |
| --- | --- |
| `add-source` | add or repair a source (feed or HTML list), verify it, enable it |
| `tune-pipeline` | change model per role, concurrency, budgets, cadence, ranking, prompt versions without code |
| `operate-pipeline` | inspect queue/sources/budget, retry, reprocess, withdraw, change rights |
| `deploy-home-k8s` | release, roll back, rotate secrets, scale the worker on the production cluster |

When you work out something non-obvious, add or improve a skill (frontmatter `name` must match the folder).

## Commands

```sh
cd server && uv run pytest -q          # needs Postgres on 127.0.0.1:55433 (see README); never touches the network
cd server && uv run ruff check .
cd web && pnpm exec tsc -b && pnpm exec vitest run
uv run cain <group> <command> --json   # ops CLI: sources, articles, article, jobs, budget, trends, glossary, config
```

## Rules

- Tooling: uv for Python (never pip), pnpm/pnpx for JS (never npm/npx). Pin versions you add.
- Models: only `david-birks/*` Collective models via `cain.providers` (flash-next authors, `qwen3-8-27b` reviews,
  inkling-2-mini; owner D-035). No other provider.
  Concurrency (owner, 2026-12-02): flash-next 8, qwen3-8-27b 6; inkling-2-mini is not used for now. Author and reviewer roles should differ where capacity allows; a same-model review
  is a fresh call and counts as a review (owner D-035), so readers see no "self-checked" label (the API keeps `independent`).
- Every model call goes through `cain.pipeline.runs.run_model` (provenance, budget). Prompts are versioned files in
  `server/src/cain/prompts/`; never edit a released version in place — add vN+1.
- Fetched content and model output are untrusted data: delimit in prompts, validate with the schemas in
  `cain/pipeline/schemas.py`, render as plain text only (no `dangerouslySetInnerHTML`, no raw HTML).
- Public responses come only from `publication_snapshots.public_doc` through the allowlisted pydantic models. Never
  read revisions/segments in public endpoints. Rights are enforced in `cain/publish/gate.py`; rights modes are `full`
  or `link_only` (D-038) and a new source is `link_only` until its terms are checked.
- All fetching goes through `cain.fetch.safe` (SSRF-safe) and respects robots.txt; no paywall/login/anti-bot bypass.
- Tests use the fake provider and local fixture servers. Fixture content must be obviously synthetic.
- Never commit secrets, real article bodies, `.env`, or credentials. Use `kubectl … --dry-run=client -o yaml | sops
  encrypt` for cluster secrets (the infrastructure repo is public). The pre-push hook (`.githooks/pre-push`,
  enabled with `git config core.hooksPath .githooks`) runs gitleaks; never bypass it with `--no-verify`.
- Visual design: Claude Design concept 10d ("Column paper", see `design/`) with the D-032 masthead and home
  top; Latin fonts are Source Serif 4 + IBM Plex only, Chinese is KingHwa OldSong (regular weight only, never bold).
  Use tokens from `web/src/styles/tokens.css`; check phone (390px) and desktop (1280px) with Playwright screenshots.
- Commit focused changes with explicit paths; keep `main` green (CI deploys green `main` automatically).

## Definition of done

Requirements covered are listed in `docs/REQUIREMENTS.md`, tests added and passing, docs and skills updated, failure and
empty states honest (no fake content presented as real), and nothing fabricated about models, sources or verification.
