# Handoff: page fixes, round 2 (2026-12-02)

Source of truth for the design: `Prototype.dc.html` (desktop) and `Prototype Phone.dc.html` (phone, 390px).
Compared against `dbirks/chinese-ai-news@main` as of 2026-12-02. Token names refer to `web/src/styles/tokens.css`.

Each item is marked **[fix]** (live is wrong or out of date) or **[nit]** (small alignment or consistency issue). Items marked **[open]** still need an owner decision.

---

## 1. Layout shell

1. **[fix] Black bands are not full width.** `Layout.module.css .shell` caps everything at `--maxw` (1280px). `ArticleHeader .band` and `PageBand .band` sit inside it, so on windows wider than 1280px the black header stops short of the edges while the masthead and footer span the window. In the owner's screenshot the band starts about 85px in on each side.
   - Fix: render bands full-bleed. Either lift them out of `.shell` (Layout slot) or give `.band` `margin-inline: calc(50% - 50vw)` and keep `.bandInner` at `max-width: var(--maxw); margin: 0 auto`.
   - Also applies to `ArticlePage .bandSkeleton`, which repeats the `max-width` on the black box itself.

## 2. Masthead

1. **[fix] Add Trends to the nav.** Order: Top · Latest · **Trends** · Voices · Glossary · Saved. Route `/trending`, label "Trends" (matches `TrendingPage` and the home rail heading). Active rule: `inset 0 -3px 0 var(--nav-active)` as for the other items.
2. **[open] Stripe style.** See `Dither Concepts.dc.html` 1a–1f. The live 3px gradient stays until the owner picks.

## 3. Article page (`/a/:id`)

### 3.1 Header band: new structure **[fix]**
The 7fr/5fr two-column band left a tall empty area under the title whenever "In short" ran longer than the title block (both owner screenshots). Replace it with two stacked rows:

```
.bandInner        padding: 36px 40px 0; max-width: var(--maxw); margin: 0 auto
  .headMain       flex column, gap 14px, max-width 1000px
                  kicker / title (46px/1.06) / TitleGloss / meta — unchanged
  .inShortRow     margin-top 28px; border-top 1px solid var(--bar-rule-2);
                  padding 24px 0 36px;
                  display grid; grid-template-columns: minmax(0,4fr) minmax(0,8fr); gap 56px
    left          flex column, gap 12px:
                    "In short" label (mono 500 11px, .1em, uppercase, --accent-on-dark)
                    thesis (Source Serif 4 italic 19px/1.45, --on-bar-2, text-wrap: pretty)
                    shared speaker line, if any (mono 13px/1.5, --on-bar-muted): "According to {speaker}"
                    reading time (mono 12.5px, --on-bar-muted, padding-top 4px)
    right         claims list: display grid; grid-template-columns: repeat(2, minmax(0,1fr));
                  gap 18px 40px; align-content start
                  each claim unchanged: 14px | 1fr grid, 6px --nav-active square, sans 15.5px/1.5 --on-bar-2
```
- 700–1099px: keep both rows; the inShortRow becomes one column (gap 16px) and claims stay in two columns down to 900px, then one.
- Phone: unchanged structure (already stacked). Add the thesis (serif italic 16.5px/1.45) and the shared speaker line (mono 12px) under the label, and the reading time after the last claim.
- `scopeNote` sits in the left column under the thesis.

### 3.2 Speaker labels **[fix]**
`Tldr.ClaimBullet` prints the speaker above every claim. When every claim has the same speaker (the IBM article shows "IBM" five times), drop the per-claim label and print one line in the left column instead: "According to IBM". Keep per-claim labels only when speakers differ.

### 3.3 Reading column alignment **[fix]**
`.mainCol, .moreCol { margin-left: auto; margin-right: 24px }` pushes the 680px column against the rail, so the text and the toggle row start about 220px right of the title at 1280px. Set `margin-left: 0; margin-right: 0`. The text then lines up with the kicker, title and "In short" row above it.

