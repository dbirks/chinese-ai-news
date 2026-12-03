# Decision log

Status values: proposed, accepted, superseded, blocked. User-stated requirements take precedence; this file records implementation choices rather than retroactively claiming approval.

| ID | Status | Decision / rationale |
| --- | --- | --- |
| D-001 | accepted | Text-first Chinese-language AI/tech discovery; multimedia deferred. |
| D-002 | accepted | Faithful original arguments and diverse opinions; no ideological agreement criterion. |
| D-003 | accepted | Contextual term/name triggers, optional Mandarin highlights, saved vocabulary. |
| D-004 | accepted | TL;DR for readers and trending inputs; translation and verification model/timestamps visible. |
| D-005 | accepted | Continuous curation with periodic polling; visual design owned by separate agent. |
| D-006 | superseded | Replaced by ADR 0001 (Vite/React SPA + Python uv API/worker + PostgreSQL), owner decision 2026-11-28. |
| D-007 | proposed | Anonymous reading, browser-local saved vocabulary; sync and accounts later. |
| D-008 | proposed | Hourly high-priority polling/trend refresh, daily featured term, 20–30 initial candidates. |
| D-009 | proposed | Independent configurable model roles, evaluate fidelity and costs before selecting providers. |
| D-010 | proposed | Rights-aware summary/link default; full bilingual publication only where appropriately authorized. |
| D-011 | proposed | Automated low-risk curation with human override and quarantine of problematic outputs. |
| D-012 | superseded | Private repo, tailnet-only deployment (owner, 2026-11-28) — superseded by D-037: public repo, public site. |
| D-013 | accepted | Queue in Postgres with resource buckets (ADR 0002). |
| D-014 | accepted | Models: Collective flash-next + inkling-2-mini only; author/reviewer split (ADR 0003). |
| D-016 | accepted | Typography: Source Serif 4 + IBM Plex Sans/Mono only (Latin; Chinese is KingHwa OldSong, D-032); font switcher removed (owner, 2026-11-28). This supersedes the original build goal's "live toggle between Source Serif 4 + IBM Plex and Literata + Public Sans": the toggle existed only to let the owner choose, and the owner chose. |
| D-015 | superseded | Live sources summary/link-only by default (ADR 0004) — superseded by D-022. |
| D-022 | accepted | Owner: publish only fully translated + independently reviewed articles with a reviewed summary; live sources rights_mode full (ADR 0005). Revisited for the public site in D-037. |
| D-023 | accepted | Owner: article pages show friendly model names, no Chinese subtitle, no report-a-problem form, provenance in a box under the text (ADM-03 public form and PROV-02 exact-id display renegotiated; data unchanged, visible in admin). |

## Renegotiated P0 requirements (2026-11-28)

These P0 items are met in a narrower form than the spec describes. Each entry gives what ships, why, and the follow-up.
The owner can reopen any of them.

