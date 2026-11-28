---
name: add-source
description: Add, verify and enable a new Chinese-language source (RSS/Atom feed or polite HTML list page) in the registry. Use when asked to add a blog, outlet, lab or community to the site, or when a source stops working and needs a new feed URL or selectors.
---

# Add a source

Sources live in `server/config/sources.yaml` (the seed registry) and the `sources` table. Rights default to
`summary_only`: we publish links, metadata and our own summaries, never the full text, unless an explicit license or
permission says otherwise (spec RIGHTS-01..03).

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
   summary_only`, `rights_basis: public_feed_summary`, `attribution`, `terms_notes`. Start with `enabled: false`.
5. **Dry-run the adapter**: `cd server && uv run cain sources sync && uv run cain sources check <id> --json`
   → item count, newest date, sample titles. Fix selectors until titles and dates look right.
6. **Enable**: set `enabled: true` in yaml, `uv run cain sources sync`, then `uv run cain sources poll <id>` and watch
   `uv run cain jobs list --json` / `uv run cain sources show <id> --json` for a successful poll.
7. **Record it** in the table in `docs/SOURCES.md` (method, result, rights note, date checked). Commit both files.

In production the same yaml is baked into the image and synced by `cain bootstrap` on deploy; you can also add a
source live from `/admin` → Sources.
