# Handoff: Masthead, inline search, home-page top, Chinese type (D-032)

Copied from the Claude Design project (`design_handoff_masthead_home_top/README.md`). Final frames in
`Home Concepts.dc.html`: 15d desktop home, 14b desktop search, 15f phone home, 14d phone search, e5 Chinese font.

**Owner resolutions (2026-11-30) override this file where they differ:**
- Nav keeps the six current tabs (Top, Latest, Voices, Trending, Glossary, Saved).
- Summary points: the existing `teaser` bullets in full. No shorter pipeline field and no line clamp.
- Phone word box: no "In N stories this week" and no "Glossary →" footer. The whole box links to `/glossary/:id`.
- Fonts are done (tokens, KingHwa, `--bar*` tokens are in `web/src/styles/tokens.css`).

---

## 1. Masthead (all pages)

Replaces `web/src/components/Masthead.tsx` and `Masthead.module.css`. Remove `<WordOfDay>` from the masthead.

### Desktop (≥700px)
- `<header>`: height 48px, background `--bar`, `display:flex; align-items:center; gap:28px; padding:0 40px`.
- Title "Chinese AI News": Source Serif 4, 700, 20px, line-height 1, letter-spacing −0.015em, colour `--on-bar`,
  nowrap.
- Nav (Top, Latest, Voices, Trending, Glossary, Saved): `display:flex; align-self:stretch; gap:22px`. Each item is
  `display:flex; align-items:center` and spans the full bar height. IBM Plex Sans 500, 13.5px.
  - Inactive: `--on-bar-muted`.
  - Active: `#ffffff` plus `box-shadow: inset 0 -3px 0 var(--nav-active)`.
- Spacer `flex:1`, then Search (section 2).
- Stripe: a 3px block directly under the header, full width, `background: var(--stripe)`. Replaces the 2px
  `--rule-strong` border.

### Phone (≤699px)
- Row 1: height 48px, `padding:0 16px`, `justify-content:space-between`. Title at 19px. On the right, a search icon
  button 32×32, radius 16px, background `--bar-2`, 1px border `--bar-line`, icon colour `--on-bar-2`. Keep the hit
  area at least 44px (`--tap`) with padding or a pseudo-element.
- Row 2 (nav): height 40px, `border-top:1px solid var(--bar-rule)`, `padding:0 16px; gap:20px`, scrolls
  horizontally with the scrollbar hidden. Plex Sans 500, 14px. Same active style as desktop.
- Then the 3px stripe.
- No word-of-the-day row.

### Tablet (700–1099px)
Row 1 holds title and search, row 2 the nav with `border-top:1px solid var(--bar-rule)`.

---

## 2. Inline search

Replaces the `<Link to="/search">` in the masthead. `SearchPage.tsx` stays as the "see all results" page.

### Field
- Closed (desktop): pill 112×32px, radius 16px, background `--bar-2`, 1px border `--bar-line`, text `--on-bar-2`,
  `padding:0 12px; gap:9px`. Contents: magnifier icon (13px) and an input whose placeholder reads "Search".
  Placeholder colour is `inherit` at opacity .75.
- Open (desktop): width animates to 440px with `transition: width .25s ease`. Placeholder becomes
  "Search terms, pinyin, people, stories". A small `esc` chip appears on the right: IBM Plex Mono 500, 10.5px,
  colour `--on-bar-faint`, 1px border `--bar-line`, radius 3px, `padding:1px 5px`.
- Phone: the field is absolutely positioned in row 1 (`left:12px; right:12px; top:8px`, justified to the end).
  Closed it is a 32px icon only, with an empty placeholder. Open it grows to 100% of that box and covers the title.
  Animate the same way.
- Input font: IBM Plex Sans 400, 13.5px (15px on phone).

### Dropdown
Positioned absolutely, right-aligned to the field, `top: calc(100% + 10px)`. Width 520px on desktop; on phone it
matches the field (`left:0; right:0; top: calc(100% + 8px)`). Background `--paper`, 1px border `--ink`,
`box-shadow: 0 14px 40px rgba(0,0,0,.2)`, `z-index:40`, no radius.

What it shows, by state:
- Empty query: padding 16px 18px. A label "Try a Chinese term, its pinyin, or English" (IBM Plex Mono 500, 11px,
  letter-spacing .08em, uppercase, `--muted`). Below it, chips that fill the query when clicked: `生态`, `推理`,
  `open weights`, `suanli`. Chip: Plex Sans 500 14px, `padding:5px 12px`, 1px border `--rule` (hover: `--ink`),
  background `#fff`, radius 999px, gap 8px.
- Glossary group (at most 3; heading "Glossary"): each row is `grid-template-columns: 76px 130px 1fr; gap:12px;
  padding:7px 18px; align-items:baseline`, hover background `--paper-2`.
  - Hanzi: KingHwa (`--font-zh-serif`) 19px. Pinyin: Plex Sans 13px `--muted`. Meaning: Plex Sans 14px `--ink-2`,
    one line with ellipsis. Clicking a row goes to `/glossary/:id`.