| ID | Requirement | What ships instead | Follow-up |
| --- | --- | --- | --- |
| D-017 / UX-03 | Group near-duplicate reports into a story | Near-duplicates and syndicated copies are detected (simhash + `article_relations`), skipped from enrichment and kept out of feeds and rankings, so five copies never show as five stories. Independent analyses stay as separate items, and event-level grouping is shown on the Trending page (clusters list their supporting articles). There is no dedicated "story" page that groups copies under one headline. | P1: story pages that list syndicated copies and related analyses under one event |
| D-018 / NFR-07 | Metrics and alerting on sustained issues | Structured JSON logs, `/api/health`, the admin Overview (queue, budget, source health, publish lag, dead jobs) and the daily reconcile sweep. No Prometheus endpoint and no paging. | Add a metrics endpoint and alerts once the home cluster's monitoring stack is chosen |
| D-019 / NFR-03 | p75 LCP ≤ 2.5s, INP ≤ 200ms measured | Structural measures are in place (snapshot reads, cached responses, no model calls on page requests, self-hosted fonts, gzip, immutable hashed assets). Measured 2026-11-30 on the tailnet deployment, Playwright Pixel 7 profile, cold cache, 1.6 Mbps / 150 ms RTT / 4× CPU (Lighthouse "slow 4G"): LCP home 3.4 s, article 2.2 s, latest 3.4 s (was 5.4–7.0 s before gzip); desktop LCP 0.15–0.6 s; interaction latency < 5 ms. Home/latest miss the 2.5 s target on this worst-case cold profile; the remaining weight is CJK font subsets (~0.5 MB). | Subset or lazy-load the Noto Serif SC faces (or rely on system CJK fonts on phones), then re-measure |
| D-020 / NFR-05 | Backups and a tested restore | **Resolved:** a nightly `cain backup dump` CronJob writes to a dedicated PVC and keeps 14 days, and the dump/restore round-trip is tested automatically (AC-28). | — |
| D-021 / AC-28 | Fresh deploy, provider outage and restore, automated | **Resolved:** `test_ac28_deploy_outage_restore.py` covers a fresh bootstrap (twice), a provider outage (jobs throttled, not dead, public reads unaffected, recovery completes) and a backup to restore to the same served content. | — |
| D-024 / TREND-01 (display) | Trend labels and placement | Owner (2026-11-28): trending moves to a rail beside the top pick (no full-width strip, no dithered art), and "Single source" / "Emerging signal" chips are not shown. Rumor/unconfirmed wording and the "monitored sources, not the whole internet" caveat stay; the stored labels are unchanged and visible in admin. | — |
| D-025 / ED-08 | Protect vulnerable authors | Enforced by construction rather than by a classifier: entities are never created or merged automatically (ENT-01), person cards show only what the article itself says, prompts forbid inferring identity or sensitive attributes, and withdrawal/retention remove content on request. There's no automated sensitive-removal escalation. | P1: escalation queue for removed or sensitive originals |
| D-026 / ING-03 | Preserve links; read page license metadata | Body text is stored and rendered as plain text by design (SEC-03, no untrusted HTML). Inline links are dropped and page-level license tags aren't parsed; rights come from the source registry, which is reviewed per source. | P1: keep outbound links as structured segment data (for author discovery) and read `<link rel=license>` |
| D-027 / ARCH-02 | Typed provider/adapter interfaces | `SourceAdapter` and `ModelProvider` are formal protocols. Translator, reviewers, summarizer and clusterer are stage modules behind validated pydantic schemas and one `run_model` path, a simpler equivalent for a two-model deployment. In-flight model calls are bounded by a wall-clock guard, not cancelled. | — |
| D-028 / SEC-05 | Review the model provider's data-retention settings | The only provider is the owner's self-hosted LLM Collective (home cluster). Retention and logging are under the owner's control, and reader data (saved words) never leaves the browser. There's no third-party provider to review. | Revisit if any external provider is added |
| D-029 / ADM-05 (annotations) | Manage article annotations | Editors manage annotations by suppressing a single annotation (it is invalidated and the article republished), reprocessing the annotate stage, or editing the underlying glossary entry or entity (their notes feed every annotation). There's no free-text editor for one annotation's contextual note, because a note written by hand would bypass the generation and review provenance. | Add a reviewed manual-note override if editors need it |

## Open decisions

- Final brand and domain; visual design agent deliverables.
- Actual source integrations, publishing rights, data retention and removal procedure.
- Model provider and exact model versions per role, translation evaluation corpus and acceptable error thresholds.
- Monthly budget, processing volume, deployment host and operational service targets.
- Ranking/trending weights and evaluation process; source mix and review frequency.
- Whether private reader-only translation is offered and what rights/security constraints apply.
- Whether or when to introduce authentication, cross-device vocabulary, public comments or multimedia.

For each new decision record date, owner, status, options, rationale, consequences, affected requirement IDs and evidence. Do not silently reinterpret the requirements. No current source validation, license audit, model evaluation or infrastructure deployment has occurred during documentation initialization.

## D-030: Retrieved Wikipedia entity backgrounds

Entity backgrounds may only summarize a retrieved Wikipedia extract, with the page link and summarizing model disclosed. The model must judge that the page and article mention are the same entity; disambiguation pages and negative or uncertain matches never attach. Page URLs, not names, identify these profiles.

Owner request, 2026-11-30: a tapped name should say who the person is ("a tiny Wikipedia-style description"), not only what
the article says. This amends ENT-04 (no invented biography): a model still never writes a biography from memory.

- Retrieval: the public article page `https://<zh|en>.wikipedia.org/wiki/<title>` through `cain.fetch.safe` after a robots
  check. Wikipedia's robots.txt disallows `/w/` and `/api/` (the query and REST APIs) for bots, so those are not used.
  Chinese Wikipedia by the name as written first, then English Wikipedia by the English name. Only the lead paragraph is kept.
  Hits are cached 30 days and misses 7 (`entity_lookups`).
- Identity: disambiguation pages never attach. The `entity_profile` role (flash) must answer "yes" that page and mention are
  the same entity, using what the article says about them; a matching name alone is not enough. "no"/"unsure" leave the
  mention unresolved, and its card shows only "In this article".
- Display: the card shows the 1–2 sentence English summary, "From Wikipedia · <title> ↗" and "Summarized by <model>".
- Identity key: the Wikipedia page URL (unique index); two pages never merge, and `resolve()` accepts `auto` entities only by
  exact name with a unique match (ENT-01 unchanged).
- Names are underlined in the Chinese and English text (up to 6 per article). The English spelling comes from the summary
  (`summarize.v3` asks for it), else a pinyin guess for Chinese personal names, used only for exact matching.