### 3.4 Reading switches move to the rail **[fix]**
- Desktop: remove the toolbar row above the text. Put the switches at the **top of the rail**, above "About the author":
  - "Reading" label (mono 500 11px, .1em, uppercase, --muted, padding-bottom 4px)
  - one row per switch, min-height 36px, gap 10px: track 34×20 radius 10 (`--ink` on, `--rule` off), knob 16px white with `0 1px 2px rgba(0,0,0,.25)` and a 2px inset; label IBM Plex Sans 500 14.5px `--ink`
  - block padding-bottom 12px, border-bottom 1px `--rule`
  - Order: Original Chinese, Pinyin. Keep "Mandarin highlights" as a third row if it stays in scope.
- Phone: one row directly under the black header: `display flex; gap 22px; padding 4px 16px; border-bottom 1px --rule`; rows min-height 44px; labels 14px.
- Behaviour unchanged: Pinyin on also turns Original Chinese on; Original Chinese off hides pinyin. The scroll anchor logic in `ReadingToggles` stays.
- Original block under each paragraph: `--paper-2` background, padding 12px 16px (phone 10px 12px), margin-top −10px so it attaches to its paragraph, KingHwa 17.5px (phone 16.5px), line-height 1.9 (2.5 with pinyin). Pinyin `rt`: IBM Plex Sans 10.5px, `--accent`.

### 3.5 Header nits
- **[nit]** Two label styles sit side by side in the band: the kicker is sans 600 12px/.12em and "In short" is mono 500 11px/.1em. The prototype uses the same pair, so this is a deliberate split (kicker = section, mono = metadata). Make sure the right-column label is not changed to match the kicker by accident.
- **[nit]** `TitleGloss` plain tokens: Latin words ("Agent", "PR", "IBM", "OCR") are set in IBM Plex Sans 20px `--on-bar-muted`. Full-width punctuation ("，", "？") goes through the same path and renders small and grey on the Latin baseline (see the "？" at the end of the first screenshot). Fix: when a plain token is CJK punctuation, keep `--font-zh-serif` 24px and `--on-bar-2`.
- **[nit]** Byline in Chinese ("李建興 · iThome Taiwan") falls back from IBM Plex Mono to KingHwa and looks larger than the Latin. Set the author span to `--font-zh-sans` at 12.5px when it contains CJK.

## 4. Loading states **[fix]**

The current skeletons don't match the page they stand in for:
- `ArticlePage LoadingArticle`: one band with four bars; no "In short" row, no rail. Uses an opacity `pulse`.
- `FeedSkeleton` (time column + two bars) is reused by `SourcesPage` through `FeedState`, so the Sources table loads as a feed.
- `GlossarySkeleton` always draws cards, even in List view.

Spec (the prototype measures it live; watch it with the `holdSkeleton` tweak):
1. Each page's skeleton is the page's real layout with each text line replaced by a bar. Same containers, paddings, black bands, rules and dividers. Keep icons and colour chips hidden.
2. Bar height = 0.7 × the font-size of the text it replaces, centred in that line's line-height. Width = typical line width for that slot (titles 2–3 lines, teasers 2, meta 1 short).
3. Colours: on paper `linear-gradient(90deg, #e9e2d6 30%, #f5f0e7 50%, #e9e2d6 70%)`; on black `linear-gradient(90deg, #2e2925 30%, #3e3732 50%, #2e2925 70%)`. Radius 2px.
4. Motion: `background-size: 200% 100%; background-attachment: fixed;` animate `background-position` 150% → −50% over 1.6s linear, infinite. Fixed attachment makes one sweep cross all bars together. `prefers-reduced-motion: reduce` → no animation.
5. Black bands render at once with their skeleton bars. The masthead and footer never show skeletons.
6. Glossary: separate List and Cards skeletons, chosen by the current view. Sources: a table skeleton (6 columns) plus the 2×2 method block (static text, no skeleton needed).
7. Only show the skeleton if loading takes more than 150ms, so fast loads don't flash.

