# e2e — Playwright specs against the real stack

End-to-end coverage for the acceptance criteria that only show up when the API, the built SPA and a
browser are in the same room: **AC-13** (annotation cards by keyboard/tap), **AC-17** (vocabulary
toggle keeps your place), **AC-18** (save/review/unsave + blocked storage), **AC-20** (summary-only
rights never leak stored text) and **AC-29** (axe at phone and desktop width), plus the screenshot
record for design review.

## Run it

```sh
cd e2e
pnpm install
pnpm exec playwright install chromium
pnpm exec playwright test                  # everything (port 9700 only)
pnpm exec playwright test tests/vocab.spec.ts
```

Requirements: the `cain-pg` Postgres container (127.0.0.1:55433), `uv` for the server, `pnpm` for
the web build, and network access the first time for `playwright install chromium`.

## What the run does to the machine

`global-setup.ts` owns a throwaway database and never touches `cain`:

1. `DROP DATABASE IF EXISTS cain_e2e WITH (FORCE)` + `CREATE DATABASE cain_e2e` in the `cain-pg`
   container.
2. `uv run cain db migrate`, `uv run cain glossary seed`, `uv run cain demo seed --json` — the demo
   seed serves a local "(sample)" mini-site on 127.0.0.1 and runs the **real** pipeline with
   `CAIN_LLM_PROVIDER=fake`, so the content is obviously synthetic (sources `Demo Lab Journal
   (sample)` / `Demo Engineer Notes (sample)`), never real news.
3. `pnpm --dir ../web exec vite build` when `web/src` is newer than `web/dist`.

`playwright.config.ts` then starts one server: `uv run cain api --port 9700` (cwd `../server`,
same env), which also serves `web/dist`. One chromium project, 2 workers, `reuseExistingServer:
false` — stop anything on 9700 first.

Ordering notes worth knowing before you edit this:

* Playwright boots `webServer` **before** global setup runs, and `/api/health` answers 503 while the
  database is missing. Readiness therefore uses `/api/openapi.json`; global setup then polls
  `/api/health` until the live server sees the seeded database, so no spec runs against a half-up
  stack.
* The SPA is mounted at server start (`_mount_spa` checks `web/dist`), so the production build also
  happens inside the server command.
* Everything runs against the seeded demo corpus. Find your article with
  `demoStories()` / `demoLabArticles()` from `global-setup.ts` rather than hard-coding an id.
  `demo_lab` has full rights (zh + en segments, glossary annotations); `demo_notes` is summary_only.

## Files

| File | Covers |
| --- | --- |
| `tests/home.spec.ts` | four section bands, trending status line, word of the day → glossary, no sideways scroll at 390 |
| `tests/article.spec.ts` | AC-13/AC-17: Enter opens the card, Escape restores focus, no `VRAM` trigger, phone sheet inside the viewport, toggle keeps reading position |
| `tests/vocab.spec.ts` | AC-18: save → `/saved` after reload → review reveal → remove; blocked storage says saving isn't available |
| `tests/rights.spec.ts` | AC-20: admin session + stored segments vs rendered HTML and every `/api` body the browser fetches |
| `tests/a11y.spec.ts` | AC-29: axe (zero serious/critical, the rest as annotations), one `h1`, Tab reaches the main nav |
| `tests/screens.spec.ts` | full-page screenshots at 390 / 768 / 1280 → `../screenshots/e2e/<page>-<width>.png` |

## Known gaps and the one open bug

* `home.spec.ts › the latest feed does not scroll sideways` is marked `test.fixme` — a real app bug
  in `web/src/components/feed/feed.module.css`: at 390px the filter chips keep their max-content
  width (`.filters` 358px vs `.chips` 533px) and push `documentElement.scrollWidth` to 565.
  `screenshots/e2e/latest-390.png` and `voices-390.png` are 565px wide because of it.
* The demo pipeline annotates Chinese vocabulary only (all `learning_only`), so the term triggers —
  and the Save-word control — only exist with **Mandarin highlights** on and the 中文 layer visible.
  `showChineseHighlights()` in `global-setup.ts` puts every spec into that state; the default view is
  still exercised by the a11y and screenshot specs.
* The stored demo segment text begins with the article headline (the extractor keeps the `<h1>`), and
  publishing the headline is exactly what summary_only permits (ADR 0004). `rights.spec.ts` therefore
  strips a leading copy of the headline before taking its 16-character probe; a literal
  `segment.text.slice(0, 16)` would match the public title and prove nothing.
* "No trigger says VRAM" is a guard, not a positive case: the only VRAM sentence in the demo corpus
  belongs to the summary-only source, so no full-rights demo page ever shows that acronym.