- Off switch: `CAIN_ENTITY_PROFILES=0`. Backfill: `cain entities backfill --days N`.

## D-031: Name intros from web search, checked in context; well-known names not underlined (owner, 2026-11-30)

Supersedes D-030's Wikipedia-only backgrounds. The owner wants a short intro for people, companies, podcasts and
products an American reader would not know, written from a web search (Wikipedia used when there is a page), and
checked against the article because two people can share a name (two different people named Li Feifei).

- Search: the app's own SearXNG instance, reachable only inside the cluster (`CAIN_SEARCH_URL`). Queries are spaced (`search_min_interval_s`)
  because the engines throttle bursts; a throttled empty answer is not cached.
- `entity_profile` v3 sees the article context, the Wikipedia lead `[w]` and web results `[r1…]`, and returns
  same_entity, familiarity (household|niche), a 1–3 sentence intro and the source ids it used.
- Household names (the `[entities] well_known` list, or the model's judgment) set `article_entities.well_known`
  and lose their underline. Matched names are underlined in the Chinese text and the translation.
- Auto profiles are never attached by name alone (`resolve()` matches approved entities only); every article's
  mention gets its own in-context check and reuses an auto entity only through the same primary source URL.
- The card is one block: intro, "Sources: Wikipedia ↗ · example.com ↗", "Written by <model>". No separate
  "In this article" note when there is an intro.
- Rerun: `cain entities backfill --days N --reprofile --tag <t>`.

## D-032: Dark masthead, inline search, new home top, KingHwa OldSong for Chinese (owner, 2026-11-30)

Implements the Claude Design handoff "masthead + home top" (frames 15d, 15f, 14b, 14d, e5).

- Masthead: a 48px dark bar with a 3px stripe in the four section colours, on every page. The word of the day
  leaves the masthead and appears only on the home page. Nav keeps the six tabs (Top, Latest, Voices, Trending,
  Glossary, Saved); the owner left the four-tab option open.
- Search: the masthead link becomes an inline field with live glossary and story matches; `/search` stays as the
  full results page.
- Home top: top pick with the existing summary points in full (owner: no shorter pipeline field, the layout has room),
  then a compact word-of-the-day box above trending. On phones, the word box is a tall box after trending, with no
  story count and no "Glossary" footer link (owner); the whole box links to the word's glossary entry.
- Chinese type: KingHwa OldSong (京華老宋体 v2.002) replaces Noto Serif SC / Noto Sans SC. Self-hosted from
  `@chinese-fonts/jhlst@3.0.0` (MIT package), split into unicode-range chunks; its @font-face list loads as a
  separate stylesheet so it does not block first paint. Only weight 400 exists, so Chinese is never set bold and the
  site turns off synthesized bold (`font-synthesis: style`). Dropping the bundled Noto faces cut the main CSS from
  450 KB to 89 KB.
- Licence (researched 2026-11-30): the author's statement allows free commercial use, web design and embedding,
  forbids selling the font file and distributing modified files. Web subsets keep the glyphs unmodified; the licence
  text ships at `/fonts/LICENSE-KingHwaOldSong.txt` and the footer credits the font. Caveat for the owner: clause ④
  asks that the font not be used for education or other settings where character forms matter, because its glyphs
  are old-style letterpress forms. The glossary is a learning aid, so a standard face for glossary headwords is the
  fallback if that matters.

## D-033: The Claude Design prototype for every page (owner, 2026-12-01)

Implements `Prototype.dc.html` (desktop) and `Prototype Phone.dc.html` (390px), with "All Screens" round 2 as intent
and the "1a watermark" Voices card. Supersedes D-032 where they differ.

- Nav has five tabs: Top, Latest, Voices, Glossary, Saved. Trends live on the home page and expand in place;
  `/trending` stays as an unlinked URL. Every page opens with a black title band; the footer is dark.
- Search is a large panel over a blurred page: an exact glossary match in black, stories left, related terms and
  people right; Enter opens the top result; `/search` stays as the full list. On phones it is a full-screen sheet
  with Stories / Terms / People tabs.
- The phone word-of-the-day box carries "Glossary entry →" again (the newer prototype wins over D-032's owner note).
- New model-made data, each with provenance (`made_by`) and each dropped if it stops matching the published text:
  the Chinese title split into words, a verbatim Voices pull quote and the author's role, author intros (the D-031
  pipeline extended to authors), a character-by-character breakdown per glossary entry, and a one-off
  recategorisation of glossary entries into technical / industry / policy / culture (old value kept).
- People photos come only from Wikimedia Commons files with a reusable licence (CC0, public domain, CC BY,
  CC BY-SA), are stored and served by us (no third-party request from readers), dithered, and credited with the
  licence and a link to the file page. Otherwise the dithered placeholder shows.
- Deliberate deviations from the prototype (orchestrator, 2026-12-01):
  - Latest's form chips are All · News · Opinion · Interview · Research · Engineering blog. The prototype's "Feature"
    and "Essay" are not forms the pipeline assigns (pipeline/schemas.py `Form`), so those chips would always be empty.
  - A Voices card whose article has no verified verbatim quote shows the first summary bullet under an "In short"
    label, without quote marks or the watermark, so a summary is never presented as the author's words.
  - An auto entity (D-031 intro, not yet editor-approved) gets a People page, marked "Not yet reviewed by an editor".
  - Photos are fetched at 330px (Wikimedia serves only standard thumbnail widths), stored, and shown dithered.
  - Tablet (700–1099px) has no reference render; it uses the desktop layouts with two-column grids where the desktop
    has three or more columns, and the phone masthead's two rows.

## D-034: Owner polish pass — only useful annotations, notable people only, real trends, Voices = personal blogs (owner, 2026-12-01)

- No model names are shown to readers (word card, person card, People page, glossary character breakdown).
  Provenance stays in the article's "How this was made" block, the API and the admin.
- An annotation is shown only when it has something to say: uncertain picks, empty notes and people or
  organizations without a profiled intro are dropped in the projection (and in the annotate stage, prompt v2), so
  nothing is underlined that opens an empty card. People and organizations are underlined at their first mention
  per layer only.
- Profiles are written only for people and organizations that help a reader understand the Chinese AI and tech
  world (entity_profile v4 `notable`). Pseudonymous or anonymous interviewees, people named without a surname and
  private individuals get no profile and no underline.
- The TL;DR no longer shows caveats and the public document no longer carries them (kept in summary_versions); summarize v4 records one only when the author states a limitation that changes
  how the main claim reads.
- The person card reads English name / Chinese name / pinyin, keeps its sources in a collapsed "Sources" disclosure
  and links "Full profile" on the right. An automatic profile carries no "not yet reviewed" notice (supersedes the
  D-033 deviation for the People page).
- Publication was already full translation + passed second-model review only (ADR 0005); the article meta line now
  shows just the reading time. Production check on 2026-12-01: 195 live, 0 partial, 0 without a passed review.
- The Pinyin toggle puts ruby pinyin over all Chinese text (pinyin-pro, loaded only when switched on).
- Top pick: a Models & research or Open source story first; otherwise a story with a development topic and no
  policy, labour, censorship or culture topic ([ranking] top_pick_*); policy and society stories stay in
  their columns. Section columns on the home page show titles only.
- Trends are themes across at least two sources and three articles, titled and described by trend_synthesis v2,
  which can reject a cluster that has no real theme; with none, the rail is hidden. All trends start collapsed.
  Event clustering alone left production with ~190 single-article clusters and no trends, so a theme pass
  (`trend_themes` v1, one flash call per snapshot over a week of published titles + first TL;DR bullet) names
  themes across different stories; code keeps a theme only when its refs clear the same two floors and its title
  is not an article headline. Theme items rank first and have no event cluster (`trend_items.cluster_id` NULL,
  migration 0006); rumour-only coverage is not themed.
- Voices is personal writing only: sources with `source_type: independent_blog`. China Digital Times and Sspai move
  to Industry & society; opinion pieces from outlets stay in their own section.
- Footer is one row (wordmark + Sources); About is gone (there was no About page). The font licence notice and the
  "machine-generated and reviewed by a second model; translation review is not fact-checking" notice live in a
  Notices section at the bottom of /sources.

## D-035: Catch-up after a quiet Latest, more Voices sources, jump-to-quote (owner, 2026-12-01)

- The per-source daily enrichment cap went from 8 to 20: it had skipped ~150 screened stories in a week (74 from
  Huxiu), which made Latest look stalled. The 149 capped stories from the last 7 days were re-queued from summarize.
- Screening now skips anything published more than `[stages].enrich_max_age_days` (45) ago as `too_old`, so a new
  source's first poll (whole feed, up to 184 posts) cannot spend the daily slots on old posts or fill Voices with
  stale dates.
- 13 personal AI/tech blogs added for Voices (researched by a pi worker, every feed curl-verified, robots allows `*`;
  see their `terms_notes` in server/config/sources.yaml). echovic.com stays off: its feed is 9.4 MB, over the 5 MB fetch cap.
- Owner asked for the Chinese "Hacker News" sites: Solidot and V2EX's openai node added. Not added: Readhub (an
  aggregator of outlets we already read), 36Kr (anti-bot on the main feed; only 2-line newsflashes work), 机器之心
  (no feed), Jike and Zhihu (login/anti-bot), Juejin (short user posts). QbitAI and OSChina were already in.