## 5. Trends

1. **[fix]** Nav item (see 2.1).
2. Desktop page (prototype "TRENDS"): PageBand "Trends" + sub "Themes that several independent sources are covering. Each one gathers the articles behind it." + mono status on the right. Body grid `400px minmax(0,1fr)`, gap 56px, padding 28px 40px 64px.
   - List: border-top 2px `--ink`; row padding 14px, border-bottom 1px `--rule`; title sans 600 15.5px/1.35; dots 7px (6 max) + meta mono 12.5px. Selected row = black (`--bar`, text `--on-bar`, dots `--accent-on-dark`/`--bar-line`, meta `--on-bar-muted`).
   - Detail: kicker sans 600 12px `--accent` "{Label} · first seen {age} ago"; title serif 700 34px/1.12; dots 8px + "N independent sources" mono 13px; synthesis sans 17px/1.6 `--ink-2`; "Articles in this trend" list (serif 600 18px titles, mono 12.5px meta, hover `--paper-2`).
   - Live already matches this structure (`TrendingPage` split ≥900px). Check the paddings and type sizes against the list above.
3. Home rail: live starts with every row closed (D-034) ✔. The prototypes now match (desktop and phone were opening the first trend).

## 6. Glossary

1. **[fix] Word of the day in List view sits inside the table.** `GlossaryPage` renders `<ListHead/>` then `<WodListStrip/>`, so the black strip appears under the column headings, like a table row. Move it **above** the table:
   - black strip, `display grid; grid-template-columns: auto minmax(0,1fr) auto; gap 28px; padding 18px 22px; align-items center`
   - hanzi KingHwa 42px/1; middle column = red "Word of the day" pill (mono 600 10px, .1em, `--accent` bg, padding 3px 7px) over pinyin (sans 15px `--on-bar-muted`) + long meaning (sans 15.5px/1.45 `--on-bar-2`)
   - right: "Entry →" sans 500 13px `--accent-on-dark`
   - 20px gap, then the table header row.
   - Phone list: strip stays first with a 14px gap below it (was 4px).

## 7. Sources

1. **[fix] Method blocks move to the top, 2×2.** Replace the "Note" box and the `methodology_md` block at the bottom with four blocks between the band and the table:
   - grid `repeat(2, minmax(0,1fr))`, column gap 56px, padding-bottom 20px; each block border-top 2px `--ink`, padding 14px 0 24px, gap 8px; heading serif 700 20px/1.25; text sans 15px/1.6 `--ink-2`, max-width 62ch.
   - Phone: one column; heading 17px, text 14px/1.55, padding 11px 0 16px.
   - Headings, in order: What we monitor · How items are selected · Summaries and translations · Known limits. Proposed text is in the prototype; the sampling caveat from the old Note is part of "Known limits".
   - `methodology_md` should supply exactly these four `##` sections. If it can't, ship them as static copy.
2. Then a "Monitored sources" mono label (11px, --muted) and the table.
3. Font credit (KingHwa OldSong) stays as one muted line under the table (sans 13px `--muted`). The "machine-generated" notice is now covered by "Summaries and translations", so the Notices section can go.
4. Band sub: "What we monitor, how stories are chosen and translated, and what we're allowed to publish from each source." (phone: "What we monitor, how stories are chosen, and what we may publish.")

## 8. Footer
Live is correct (one row, wordmark + underlined "Sources", baseline-aligned, padding 20px 40px, gap 24px). Prototypes updated to match. No About page.

## 9. Open questions for the owner
- Stripe and band dithering: pick from `Dither Concepts.dc.html` (1a–1f, 2a–2f, 3a–3d).
- Keep "Mandarin highlights" as a third switch in the rail's Reading block?
