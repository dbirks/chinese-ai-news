# e2e — Playwright specs against the real stack

End-to-end coverage for the acceptance criteria that only show up when the API, the built SPA and a
browser are in the same room: **AC-13** (annotation cards by keyboard/tap), **AC-17** (vocabulary
toggle keeps your place), **AC-18** (save/review/unsave + blocked storage), **AC-20** (a source that
is off — `rights_mode: link_only` — never appears in public at all; D-038 leaves exactly two modes,
`full` and `link_only`), **AC-29** (axe at phone and
desktop width), the D-033 masthead / search panel / home-top geometry, plus the screenshot record for
design review.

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
* The corpus matches the D-038 rights policy — a source is either published in full or not at all —
  so the specs assert the policy rather than fighting it: `demo_lab` (rights_basis `owned_fixture`)
  and `demo_notes` (rights_basis `owner_accepted`) both have `rights_mode: full`, clear the
  completeness gate and publish **only** as `mode: full` cards (zh + en segments, glossary
  annotations). `demo_limited` is `link_only`: the page is never fetched, its items hold with a
  title-only revision, no stored body text and no snapshot. `rights.spec.ts` is what that corpus
  exists for. The off source is looked up by its rights mode (`offSourceId()`), not by a hard-coded
  id, so the seed may rename it.

## Files

| File | Covers |
| --- | --- |
| `tests/home.spec.ts` | D-033 home: four sections, top pick and its complete teaser, word of the day, expandable trends (up to four at both widths), the top stories link and responsive overflow checks |
| `tests/masthead.spec.ts` | Masthead geometry, navigation and responsive search controls |
| `tests/search.spec.ts` | D-033 search panel and search results on desktop and phone |
| `tests/article.spec.ts` | AC-13/AC-17: keyboard and touch cards, reading position, original Chinese and highlights switches, In short and provenance |
| `tests/vocab.spec.ts` | AC-18: save → `/saved` after reload → review reveal → remove; blocked storage says saving isn't available |
| `tests/rights.spec.ts` | AC-20 (D-038 form): the off source's articles hold with no stored body text and no snapshot, are missing from `/api/latest`, `/api/ranked`, `/api/voices`, `/api/home` and `/api/search`, `/api/articles/{id}` is a 404, the SPA says "we couldn't find that article", and no held title appears in any page HTML or any `/api` response the browser fetches; plus AC-21 — downgrading a source to `link_only` withdraws the story it had already published |
| `tests/a11y.spec.ts` | AC-29: axe (zero serious/critical, the rest as annotations) on home, latest, **top**, voices, article, trending, glossary, saved, sources and the **search results** page; the dark masthead on its own (`include('[data-testid=masthead]')`, clean at both widths); five labelled tabs and search; one `h1`; Tab reaches the main nav from the first tab stop — at 1280 and 390 |
| `tests/screens.spec.ts` | full-page screenshots at 390 / 768 / 1280 → `../screenshots/e2e/<page>-<width>.png` (including `/top`, `/search?q=算力` and `search-open`: the D-033 search panel in its empty-query state) |

## Reading-mode state the specs rely on

The seeded vocabulary annotations are on the Chinese text. `showChineseHighlights()` enables the
Original Chinese switch and highlights to reach those annotations. English remains visible.

## Known gaps and the open bugs

* Under D-038 an off (`link_only`) source is never fetched at all, so its articles hold with a
  title-only revision and no body text. `rights.spec.ts` asserts exactly that (stored segments empty,
  no snapshot, nothing public) rather than the old "summaries generated then dropped" shape, which
  no longer exists.
* The probes are the held items' **titles** — under `link_only` the title is the only text ever
  stored, so there is no body text to probe any more (the old headline/byline stripping is gone).
  Titles shorter than 8 characters are skipped as too easy to match by accident. `/api/search` is
  asked for the full title over the API; the `/search` **page** check only looks at the rendered
  results, since that page echoes its own query back into the DOM.
* AC-21 (revoking `full` rights withdraws what was published) is covered by the server tests, not
  here: it is the only corpus change a spec would make and it cannot be undone from a test.