- Reviews move from inkling-2-mini (one call at a time, ~6 stories an hour) to `david-birks/qwen3-8-27b` with two
  slots: still a different model from the flash author. The owner allowed any david-birks model and same-model review
  (each review is a fresh call that sees only the source and the candidate); flash stays the outage fallback. Readers no longer see a "(self-checked)" label on a same-model review (supersedes
  VER-03's disclosure); `review.independent` is still recorded in the API and admin.
- Headlines translate the original headline faithfully in its own voice (summarize v5): no "allegedly", "reportedly",
  "author argues" unless the Chinese has one. 2 of 217 live headlines had added a hedge. Summaries keep attributing.
- Review is split so both reviewers work in parallel: summaries on inkling-2-mini, translations on qwen3-8-27b
  (the 27B's four slots were all on translation reviews while 79 summary reviews waited and inkling sat idle).
- Concurrency raised by the owner: flash-next 6, qwen3-8-27b 4, inkling 4 (was 2/2/1); worker threads 16, DB pool 20.
  2026-12-02: the owner set flash-next back to 2 (6 stays the ceiling). Later the same day, after flash-next's upgrade, back to 6.
- Trends page (/trending) rebuilt to the design prototype's "Stories · A" screen and linked: a "Trends" nav tab
  between Voices and Glossary, "All trends →" under the home rail. List left, selected theme right (title, Chinese
  title, full overview, coverage timeline, articles); phones expand in place; `?t=` keeps the selection. The
  6h/24h/3 days/7 days pills are gone (every window returned the same snapshot), and theme items show no
  kind/confirmation chips. Overviews are cut at a sentence end, never mid-word (limit 900).
- Home trends rail shows as many collapsed trends as fit beside the top pick (≥ 1100px; min 2), freezes that count
  while one is open, and shows 4 when stacked.
- Voices quote cards open the article at the quoted sentence and pulse it yellow once (router state, cleared on
  arrival, so reload/back never replay it). Backlog alarm: see RUNBOOK "Health at a glance".
- Glossary cards: 14px inset, the category swatch and bookmark sit in the top corners on the same inset.

## D-036: Design round 2 (owner handoff, 2026-12-02)

Source: `design/prototype-d036/` (Prototype.dc.html, Prototype Phone.dc.html, README.md handoff). Section 9's open
questions (stripe style, the Mandarin highlights switch) stay as they are.

- Article headers use a full-bleed band, a stacked title and summary, and shared speaker attribution where applicable.
- Reading controls sit at the top of the article rail and move below the header on narrow screens; Mandarin highlights remains available.
- A revision's title is the feed/list item's headline, the page <title> only as a fallback: OSCHINA's <title> is the
  site name on every story, and 64 live headlines had been translated from page titles ("OSCHINA - Open Source × AI
  · Developer Ecosystem Community").
- Fonts are never inlined as data: URIs (vite `assetsInlineLimit`): the smallest KingHwa unicode-range files were, and
  the CSP (`font-src 'self'`) blocked them, so those characters fell back to another face. e2e `csp.spec.ts` guards it.
- Summary reviews back on qwen3-8-27b: at four slots inkling-2-mini answered 6 of 83 calls in 30 minutes (47
  rate-limited, 30 invalid) while the 27B sat idle after the translation reviews.
- Owner (2026-12-02): off inkling-2-mini for now; flash-next 8 and qwen3-8-27b 6 concurrent calls, worker threads 18,
  DB pool 24. The 27B reviews both summaries and translations.
- Token budget 40M/day and 800M/month (was 20M/400M): the daily cap was reached by 08:00 UTC on Dec 1 and Dec 2 once the
  catch-up and the new sources landed, which froze every review for the rest of the day. The Collective is self-hosted
  (cost is GPU time); the owner asked for more throughput.
- TL;DR claims are keyed by position: two claims citing one paragraph collided on their first segment id.
- Black page bands render full-bleed (`design/prototype-d036/README.md` §1.1, handoff `d036-shell`): `PageBand .band`
  uses `margin-inline: calc(50% - 50vw)` to break out of the centred `--maxw` shell and span the window like the
  masthead and footer, while `.inner` stays a centred `--maxw` column; verified `scrollWidth === innerWidth` (no
  horizontal scroll) at 1600 and 390. ArticleHeader's band and page skeletons follow the same treatment (later workers).
- Main nav orders Trends ahead of Voices (§2.1): Top · Latest · Trends · Voices · Glossary · Saved (route `/trending`).
- The source page's "related news" tail is not article body (owner: stop publishing it). iThome Taiwan appends a sidebar
  heading (熱門新聞 / 延伸阅读 / …) plus date-only lines to the article; the rule lives in one shared module
  (`cain.extract.boilerplate`) and cuts the body at the FIRST related-content heading in the **last third** (a same-word
  heading in the first two-thirds is content), then drops trailing empty/date-only segments. It is applied at extraction
  (`cain.extract.extract`) before segments are stored and at public projection (`cain.publish.projection`) by the
  segments' Chinese text, so an already-published story loses the tail on its next re-projection without re-translation.
- Glossary List view (handoff §6, `d036-glossary-sources`): the word of the day moved out of the table and above the
  column headings — one black strip (hanzi left, the red "Word of the day" pill over pinyin and the long meaning in the
  middle, an "Entry →" affordance right, 20px above the header, 14px on phones). The strip's accessible name is the
  term (`aria-label="人工智能 — glossary entry"`), because "Word of the day … Entry" would name nothing on its own.
- Sources page (handoff §7): the sampling "Note" box and the methodology block at the bottom are replaced by the four
  method blocks in a 2×2 grid between the band and the directory (`docs/METHODOLOGY.md`, served as `methodology_md`,
  rewritten so it has exactly those four `##` sections and nothing else; the page falls back to the same four in the
  same order if an API ever serves something else), a mono "Monitored sources" label over the table, and one muted
  KingHwa OldSong credit line with its licence link under it. The Notices section is gone: its machine-generation
  disclaimer is the "Summaries and translations" block, and "the article says so" about same-model review was removed
  with it (D-035 ended that label).
- Trends page (handoff §5.2, worker `d036-trends`): the list column is a 400px column over a 2px ink rule with 14px
  rows, sans 600 15.5px titles, 7px source dots and a 12.5px mono meta line, and the selected row is now the black
  block (`--bar` / `--on-bar`, dots `--accent-on-dark` over `--bar-line`, meta `--on-bar-muted`) instead of a paper
  shade. The detail opens with one red sans kicker — "{Label} · first seen {age} ago" — which replaces the boxed label
  chip and the separate evidence line (event clusters still say kind and confirmation, in mono after the kicker), then
  the 34px serif title, 8px dots over "N independent sources", the 17px/1.6 synthesis, the coverage timeline (the
  drawing has none, so it stays between the synthesis and the articles) and the "Articles in this trend" list over a
  2px rule. Phones keep the in-place expansion, now as one black panel (`--bar`) under the open row.
- Page-shaped loading skeletons, part 1 (handoff §4, worker `d036-skel-core`): shared `SkeletonBar` (bar height
  `0.7 × font-size` centred in its line box, 2px radius, paper/dark gradient stops from §4.3, `background-attachment:
  fixed` 1.6s linear sweep, reduced-motion disabled) and `useDelayedFlag(active, 150)` live in
  `web/src/components/skeleton/` so fast loads under 150ms never flash a skeleton. Black bands render at once (`ArticlePage`
  full-bleed `.bandSkeleton` with dark bars; `PageBand` on Top/Voices/Latest already mounts immediately) while paper
  body skeletons appear after 150ms in the page's real layout (Home top pick + side column + four title-only section
  columns; Article header + In-short + reading column + rail with Reading block/author/words + related; Voices
  voice-card grid; Top/Search/Latest story-list `FeedSkeleton`, keeping `SourcesPage` untouched via optional
  `FeedState.skeleton`).
- Source-page cruft at both ends of an article (worker `d036-edges`, extends the tail rule above): a sweep of the 420
  live articles found more page chrome than the 熱門新聞 tail, so `cain.extract.boilerplate` now also drops *leading*
  segments — byline/credit lines (`编辑 | …`, `作者｜…`), a QbitAI `发自 凹非寺` dateline, a WeChat 公众号 attribution or
  `本文来自微信公众号` repost line, a subscribe/電子報 promo or site note (`solidot…常见问题`, `Matrix 首页推荐`, the
  少数派 disclaimer, a bare `消息`/`日期` label) and the headline repeated as the first paragraph (the caller passes the
  article's own title: `articles.original_title` at projection, and `extract_article(…, feed_title=…)` at
  extraction, which the queue caller should hand it the moment it is free to edit that file).
  Head rules see only the first four segments and stop at the first real one; the tail keeps the same last-third rule,
  now with 延伸閱讀：/【推薦閱讀】/相關閱讀/推薦文章 as cut points and a trailing-junk loop that also drops editor
  credits, `（完）`/`-完-`/`© …`/`[/faq]` end marks, `◆ ` and `…2026-11-28` related-link lines and short promo lines.
  Nothing in the middle is ever touched (a byline-looking sentence or a 参考资料 / 写在最后 heading stays), the trimmer
  never empties a body, a code segment is never chrome, and a *heading* that repeats the headline is kept — it is the
  story's own structure and the annotate stage anchors glossary terms on it (AC-13), so only a plain paragraph echoing
  the title goes. The extraction-side entry point is renamed `trim_body_segments` for the wider rule.
- Page-shaped loading skeletons, part 2 — Glossary and Sources (handoff §4.6, worker `d036-skel-pages`): the glossary
  placeholder is now the view the reader is looking at — List draws the black word-of-the-day strip above the real
  column headings and ten rows of bars (five per row: the category colour chip and the bookmark stay hidden, so the
  category cell is one short bar), Cards draw the real 6/3/2-column grid with the 2×2 black tile and eight entry cards.
  `SourcesPage` no longer loads through the feed skeleton: the band (with its three counts as dark bars, §4.5), the four
  method blocks as the static copy the page already ships, the mono "Monitored sources" label and an eight-row skeleton in
  the real 6-column table (the same stacked cards under 1100px) are the placeholder, and no health number, rights chip or
  status dot is drawn before the API answers. Both pages go through `useDelayedFlag(…, 150)` so a fast load never flashes
  them (§4.7); the word of the day only appears in the placeholder when the URL carries no filter that would hide it.
- Re-summaries reach the site (D-036, found while clearing the hedged headlines): a second summary for a revision that is
  already translated used to stop at `review_summary`, because the translate/annotate key is per revision and the
  enqueue was a no-op — five faithful v5 headlines passed review and never replaced the live "Allegedly"/"Author
  Argues" ones. When that earlier stage job has succeeded, `review_summary` now enqueues a publish keyed on the new
  summary (`publish:{article}:after-summary:{summary}`); while it is still queued, its own path publishes anyway.
- Used-up reviews are stated (D-036): an article whose summary or translation failed review
  `[review].max_revision_attempts` times has nothing more queued, so the gate no longer calls it "Still being translated
  and checked". The publisher records `review_failed: The translation did not pass review after 2 attempts.` (or
  summary) and moves an `enriching` story to `skipped`; a reprocess or a new version under review makes it work in
  progress again.
- Skip reasons stick (D-036): when the publisher holds a story that is already `skipped` (a daily_cap item re-run by
  hand, say), it keeps the reason it was skipped for instead of overwriting it with "Still being translated and
  checked". One-off repair the same day: 232 stories screened below the threshold on 2026-11-29 under the old
  link-card route, then quietly withdrawn to `enriching` when ADR 0005 came in, were set to `skipped` with their
  screen reason; they never had a summary or a job queued.
- The front-page lead (D-036, owner: "How to Make GDN2 More Stable? (Part 2)" led — "not interesting … too
  technical … too short"). Three causes, three fixes:
  - **Choice.** The lead ranked by the screen score alone, and depth/originality/evidence reward a rigorous
    specialist derivation. Screen **v3** adds `lead_appeal` (0–1: would a curious, technically literate reader who is
    not a specialist in the sub-field want this as the day's one lead story; math-heavy derivations, part N of a
    series, tutorials, changelogs, briefs and roundups score low). It is stored in `article_scores.dimensions` but
    is not one of the score weights, so columns rank as before. The four development rungs of the lead ladder
    now need `[ranking].top_pick_min_appeal` (0.6) and `top_pick_min_chars` (1,500 source characters) and rank by
    decayed score × lead_appeal; the last, pre-D-034 rung is unchanged so a quiet day still has a lead. The
    published card carries `lead_appeal` and `body_chars` so the lead query still reads only public docs.
    Already-published stories of the last 8 days were re-scored once with the v3 prompt (only `lead_appeal`
    written).
  - **Length.** kexue.fm's feed ships the opening of each post and a `[...]` link, and its pages answer non-browsers
    with a 403 cookie challenge, which we do not get around. The teaser was extracted as `full_text`, so all ten
    kexue.fm stories on the site were ~500-character openings presented as full translations. A feed body that
    ends in a "more" marker and is under 2,000 characters is now a teaser: extraction reads the page instead, and
    when the page is unreadable or no longer than the teaser, the teaser is stored as `feed_excerpt`. Under the
    full-translation policy an excerpt is skipped at screening (`excerpt_only`, no model call), and the gate takes
    a live one down to `skipped` with "Only the opening of this article could be read…". kexue.fm stays enabled
    so a readable page is used if the site ever allows it; until then it publishes nothing.
  - **LaTeX.** TeX in the text (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`) is rendered with KaTeX 0.19.1 (DOM built by
    `katex.render`, `trust: false`, no HTML injection); display formulas scroll inside the column on phones.
- Trends start collapsed (owner, 2026-12-02: "we 100% must not have the first trend be expanded by default"). No theme
  is open on load at any width; `?t=`/`#id` links still open theirs. A second click closes the open theme on the
  split layout too, and the empty pane says "Choose a trend to see what the sources are saying and the articles
  behind it." The loading skeleton follows: no black first row, one hint-width bar in the pane.
- Word card head (owner): the bookmark sits beside the × on phones instead of centred between the headword and the
  × (`.headline` takes the free space).
- Truncation sweep (D-036, owner: "check all of the stories"): of 504 published stories, 74 looked short or ended in
  "…". OSCHINA (27): its news pages are a JavaScript shell, so every story was the feed's ~180-character summary
  (`feed_excerpt`) — the excerpt rule takes them all down. kexue.fm (10): teasers, as above. ranchen.org (9): the
  article was whole, but its "继续阅读 / 全部内容" block of teaser cards survived at the end — 继续阅读/繼續閱讀 is now a
  related-content heading (last third only). iThome Taiwan, Solidot and INSIDE: genuinely short news items, kept.
- DNS outages never kill jobs (D-036, owner: "make them more robust"). On 2026-12-02 a CoreDNS restart made six jobs
  (five source polls, one name profile) use all five retries in about seven minutes and die with "Temporary failure
  in name resolution". When `EAI_AGAIN` appears anywhere in a failure's exception chain, the runner now files it as
  `outage`: re-queued in 5 minutes without using an attempt, for as long as the resolver stays down. "Name or service
  not known" (`EAI_NONAME`, the site's own domain is gone) stays an ordinary transient failure that can die.

## D-037: Public repo and public site — sources whose terms forbid translation are dropped (owner, 2026-12-02)

- The repo is prepared to go public and the site is public at chinese-ai.news. An audit (12 read-only auditors plus
  gitleaks and trufflehog over every commit) found no credentials in the tree or history.
- Rights (owner: "I want full translations… I don't want summary only"): the site keeps publishing full translations
  only, with no summary/link fallback. Sources whose own terms forbid reprinting or derivatives are not used: kexuefm and
  ruanyifeng (CC BY-NC-ND), qbitai and diygod (禁止转载 / 未经授权不得转载), sspai and ithome_tw (no republication), and
  techorange_tw (all rights reserved, no permission). Each was lowered to `link_only` and disabled through the audited
  rights path, which withdrew its 154 published stories. The basis label `owner_private_tailnet` is now
  `owner_accepted` (the owner checked that source's terms). A test keeps any source with forbidding terms disabled.
- Private infrastructure leaves the repo: no default Collective URL (`CAIN_LLM_BASE_URL` must be set), no tailnet
  hostname, kubectl context, cluster paths or neighbouring apps' secret names in docs or skills. The deploy skill reads
  cluster specifics from a gitignored `local.md`. `docs/SOURCES.md` is gone — each source's terms notes live in
  `server/config/sources.yaml`.
- Hardening that ships with it: admin responses are `private, no-store`; the fetcher blocks every non-global address
  (including 100.64.0.0/10); an admin "check source" with private addresses allowed no longer leaves that switch on;
  `CAIN_SESSION_SECRET` has no default; CI permissions are per job and every action is pinned by commit; the image
  carries only the docs it reads. Licence: Apache-2.0.


## D-038: Full translations only — summary_only and excerpt modes removed (owner, 2026-12-02)

- Owner decision (verbatim): "I want full translations. I don't want to even support summary only."
- The only rights modes are now `full` (publish a complete, reviewed translation of the whole article) and
  `link_only` (the source is off or taken down: nothing of its articles is published). `summary_only` and `excerpt`
  are gone from `admin.service.RIGHTS_MODES`, from the publication gate, from the projection, from the translation
  scope choice and from the admin API; `sources.rights_mode` defaults to `link_only`, so a newly registered source
  publishes nothing until an editor has checked its terms and raised it to `full`.
- The gate's publishable decisions always have `mode = 'full'`; what used to be
  `[publication].require_full_translation` is now the rule rather than a switch (`gate._incomplete_cause` behaves as
  if it were always on). `require_summary` stays a config switch — a full article still carries a reviewed TL;DR —
  and so does the `max_chars` throughput guard. `sources.max_excerpt_chars` keeps existing as an unused column: no
  schema churn for a field nothing reads.
- A takedown is `rights_mode = link_only` **plus** disabling the source through the audited rights path
  (`POST /api/admin/sources/<id>/rights` → `publish.withdraw.revoke_source_rights`), which withdraws every published
  article under it. Rollback refuses a snapshot whose mode is not a current one, so a card published before this
  decision cannot be brought back.
- Migration `0007_full_only.sql` maps every `summary_only`/`excerpt` row in `sources` and `article_revisions` to
  `link_only`, replaces the `sources` CHECK constraint and sets the new column default. Published
  `publication_snapshots` rows and their `public_doc` are left as they are: the daily `reconcile` sweep revalidates
  every live snapshot under a `link_only` source, and the gate takes those stories down quietly.
- Consequence for the pipeline: only `full` sources are fetched, translated and annotated. The `extract` stage never
  reads a `link_only` source's page, so its text is not even stored; `screen`/`review_summary` route nothing below
  `full`; retention prunes the stored text of `link_only` revisions after `[retention].raw_text_days`.
