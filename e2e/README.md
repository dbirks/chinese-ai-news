# e2e — Playwright specs against the real stack

End-to-end coverage for the acceptance criteria that only show up when the API, the built SPA and a
browser are in the same room: **AC-13** (annotation cards by keyboard/tap), **AC-17** (vocabulary
toggle keeps your place), **AC-18** (save/review/unsave + blocked storage), **AC-20** (a source whose
rights stop below `full` never appears in public at all — ADR 0005) and **AC-29** (axe at phone and
desktop width), plus the screenshot record for design review.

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
   (sample)`, `Demo Engineer Notes (sample)` and `Demo Limited Wire (sample)`), never real news.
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
* Everything runs against the seeded demo corpus. Find your article with `demoLabArticles()` /
  `demoArticles(request, sourceId)` from `global-setup.ts` rather than hard-coding an id.
* The corpus matches the ADR 0005 policy, so the specs assert the policy rather than fighting it:
  `demo_lab` (rights_basis `owned_fixture`) and `demo_notes` (rights_basis `owner_private_tailnet`)
  both have `rights_mode: full`, clear the completeness gate and publish **only** as `mode: full`
  cards (zh + en segments, glossary annotations). `demo_limited` is `summary_only`, so it can never
  satisfy the gate: its two articles are extracted, screened and summarised, then held in the
  pipeline (`status: enriching`, no snapshot). `rights.spec.ts` is what that corpus exists for.

## Files

| File | Covers |
| --- | --- |
| `tests/home.spec.ts` | top-pick row with the trending rail inside it (no `trending-strip` band any more), four section columns, word of the day shows the word's meaning and links to its entry, only `full` cards on the front page, no sideways scroll at 390 |
| `tests/article.spec.ts` | AC-13/AC-17: Enter opens the card, Escape restores focus, no `VRAM` trigger, phone sheet inside the viewport, toggle keeps reading position; Summary heading with no "Generated summary" label and no `¶` citations; no zh subtitle under the headline and no mode badge; "How this was made" with friendly model names ("Qwen 3.8 Flash Next", "Inkling 2 Mini"), the not-a-fact-check caveat and a collapsed Details trail; English tab by default with the reading toggles only where they can do something |
| `tests/vocab.spec.ts` | AC-18: save → `/saved` after reload → review reveal → remove; blocked storage says saving isn't available |
| `tests/rights.spec.ts` | AC-20 (ADR 0005 form): the `demo_limited` articles are missing from `/api/latest`, `/api/ranked`, `/api/voices`, `/api/home` and `/api/search`, `/api/articles/{id}` is a 404, the SPA says "we couldn't find that article", and no body text read from the admin API appears in any page HTML or any `/api` response the browser fetches |
| `tests/a11y.spec.ts` | AC-29: axe (zero serious/critical, the rest as annotations) on home, latest, **top**, voices, article, trending, glossary, saved, sources; one `h1`, Tab reaches the main nav — at 1280 and 390 |
| `tests/screens.spec.ts` | full-page screenshots at 390 / 768 / 1280 → `../screenshots/e2e/<page>-<width>.png` (including `/top`) |

## Reading-mode state the specs rely on

The demo pipeline annotates Chinese vocabulary only (all `learning_only`, all on the 中文 layer), so
on the default English tab there is **nothing to toggle** and the reading toggles are not rendered at
all — that is the "controls appear only when they can do something" rule (VOC-05/07), and
`article.spec.ts` asserts it. `showChineseHighlights()` in `global-setup.ts` therefore switches to
the 中文 tab *first* and only then turns Mandarin highlights on; every spec that needs a term trigger
goes through it. The default view is still exercised by the a11y and screenshot specs.

## Known gaps and the one open bug

* `home.spec.ts › tablet width (768x1024)` is marked `test.fixme` twice — a real app bug in
  `web/src/components/feed/feed.module.css`: at 768px the filter `.selects` row lays out 757px wide
  from the 28px gutter, so the Source select ends at x=785 and `documentElement.scrollWidth` is 785
  against a 768 viewport (`/latest`, `/top` and `/voices` are affected; `latest-768.png`,
  `top-768.png` and `voices-768.png` come out 785px wide because of it). 390px and 1280px are clean,
  and the phone-width feed overflow the earlier revision of this README described is fixed — the
  filter chips now scroll inside their own row.
* The held `demo_limited` summaries are generated and reviewed, then dropped: `translate` never runs
  for a `summary_only` source, so those articles hold at `enriching` rather than publishing a summary
  card. That is ADR 0005 working as designed, not a seed failure — `rights.spec.ts` asserts the
  articles exist with stored text and no snapshot.
* `rights.spec.ts` takes its probes from **body** text: the extractor keeps the article headline at
  the head of the first segment, and bylines (`作者：…`) are attribution the API may carry, so both
  are stripped before the 16-character probes are cut (start / middle / end of each segment). The
  `/search` page echoes its query back into the DOM, so that check asks with an 8-character fragment
  — long enough to be a real query, too short to be one of the probes it looks for.
