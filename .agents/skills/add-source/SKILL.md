---
name: add-source
description: Add, verify and enable a new Chinese-language source (RSS/Atom feed or polite HTML list page) in the registry, including the ADR 0005 rights basis live sources now carry. Use when asked to add a blog, outlet, lab or community to the site, when a source's rights need recording or changing, or when a source stops working and needs a new feed URL or selectors.
---

# Add a source

Sources live in `server/config/sources.yaml` (the seed registry) and the `sources` table. Rights are per source
(`rights_mode` = the ceiling on anything public from that source, `rights_basis` = why).

**ADR 0005 (owner decision, 2026-11-28): live sources are added with `rights_mode: full` and
`rights_basis: owner_private_tailnet`.** The site is private and tailnet-only, and the owner accepted the copyright
question for that deployment on the record — every article links back prominently to its original. The consequence is
load-bearing: with `[publication].require_full_translation = true`, **a source below `full` produces nothing you can
see.** Its stories are never translated, never annotated and never published; if a story from that source was already
live, the next publish run takes it down. `summary_only` is no longer "a quieter card" — under the shipped policy it is
"not on the site".

If the site is ever made public, revisit this per source (permission, explicit license, or ADR 0004 summary/link mode
with `require_full_translation = false`). The rights machinery — per-source `rights_mode`, the gate, withdrawal — is
unchanged, so reverting is a config change, not a rewrite.

Record what you find either way: robots, licence, copyright line and any `no-AI-training` signal belong in `terms_notes`,
because they are what a later reviewer needs to re-assess the decision.

## Steps

1. **Find the feed.** Look for `<link rel="alternate" type="application/rss+xml|atom+xml">`, `/feed`, `/rss`, `/atom.xml`,
   `/index.xml`. Check it with
   `curl -sSL -A "ChineseAINewsBot/0.1" -m 20 -o /dev/null -w "%{http_code} %{content_type}\n" <url>`.
2. **Check robots and terms.** `curl -s <origin>/robots.txt`. The path must be allowed for `*` / `ChineseAINewsBot`.
   Note any license (CC BY-NC-SA etc.) and the site's copyright line. Paywalls, logins, JS-only pages or anti-bot
   challenges are out of scope: record them as not feasible in `docs/SOURCES.md`.
3. **No feed?** Use the `html_list` adapter with CSS selectors (selectolax lexbor):
   `{"list_url", "item", "link" (or "self" when the item is the <a>), "title", "date", "date_attr", "date_format", "tz"}`.
4. **Add the yaml entry** (copy an existing one; `id` is a permanent lowercase slug). Set `section_hint`,
   `source_type`, `poll_interval_s` (3600 news/labs/community, 14400–21600 blogs, 43200 newsletters), `rights_mode:
   full`, `rights_basis: owner_private_tailnet` (ADR 0005 — see the note above; use `license:<id>` or `permission:<ref>`
   in `rights_basis` when the site has an actual grant), `attribution`, `terms_notes`. Leave `max_excerpt_chars: 0`
   (only an `excerpt` source uses it) and `allow_model_processing: true` unless the owner says otherwise — a `false`
   there means the translate stage refuses the article and it dies as a `rights` error. Start with `enabled: false`.
   `rights_mode: summary_only` / `link_only` are still valid values (and what a future public deployment returns to);
   under the shipped completeness policy they simply do not produce a page.
5. **Dry-run the adapter**: `cd server && uv run cain sources sync && uv run cain sources check <id> --json`
   → item count, newest date, sample titles. Fix selectors until titles and dates look right.
6. **Enable**: set `enabled: true` in yaml, `uv run cain sources sync`, then `uv run cain sources poll <id>` and watch
   `uv run cain jobs list --json` / `uv run cain sources show <id> --json` for a successful poll. Then be honest about
   what "working" means now: a new item has to clear `screen → summarize → review_summary → translate →
   review_translation → annotate → publish` before it appears. `uv run cain articles list --json` shows where it is; a
   story that never appears was either `skipped` (`too_long` — over `[publication].max_chars`, shipped 20 000 chars —
   or below `enrich_min_screen` / over the daily cap) or is still `enriching`.
7. **Record it** in the table in `docs/SOURCES.md` (method, result, rights note, date checked). Commit both files.

In production the same yaml is baked into the image and synced by `cain bootstrap` on deploy; you can also add a
source live from `/admin` → Sources, and change a source's ceiling from that source's page (`POST
/api/admin/sources/<id>/rights`; an upgrade requires a `rights_basis` other than `unknown`). Lowering a ceiling under
ADR 0005 takes its stories down rather than downgrading them to cards — see the RUNBOOK.
