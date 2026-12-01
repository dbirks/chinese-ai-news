# e2e — Playwright specs against the real stack

End-to-end coverage for the acceptance criteria that only show up when the API, the built SPA and a
browser are in the same room: **AC-13** (annotation cards by keyboard/tap), **AC-17** (vocabulary
toggle keeps your place), **AC-18** (save/review/unsave + blocked storage), **AC-20** (a source whose
rights stop below `full` never appears in public at all — ADR 0005), **AC-29** (axe at phone and
desktop width), the D-032 masthead / inline search / home-top geometry, plus the screenshot record for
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
* The corpus matches the ADR 0005 policy, so the specs assert the policy rather than fighting it:
  `demo_lab` (rights_basis `owned_fixture`) and `demo_notes` (rights_basis `owner_private_tailnet`)
  both have `rights_mode: full`, clear the completeness gate and publish **only** as `mode: full`
  cards (zh + en segments, glossary annotations). `demo_limited` is `summary_only`, so it can never
  satisfy the gate: its two articles are extracted, screened and summarised, then held in the
  pipeline (`status: enriching`, no snapshot). `rights.spec.ts` is what that corpus exists for.

## Files

| File | Covers |
| --- | --- |
| `tests/home.spec.ts` | D-032 home top: `home-top` = the top pick beside a side column (`<aside>`) that carries the compact word of the day and the trending rail (the rail is *not* inside the top pick, and there is no `trending-strip` band); the top pick prints its kicker, headline and every `teaser` bullet in full with no "Summary" label; word of the day: `word-of-day-compact` on desktop/tablet, `word-of-day-tall` on the phone column, both showing the meaning and linking to `/glossary/<id>`; four section columns; only `full` cards on the front page; no sideways scroll at 390; three rail items at 390 |
| `tests/masthead.spec.ts` | D-032 masthead: 48px bar (±1) over the 3px `masthead-stripe`, `--bar` colour, six tabs and no word of the day in the bar; desktop — title, nav and the search pill share the bar's centre line (box centres and optical cap-height centres within 2px), active tab carries `aria-current="page"`, the field is a closed `role="combobox"`; phone — row 1 is 48px with the title and the 32px search pill on one line (pill right-aligned, 44px hit pad via `::before`), the 40px nav row below is one line that really scrolls at 320px, tapping the search button opens the field over the title |
| `tests/search.spec.ts` | D-032 inline search at 1280 and 390: `/` opens the field (aria-expanded, aria-controls → the listbox) with the empty-query chips; a seeded term (`算力`) shows the Glossary group above the Stories group with the same rows `/api/search` returns (≤3 + ≤4); toneless pinyin (`suanli`) reaches the term; ↑/↓ + Enter opens a row; Enter alone goes to `/search?q=…`; Esc closes and reopening starts empty; a nonsense query says "No matches for"; a click outside closes; field/dropdown geometry (112→440px pill, 520px right-aligned dropdown; phone 32px icon → full row-1 field with a field-wide dropdown) |
| `tests/article.spec.ts` | AC-13/AC-17: Enter opens the card, Escape restores focus, no `VRAM` trigger, phone sheet inside the viewport, toggle keeps reading position; Summary heading with no "Generated summary" label and no `¶` citations; no zh subtitle under the headline and no mode badge; "How this was made" with friendly model names ("Qwen 3.8 Flash Next", "Inkling 2 Mini"), the not-a-fact-check caveat and a collapsed Details trail; English tab by default with the reading toggles only where they can do something |
| `tests/vocab.spec.ts` | AC-18: save → `/saved` after reload → review reveal → remove; blocked storage says saving isn't available |
| `tests/rights.spec.ts` | AC-20 (ADR 0005 form): the `demo_limited` articles are missing from `/api/latest`, `/api/ranked`, `/api/voices`, `/api/home` and `/api/search`, `/api/articles/{id}` is a 404, the SPA says "we couldn't find that article", and no body text read from the admin API appears in any page HTML or any `/api` response the browser fetches |
| `tests/a11y.spec.ts` | AC-29: axe (zero serious/critical, the rest as annotations) on home, latest, **top**, voices, article, trending, glossary, saved, sources and the **search results** page; the dark masthead on its own (`include('[data-testid=masthead]')`, clean at both widths); six labelled tabs + the combobox; one `h1`; Tab reaches the main nav from the first tab stop — at 1280 and 390 |
| `tests/screens.spec.ts` | full-page screenshots at 390 / 768 / 1280 → `../screenshots/e2e/<page>-<width>.png` (including `/top`, `/search?q=算力` and `search-open`: the masthead field with its empty-query dropdown, which is the D-032 search frame) |

## Reading-mode state the specs rely on

The demo pipeline annotates Chinese vocabulary only (all `learning_only`, all on the 中文 layer), so
on the default English tab there is **nothing to toggle** and the reading toggles are not rendered at
all — that is the "controls appear only when they can do something" rule (VOC-05/07), and
`article.spec.ts` asserts it. `showChineseHighlights()` in `global-setup.ts` therefore switches to
the 中文 tab *first* and only then turns Mandarin highlights on; every spec that needs a term trigger
goes through it. The default view is still exercised by the a11y and screenshot specs.

## Known gaps and the open bugs

* `tests/article.spec.ts › phone width › a tap opens the card as a sheet inside the viewport` is red on
  the current tree: the annotation popover (`role="dialog"`) measures `y+height` = 885.03 against a 844
  viewport, i.e. 41px past the bottom. `ContextCard.tsx` flips above the trigger when the space below is
  too short but falls back to "below, at `rect.bottom + gap`" when neither side fits (card height 440px,
  `annotations.module.css` `max-height: min(60vh, 440px)`), so a trigger in the middle of the screen on a
  phone strands the card off-screen. Fix belongs in `web/src/components/annotations/`.
* Four D-032 findings are `test.fixme`d in the specs that found them (each comment names the file and the
  one-line fix): the phone masthead slot swallows the tap on the title
  (`Masthead.module.css`, `.searchSlot` needs `pointer-events: none`); a pointer-down on a suggestion row
  closes the dropdown before the click lands, so results can only be chosen by keyboard
  (`search/InlineSearch.tsx`, `onBlurRoot` fires when the mousedown blurs the input — `preventDefault` the
  row's `onPointerDown` or ignore blur caused by a press inside the root); the same component's
  `role="listbox"` popup also owns the chips, the group headings and the footer link, which axe reports as
  `aria-required-children [critical]` in all three dropdown states; and the axe run over the open dropdown.
* The tablet (768px) feed overflow this README used to document is **fixed** — the filter chips scroll
  inside their own row, `latest-768.png` / `top-768.png` / `voices-768.png` are 768 wide, and
  `home.spec.ts` now asserts it as a normal (not fixme'd) regression guard.
* The held `demo_limited` summaries are generated and reviewed, then dropped: `translate` never runs
  for a `summary_only` source, so those articles hold at `enriching` rather than publishing a summary
  card. That is ADR 0005 working as designed, not a seed failure — `rights.spec.ts` asserts the
  articles exist with stored text and no snapshot.
* `rights.spec.ts` takes its probes from **body** text: the extractor keeps the article headline at
  the head of the first segment, and bylines (`作者：…`) are attribution the API may carry, so both
  are stripped before the 16-character probes are cut (start / middle / end of each segment). The
  `/search` page echoes its query back into the DOM, so that check asks with an 8-character fragment
  — long enough to be a real query, too short to be one of the probes it looks for.
