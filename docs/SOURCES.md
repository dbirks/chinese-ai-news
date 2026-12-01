# Source discovery and integration

Candidate list, not a verified active feed registry. Do not assume a homepage is an RSS endpoint or that publicly accessible text may be republished. Validate exact feed URLs, access terms and rights before enabling.

## Candidate verification report (2026-11-28)

All candidates below were checked live on `2026-11-28` using `User-Agent: ChineseAINewsBot/0.1` with polite per-host delays (>= 2 s), `robots.txt` inspection, feed parsing (`feedparser`), or server-rendered HTML selector verification (`selectolax.lexbor.LexborHTMLParser`).

Summary: **19 enabled sources** in [`server/config/sources.yaml`](../server/config/sources.yaml) — 16 native RSS/Atom feeds and 3 `html_list` endpoints — spread across all four sections (`models_research`: 4, `voices`: 4, `open_source`: 6, `industry_society`: 5), including 3 Traditional-Chinese (`zh-Hant`) Taiwan outlets, 1 diaspora Chinese outlet, and 7 independent personal blogs.

| ID | Name | Type | Section | Method | Result | Rights / Terms Note | Enabled | Reason (if no) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `kexuefm` | Scientific Spaces / 科学空间 | `independent_blog` | `models_research` | `rss` | 200 OK; 10 items; newest `2026-11-28`; excerpt (~778 chars); dates 10/10 | CC BY-NC-ND 2.5 CN; `robots.txt` 200 empty (`/feed` & `/archives/*` 200; `/` gave 403 on repeat) | yes | — |
| `meituan_tech` | Meituan Tech Team / 美团技术团队 | `lab` | `models_research` | `rss` | 200 OK; 10 items; newest `2026-11-26`; full (~18,672 chars); dates 10/10 | No explicit license; `/robots.txt` returns VuePress HTML fallback; `summary_only` | yes | — |
| `bytedance_seed` | ByteDance Seed / 字节跳动 Seed | `lab` | `models_research` | `html_list` | 200 OK (`/zh/research`); 5 items; newest `2026-11-09`; `YYYY.MM.DD` dates | `© 2026 Bytedance Seed`; `robots.txt` `Allow: /`; no RSS (`rss.xml` returns HTML) | yes | — |
| `qbitai` | QbitAI / 量子位 | `journalism` | `models_research` | `rss` | 200 OK; 10 items; newest `2026-11-28`; short excerpt (~21 chars); dates 10/10 | `© 北京极客伙伴科技有限公司` (all rights reserved); `robots.txt` disallows `/wp-admin/` only | yes | — |
| `ruanyifeng` | Ruan Yifeng / 阮一峰的网络日志 | `independent_blog` | `voices` | `rss` | 200 OK (`atom.xml`); 3 items; newest `2026-11-27`; full (~14k chars); dates 3/3 | CC BY-NC-ND 3.0 CN; `robots.txt` 200 empty | yes | — |
| `chinadigitaltimes` | China Digital Times / 中国数字时代 | `journalism` | `voices` | `rss` | 200 OK; 7 items; newest `2026-11-28`; full (~6,673 chars); dates 7/7 | `robots.txt` `*` `Allow: /`, `Content-Signal: search=yes,ai-train=no,use=reference`; CDT originals free w/ attribution, archived works retain author copyright | yes | — |
| `baoyu` | Baoyu / 宝玉的分享 | `independent_blog` | `voices` | `rss` | 200 OK; 50 items; newest `2026-10-20`; excerpt (~65 chars); dates 10/10 | Exclusive WeChat license stated in footer; `robots.txt` `Allow: /`; `zh-Hans` + occasional `en` | yes | — |
| `sspai` | Sspai / 少数派 | `community` | `voices` | `rss` | 200 OK; 10 items; newest `2026-11-28`; excerpt (~126 chars); dates 10/10 | Author copyright, exclusive to sspai; `robots.txt` allows `/feed` and `/post/*` | yes | — |
| `dfine` | Gezi / 阁子 (`dfine.tech`) | `independent_blog` | `open_source` | `rss` | 200 OK; 20 items; newest `2026-11-20`; full (>11k chars); dates 10/10 | `© 1992–2026 dfine`; `robots.txt` `Allow: /` (also allows AI crawlers) | yes | — |
| `codingnow` | Cloud Wind / 云风的 BLOG | `independent_blog` | `open_source` | `rss` | 200 OK; 15 items; newest `2026-11-20`; full (~3,823 chars); dates 10/10 | No explicit license; `robots.txt` 404 (unrestricted); `summary_only` | yes | — |
| `phodal` | Phodal | `independent_blog` | `open_source` | `rss` | 200 OK; 20 items; newest `2026-10-30`; excerpt (~90 chars); dates 10/10 | No explicit license; `robots.txt` 404 (unrestricted); `summary_only` | yes | — |
| `diygod` | DIYgod | `independent_blog` | `open_source` | `rss` | 200 OK; 5 items; newest `2026-10-20`; full (~20,763 chars); dates 5/5 | `© 2026 DIYgod，禁止转载，转发需注明出处`; `robots.txt` `Allow: /`; strict `summary_only` | yes | — |
| `oschina` | OSCHINA / 开源中国 | `community` | `open_source` | `rss` | 200 OK; 50 items; newest `2026-11-27`; excerpt (~178 chars); dates 10/10 | `robots.txt` allows `/news/` and `/news/rss` | yes | — |
| `hellogithub` | HelloGitHub | `community` | `open_source` | `rss` | 200 OK; 128 items; newest `2026-11-27`; excerpt (~152 chars); dates 10/10 | `© 2026 HelloGitHub`; `robots.txt` `Allow: /` (images/wp-* disallowed) | yes | — |
| `ithome_tw` | iThome Taiwan | `journalism` | `industry_society` | `rss` | 200 OK; 10 items; newest `2026-11-28`; full (~5,407 chars); dates 10/10 | `© 電週文化事業`; `robots.txt` `Crawl-delay: 10`, `Content-Signal: search=yes, ai-input=yes, ai-train=no`; allows search & citation w/ attribution | yes | — |
| `inside_tw` | INSIDE / 硬塞的網路趨勢觀察 | `journalism` | `industry_society` | `rss` | 200 OK; 10 items; newest `2026-11-28`; full (~3,626 chars); dates 10/10 | `robots.txt` `*` `Allow: /` (training bots disallowed); `summary_only` | yes | — |
| `techorange_tw` | TechOrange / 科技報橘 | `journalism` | `industry_society` | `rss` | 200 OK; 20 items; newest `2026-11-28`; full (4–7k chars); dates 10/10 | `© 2026 流線傳媒股份有限公司 All rights reserved.`; `robots.txt` `Allow: /` | yes | — |
| `huxiu` | Huxiu Frontier Tech / 虎嗅 | `journalism` | `industry_society` | `html_list` | 200 OK (`/channel/105.html`); 12 items; relative times (`4小时前`) | `© 虎嗅网`; `robots.txt` allows `/channel/` & `/article/` | yes | — |
| `zhidx` | Zhidx / 智东西 | `journalism` | `industry_society` | `html_list` | 200 OK (`/p/category/人工智能`); 15 items; newest `11-27` | `© 2014-2026 zhidx.com All Rights Reserved`; `robots.txt` disallows `/feed/`, allows `/p/` | yes | — |
| `v2ex_ai` | V2EX (openai node) | `community` | `open_source` | `rss` | 200 OK; 50 items; newest 2026-12-01; excerpts (checked 2026-12-01) | `robots.txt` allows `/feed/`; forum rule forbids members posting AI-generated content & full reposts | yes | D-035, owner request; AI node only (the screener drops thin threads) |
| `solidot` | Solidot / 奇客资讯网 | `community` | `industry_society` | `rss` | 200 OK; 20 items; newest 2026-12-01; excerpts (checked 2026-12-01) | `© solidot.org`; `robots.txt` `Allow: /` | yes | D-035, owner request |
| `juejin` | Juejin / 掘金 | `community` | `open_source` | `rss` | 200 OK; 20 items; newest `2026-11-28`; short excerpt (~90 chars) | `robots.txt` allows `/rss` | no | Deferred; mixed-quality UGC posts compared to curated engineering blogs |
| `geekpark` | GeekPark / 极客公园 | `journalism` | `industry_society` | `rss` | 200 OK (`/rss`); 30 items; newest `2026-11-28`; full (~7,521 chars) | `© 2009-2026 北京前沿极客管理咨询有限公司`; homepage `/` returned 403 while `/rss` & articles returned 200 | no | Deferred backup (5 `industry_society` sources already enabled; `/` 403 warrants caution) |
| `leiphone` | Leiphone / 雷峰网 | `journalism` | `industry_society` | `rss` | 200 OK (`/feed`); 20 items; newest `2026-11-28`; excerpt/full | `Copyright © 2011-2026 雷峰网`; `robots.txt` allows `/feed` | no | Deferred backup (`huxiu` and `zhidx` already selected for mainland AI journalism) |
| `ifanr` | ifanr / 爱范儿 | `journalism` | `industry_society` | `rss` | 200 OK; 20 items; newest `2026-11-28`; full (~3,874 chars) | `robots.txt` `Allow: /` | no | Deferred; broad consumer gadgets/cars focus rather than AI/software core |
| `technews_tw` | TechNews / 科技新報 | `journalism` | `industry_society` | `rss` | 200 OK; 40 items; newest `2026-11-28`; short excerpt (~65 chars) | `© 2013-2026 TechNews Inc. All rights reserved.` | no | Deferred backup (`ithome_tw`, `inside_tw`, `techorange_tw` already provide 3 `zh-Hant` feeds) |
| `techbang_tw` | T客邦 | `journalism` | `industry_society` | `rss` | 200 OK (FeedBurner); 12 items; newest `2026-11-28`; full (~2,682 chars) | PChome/Cite Media copyright | no | Deferred; consumer gaming/hardware tilt and FeedBurner dependency |
| `twreporter` | The Reporter / 報導者 | `journalism` | `industry_society` | `rss` | 200 OK (`/a/rss2.xml`); 10 items; newest `2026-11-26` | `robots.txt` explicitly prohibits automated scraping, TDM, and any AI/LLM/ML use | no | `robots.txt` forbids automated scraping and AI/LLM processing without written license |
| `reorx` | Reorx's Forge | `independent_blog` | `voices` | `rss` | 200 OK; 51 items; newest `2026-02-11`; full (~8,430 chars) | `robots.txt` `Allow: /` | no | Recent 2026 posts are all in English rather than Chinese |
| `lutaonan` | Randy's Blog | `independent_blog` | `voices` | `rss` | 200 OK; 64 items; newest `2026-06-10`; full (~2,884 chars) | `© 2025 Randy`; `robots.txt` `Allow: /` | no | Broken item `<link>` URLs in feed (`/blog/undefined`) |
| `leemeng` | LeeMeng | `independent_blog` | `models_research` | `rss` | 200 OK (`feeds/all.atom.xml`, 6.3 MB); 47 items; newest `2021-01-25` | `© Copyright LeeMeng 2023` | no | Inactive/archival blog (no posts since 2021) |
| `qwen` | Qwen Blog | `lab` | `models_research` | `rss` | Legacy `qwenlm.github.io/blog/index.xml` 200 OK; newest `2025-09-23` | `© Qwen Team`; `qwen.ai/robots.txt` `Allow: /` | no | Legacy feed stale since 2025-09-23 & mostly English; new `qwen.ai/blog` is a JS SPA (0 links) |
| `jiqizhixin` | Synced / 机器之心 | `journalism` | `models_research` | `none` | `/rss` returns 200 HTML; `/articles` returns 6.9 KB HTML with 0 article links | `robots.txt` allows `/` except `/cable` | no | Not feasible: JS-rendered SPA with no working RSS feed; still no feed on 2026-12-01 |
| `baai` | BAAI Community / 智源社区 | `research` | `models_research` | `none` | `/feed` & `/rss` 404; homepage 18 KB HTML with 11 nav links | `robots.txt` `Allow: /` | no | Not feasible: JS-rendered SPA with no RSS feed |
| `36kr` | 36Kr / 36氪 | `journalism` | `industry_society` | `none` | Homepage & `/feed` return identical 25 KB challenge/script page (0 links) | — | no | Not feasible: anti-bot / JS challenge; 2026-12-01: `/feed` still a challenge page, only `/feed-newsflash` (2-line flashes, mostly non-AI) works — not added |
| `latepost` | LatePost / 晚点 | `journalism` | `industry_society` | `none` | Homepage 200 HTML | `robots.txt`: `User-agent: * Disallow: /` | no | Disallowed by `robots.txt` (`Disallow: /`) |
| `caixin` | Caixin / 财新 | `journalism` | `industry_society` | `none` | `/rss/` returns 200 HTML (not XML); site is subscription-paywalled | `robots.txt` disallows GPTBot/CCBot | no | Not feasible: no RSS feed and subscription paywall |
| `bnext_tw` | BusinessNext / 數位時代 | `journalism` | `industry_society` | `none` | `/rss` 404; `/articles` 255 KB HTML | `robots.txt` `Allow: /` | no | Deferred; main article stream is JS-hydrated (only 3 sidebar links in raw HTML) |
| `matters` | Matters.town | `community` | `voices` | `none` | `/rss` 404; homepage 247 KB HTML | `robots.txt` uses Cloudflare Content-Signal | no | No native site-wide RSS feed verified |
| `52nlp` | 52NLP / 我爱自然语言处理 | `independent_blog` | `models_research` | `none` | `RemoteProtocolError` on `/feed` | `robots.txt` disallows `/feed/` | no | Connection reset by server and `/feed/` disallowed in `robots.txt` |
| `deepseek` | DeepSeek (`deepseek.com` / `api-docs.deepseek.com`) | `lab` | `models_research` | `none` | Product landing page & API docs; no RSS/blog list | `© 2026 DeepSeek` | no | No native blog RSS or news list page on main domain |
| `moonshot` | Moonshot AI (`moonshot.cn`) | `lab` | `models_research` | `none` | Product landing page; no RSS/blog list | `© 2023–2026 Moonshot AI` | no | No native blog RSS or news list page on main domain |
| `minimax` | MiniMax (`minimax.cn`) | `lab` | `models_research` | `none` | Product landing page; no RSS/blog list | `© 上海稀宇科技有限公司 2026` | no | No native blog RSS or news list page on main domain |
| `hunyuan` | Tencent Hunyuan (`hunyuan.tencent.com`) | `lab` | `models_research` | `none` | 6.3 KB JS SPA shell (0 links, 0 body text) | — | no | Not feasible: JS-rendered SPA with no RSS feed |
| `vonng` | Vonng Cloud Notes / 老冯云数 (AI column) | `independent_blog` | `voices` | `rss` | 200 OK; 50 items; newest 2026-12-01; excerpts (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `lukefan` | Old Fan's Stories / 老范讲故事 | `independent_blog` | `voices` | `rss` | 200 OK; 10 items; newest 2026-12-01; full (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `wakaja` | WAKAJA long-form notes | `independent_blog` | `voices` | `rss` | 200 OK; 65 items; newest 2026-12-01; excerpts (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `ranchen` | Ran Chen / 陈然 | `independent_blog` | `voices` | `rss` | 200 OK; 100 items; newest 2026-11-25; excerpts (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `charlestar` | Charlestar | `independent_blog` | `voices` | `rss` | 200 OK; 10 items; newest 2026-11-26; full (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `futureaitw` | AI Observation Diary / AI觀察日記 (Substack) | `independent_blog` | `voices` | `rss` | 200 OK; 20 items; newest 2026-11-26; full (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `erishen` | Erishen | `independent_blog` | `voices` | `rss` | 200 OK; 10 items; newest 2026-11-22; excerpts (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `innei` | Innei | `independent_blog` | `voices` | `rss` | 200 OK; 10 items; newest 2026-11-29; excerpts (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `qiaomu` | Qiaomu / 向阳乔木 | `independent_blog` | `voices` | `rss` | 200 OK; 50 items; newest 2026-11-19; full (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `fankai` | Fan Kai on AI / 范凯说AI | `independent_blog` | `voices` | `rss` | 200 OK; 20 items; newest 2026-11-24; full (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `raymondhouch` | Raymond Houch / 雷蒙 | `independent_blog` | `voices` | `rss` | 200 OK; 10 items; newest 2026-11-29; full (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `zoe_im` | Zoe | `independent_blog` | `voices` | `rss` | 200 OK; 20 items; newest 2026-11-04; excerpts (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `xindoo` | XINDOO's Blog / XINDOO的博客 | `independent_blog` | `voices` | `rss` | 200 OK; 100 items; newest 2026-11-30; excerpts (checked 2026-12-01) | personal blog; `robots.txt` allows the feed for `*`; owner_private_tailnet (ADR 0005) | yes | D-035 |
| `echovic` | Qingyun's Blog / 青雲的博客 | `independent_blog` | `voices` | `rss` | 200 OK but 9.4 MB full-text feed | personal blog; robots allows `*` | no | Over the fetcher's 5 MB response cap |

Discovery resources referenced: `github.com/timqian/chinese-independent-blogs`, `github.com/ginobefun/BestBlogs` (note: WeChat-scraped `wechat2rss.bestblogs.dev` feeds were intentionally excluded in favor of native feeds), and `github.com/DIYgod/RSSHub`.

### How to add a source

To propose or onboard a new source, add its entry to [`server/config/sources.yaml`](../server/config/sources.yaml) with `enabled: false` first, verify its feed or `html_list` selectors, `robots.txt` policy, and copyright/terms notes, and run `uv run cain sources check <id>` (planned ops CLI command; see `docs/ARCHITECTURE.md`) before flipping `enabled: true`.

## Source registry fields

Stable source ID, names, homepage, language/script, location if evidenced, source type, ownership/affiliation, approved endpoints, fetch adapter, poll interval, timezone, rights basis and allowed uses, robots/terms review, access limits, status, last successful fetch, errors, next due time, review date, and reviewer notes. Rights unknown means no full public republication; independently assess whether summary processing itself is allowed.

## Validation protocol

1. Confirm identity and canonical homepage. Prefer native RSS/Atom, documented APIs and permitted access; RSSHub only when authorized and operationally reliable.
2. Check recent items, timestamps, redirects, canonical URLs, duplicates, encoding, completeness and article extraction. Record sample size and actual outcomes.
3. Check terms, robots policy, rate limits, copyright/licensing and permissions for storing, sending to a model, translating and publishing.
4. Assess editorial value using a sample of recent articles; note affiliations, source originality and coverage gaps rather than assigning a political loyalty score.
5. Enable only after review. Poll conditionally with ETag/Last-Modified when possible; back off on errors. Do not bypass authentication, paywalls or anti-bot restrictions.
6. Recheck health and rights; pause sources when access changes. Record new discoveries in a review queue, not an uncontrolled crawler.

Default cadence: hourly for active news/labs/community feeds, 4–6 hours for independent blogs, 12 hours for newsletters, daily candidate discovery and health review. Adjust according to source policy and actual activity.

WeChat Official Accounts and Zhihu deserve separate feasibility research; Weibo/Jike later. Bilibili/Douyin and other multimedia are deferred. No integration listed here has been live-tested as part of repository initialization.
