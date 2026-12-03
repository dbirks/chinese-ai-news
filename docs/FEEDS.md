# Public syndication feeds

Design for `/feed.xml` and friends (owner ask: "so other people can scrape me"). Implemented in
`server/src/cain/api/syndication.py`; data comes only from current publication snapshots via
`cain.api.feeds.latest()` — same allowlist rule (API-01) as the JSON API: published, non-withdrawn,
non-suppressed stories only.

## URLs

| Feed | Atom | RSS 2.0 |
| --- | --- | --- |
| Site-wide latest | `/feed.xml` | `/rss.xml` |
| Section | `/feeds/<section>.xml` | `/feeds/<section>.rss` |

Sections: `models_research`, `voices`, `open_source`, `industry_society` (404 otherwise; `voices`
uses the same personal-blog rule as the API, D-034). Every feed is announced with
`<link rel="alternate">` autodiscovery in `web/index.html` — readers/agents find feeds without
guessing URLs (rssboard.org/rss-autodiscovery; specification.website feed-discovery). People find
them on the `/feeds` page (`web/src/pages/FeedsPage.tsx`, linked from the footer); keep its `FEEDS`
list in step with the server routes. In dev, `web/vite.config.ts` proxies the feed URLs to the API.

Wiring: `app.include_router(syndication.router)` must run **before** `_mount_spa(app)` in
`create_app()` (next to the `public` router), otherwise the SPA catch-all `/{full_path:path}`
serves index.html for feed URLs.

## Formats: Atom primary, RSS 2.0 mirror

Research is consistent that RSS 2.0 remains the format aggregators auto-detect and every tool
parses, while Atom has cleaner id/date semantics, and that serving both is low-cost and covers all
audiences (brevofeed.com/how-to/rss-vs-json-feed; imajes.info/publishing/rss-atom-and-json-feed;
roastmyopsec.com/blog/rss-vs-atom-for-security-blogs). So: Atom as the canonical document, a
byte-equivalent RSS 2.0 mirror of the same items. JSON Feed skipped for now — a thin extra
surface; add later if requested.

## Item contents

- Title: English headline. Link + GUID/id: absolute URL of **our** article page
  (`{public_base_url}/a/<id>`) — permalinks are stable ids (RSS best-practices profile §4.1).
- Content (`atom:content` / `description` + `content:encoded`): teaser bullets as escaped HTML
  paragraphs, then a fixed attribution footer:
  *"«Title» was originally published by «source name» at «original_url». Read the full English
  translation at chinese-ai.news."* Full translation text is deliberately **not** embedded:
  rights ceilings (RIGHTS-02/ADR 0004) keep most items `summary_only`, and segments/revisions are
  off-limits in public responses (AGENTS.md); the footer keeps attribution intact when
  aggregators republish the summary (kraft.blog/2013/12/rss-right-republish).
- `<link rel="related" href="original_url">`, `atom:source` with the original outlet name/homepage,
  dc:creator = our site (we are the translator/publisher), categories: section + topics, `updated`
  = discovered/published time (last time the document could change).

## Limits, dates, caching

- 100 items per feed (`syndication.FEED_LIMIT`), newest first: about a day of new stories, so a
  reader that polls daily misses nothing. Two keyset pages of `feeds.LIMIT_MAX`.
- HTTP: `Content-Type: application/atom+xml; charset=utf-8` / `application/rss+xml; charset=utf-8`,
  `Cache-Control: public, max-age=600` (pipeline cadence is ~15 min; conditional GET makes
  re-polls nearly free — ctrl.blog/entry/feed-caching; feedparser.readthedocs.io/http-etag).
  `ETag` = weak sha256 of the serialized body, `Last-Modified` = newest item time; both honoured
  with `304 Not Modified` (RFC 9110 precedence: If-None-Match wins).
- `<ttl>10</ttl>` / `sy:updatePeriod hourly` as advice only — readers revalidate with ETag, which
  is the authoritative mechanism (NetNewsWire treats server-set cache hints as advisory).
- XML: stdlib `ElementTree`; control chars invalid in XML 1.0 stripped; text fields emitted as
  plain text (no raw HTML from the DB ever passes through).

## Not doing

- **WebSub**: hub dependency, patchy reader support, and we have no push hook in the publish
  path; polling + 304 is adequate (inoreader.com/learn/websub, adammuiz.com/websub-…). Revisit if
  push latency matters.
- **XSLT stylesheet** for browser viewing: Chrome removes XSLT in 158 (indieweb.org/XSLT;
  whatwg/html#11523) — a pretty view would be dead within months; the raw XML page is honest.

## Sources consulted

1. https://brevofeed.com/how-to/rss-vs-json-feed
2. https://imajes.info/publishing/rss-atom-and-json-feed/
3. https://roastmyopsec.com/blog/rss-vs-atom-for-security-blogs
4. https://www.rssboard.org/rss-profile · https://www.rssboard.org/rss-autodiscovery
5. https://www.ctrl.blog/entry/feed-caching/ · https://feedparser.readthedocs.io/en/stable/http-etag.html
6. https://indieweb.org/XSLT · https://github.com/whatwg/html/issues/11523
7. https://www.inoreader.com/learn/websub · https://kraft.blog/2013/12/rss-right-republish/