- Stories group (at most 4; heading "Stories"; `border-top:1px solid var(--rule)` above it): each row has
  `padding:8px 18px`, hover `--paper-2`.
  - Title: Source Serif 4 600, 15.5px/1.3.
  - Meta: Plex Mono 12px `--muted`: an 8×8px square in the section colour, then `{section} · {source} · {age}`.
  - Clicking goes to the article.
- No results: "No matches for “{q}”. Pinyin works without tones, e.g. shengtai." Plex Sans 14px/1.5 `--ink-3`,
  padding 18px.
- Footer (always shown): `padding:9px 18px; border-top:1px solid var(--rule); background: var(--paper-2)`,
  Plex Mono 11.5px `--muted`, "↵ See all results" on the left and "Esc to close" on the right.

### Behaviour
- Clicking or focusing the field opens it and focuses the input. Opening clears the previous query.
- Typing queries `search(q)` (`web/src/api/feeds.ts`) with a ~150ms debounce. Glossary hits first, then stories.
  Matching (hanzi, toneless pinyin, English) happens on the server.
- Enter navigates to `/search?q=…`. Esc closes and blurs. A click outside closes. Selecting a result closes and
  navigates.
- ↑/↓ move through results; `/` or ⌘K/Ctrl+K opens.
- Accessibility: input `role="combobox"`, `aria-expanded`, `aria-controls` → a `role="listbox"`,
  `aria-activedescendant`. Keep the visually hidden label "Search articles, people and terms".
- `prefers-reduced-motion`: no width transition (the global rule in `index.css` already covers this).

---

## 3. Home page top: desktop (15d)

Container: `display:grid; grid-template-columns: minmax(0,1fr) 340px; gap:44px; padding:32px 40px;
border-bottom:1px solid var(--ink)`. Section columns below are unchanged.

### Left: top pick (`TopPick.tsx`), column, gap 14px
- Kicker: "Top pick · {Section name}". Plex Sans 600, 12px, letter-spacing .12em, uppercase, `--accent`.
- Headline: Source Serif 4 700, 54px/1.06, letter-spacing −0.02em, `text-wrap:balance`, max-width 760px. Links to
  the article.
- Meta: Plex Mono 400, 13px, `--muted`: "{source} · {age} · {form}".
- Summary points: `margin-top:8px; padding-top:16px; border-top:1px solid var(--rule); max-width:680px`, column,
  gap 10px. Each point is `grid-template-columns:14px 1fr; gap:8px; align-items:baseline`:
  - Marker: a 6×6px `--accent` square with `transform:translateY(-2px)`.
  - Text: Plex Sans 400, 16.5px/1.45, `--ink-2`. (Owner: full text, no clamp.)

### Right column, column gap 22px: compact word box, then Trending
Compact word-of-the-day box:
- Whole box links to `/glossary/:id`, `title` = the reason. Background `--bar`, `display:grid;
  grid-template-columns:auto 1fr; gap:16px; align-items:center; padding:14px 18px`. No radius. Hover `--bar-2`.
- Left: hanzi in KingHwa 400, 40px/1, `--on-bar`.
- Right, column gap 4px:
  - Row 1 (gap 8px): tag "Word of the day" (Plex Mono 600, 9.5px, letter-spacing .1em, uppercase, white on
    `--accent`, `padding:2px 6px`), then pinyin (Plex Sans 13.5px `--on-bar-muted`).
  - Row 2: first English meaning, Plex Sans 13.5px/1.4 `--on-bar-2`, clamped to 2 lines.

Trending (`TrendingRail.tsx`, restyled):
- Header row: "Trending" (Plex Mono 600, 12px, letter-spacing .14em, uppercase) left; "updated 21:00" (Plex Mono
  12px `--muted`, local time) right. `padding-bottom:8px; border-bottom:2px solid var(--ink)`.
- 4 items on desktop. Each: `padding:11px 0; border-bottom:1px solid var(--rule)`, column gap 4px. Title Plex Sans
  600, 15px/1.35; meta Plex Mono 12px `--muted`: "{n} source(s) · {kind}".

### Tablet (700–1099px)
Top pick spans full width; under it a 2-column row: word box left, trending right.

---

## 4. Home page: phone (15f)

Content `padding:20px 16px 28px`, column gap 22px, in this order:
1. Top pick: kicker 11px, headline 30px/1.06, meta, then the points (15px/1.45) with the same top rule.
2. Trending: 3 items, same styling as desktop.
3. Word of the day, tall box:
   - `position:relative`, background `--bar`, `padding:24px 20px 18px`, column gap 8px, `margin-top:6px`. The whole
     box links to the glossary entry.
   - Tab label, absolute at `top:-11px; left:16px`: "Word of the day", Plex Mono 600 10.5px, letter-spacing .1em,
     uppercase, white on `--accent`, `padding:4px 8px`.
   - Row: hanzi KingHwa 48px/1 `--on-bar`, then pinyin Plex Sans 15px `--on-bar-muted`, baseline-aligned, gap 12px.
   - Meaning: Plex Sans 14.5px/1.45 `--on-bar-2`, clamped to 2 lines.
   - (Owner: no footer.)
4. Sections (unchanged).

The word of the day appears only on the home page, fed by `useWordOfDay` (reader's local day).
