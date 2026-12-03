---
name: add-source
description: Add, verify and enable a new Chinese-language source (RSS/Atom feed or polite HTML list page) in the registry, including the ADR 0005 rights basis live sources now carry. Use when asked to add a blog, outlet, lab or community to the site, when a source's rights need recording or changing, or when a source stops working and needs a new feed URL or selectors.
---

# Add a source

Sources live in `server/config/sources.yaml` (the seed registry) and the `sources` table. Rights are per source
(`rights_mode` = the ceiling on anything public from that source, `rights_basis` = why).

**D-038 / ADR 0005 (owner decisions): the public site publishes full translations only.** There are two rights modes,
`full` and `link_only`; `summary_only` and `excerpt` no longer exist. Live sources are added with
`rights_mode: full` and `rights_basis: owner_accepted` — only after you have read the source's terms. **Check the terms
first:** if the site says no reprinting / no republication without permission (版权所有，禁止转载 / 未经授权不得转载),
or carries a no-derivatives licence (CC BY-ND, CC BY-NC-ND), do not add it — a translation is a derivative and there is
no summary fallback. Record it as a disabled entry with the reason in `terms_notes` instead. Use `license:<id>` or
`permission:<ref>` as the basis when the site has an actual grant.

A source below `full` produces nothing you can see at all — a `link_only` source's pages are never even fetched.
Lowering a live source to `link_only` takes its published stories down (the audited rights path re-publishes every
article under it).

Record what you find either way: robots, licence, copyright line and any `no-AI-training` signal belong in `terms_notes`,
because they are what a later reviewer needs to re-assess the decision.

## Steps

1. **Find the feed.** Look for `<link rel="alternate" type="application/rss+xml|atom+xml">`, `/feed`, `/rss`, `/atom.xml`,
   `/index.xml`. Check it with
   `curl -sSL -A "ChineseAINewsBot/0.1" -m 20 -o /dev/null -w "%{http_code} %{content_type}\n" <url>`.
2. **Check robots and terms.** `curl -s <origin>/robots.txt`. The path must be allowed for `*` / `ChineseAINewsBot`.
   Note any license (CC BY-NC-SA etc.) and the site's copyright line. Paywalls, logins, JS-only pages or anti-bot
   challenges are out of scope: record them as a disabled entry in `sources.yaml` with the reason in `terms_notes`.
3. **No feed?** Use the `html_list` adapter with CSS selectors (selectolax lexbor):
   `{"list_url", "item", "link" (or "self" when the item is the <a>), "title", "date", "date_attr", "date_format", "tz"}`.
4. **Add the yaml entry** (copy an existing one; `id` is a permanent lowercase slug). Set `section_hint`,
   `source_type`, `poll_interval_s` (3600 news/labs/community, 14400–21600 blogs, 43200 newsletters), `rights_mode:
   full`, `rights_basis: owner_accepted` (ADR 0005 — terms checked, see the note above; use `license:<id>` or
   `permission:<ref>` when the site has an actual grant), `attribution`, `terms_notes`. Don't set `max_excerpt_chars`
   (the column is unused since D-038) and keep `allow_model_processing: true` unless the owner says otherwise — a `false`
   there means the translate stage refuses the article and it dies as a `rights` error. Start with `enabled: false`.
   `rights_mode: link_only` is the other valid value and the column default: a new source publishes nothing until an
   editor has checked its terms and raised it to `full`. The loader rejects `summary_only` / `excerpt` outright.
5. **Dry-run the adapter**: `cd server && uv run cain sources sync && uv run cain sources check <id> --json`
   → item count, newest date, sample titles. Fix selectors until titles and dates look right.
6. **Enable**: set `enabled: true` in yaml, `uv run cain sources sync`, then `uv run cain sources poll <id>` and watch
   `uv run cain jobs list --json` / `uv run cain sources show <id> --json` for a successful poll. Then be honest about
   what "working" means now: a new item has to clear `screen → summarize → review_summary → translate →
   review_translation → annotate → publish` before it appears. `uv run cain articles list --json` shows where it is; a
   story that never appears was either `skipped` (`too_long` — over `[publication].max_chars`, shipped 20 000 chars —
   or below `enrich_min_screen` / over the daily cap) or is still `enriching`.
7. **Record it** in the entry itself: `terms_notes` (rights note, method, result) and `verified_at`. Commit.

In production the same yaml is baked into the image and synced by `cain bootstrap` on deploy; you can also add a
source live from `/admin` → Sources, and change a source's ceiling from that source's page (`POST
/api/admin/sources/<id>/rights`; an upgrade requires a `rights_basis` other than `unknown`). Lowering a ceiling under
ADR 0005 takes its stories down rather than downgrading them to cards — see the RUNBOOK.
