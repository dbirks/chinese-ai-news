# Source discovery and integration

Candidate list, not a verified active feed registry. Do not assume a homepage is an RSS endpoint or that publicly accessible text may be republished. Validate exact feed URLs, access terms and rights before enabling.

## Initial candidates

| Source | Category | Homepage |
| --- | --- | --- |
| 阮一峰 / Ruan Yifeng | Independent tech blog | https://www.ruanyifeng.com/blog/ |
| 苏剑林 / Scientific Spaces | AI/math blog | https://kexue.fm/ |
| 宝玉 / Baoyu | AI and software | https://baoyu.io/ |
| 云风 / Cloud Wind | Engineering blog | https://blog.codingnow.com/ |
| Reorx | Independent development | https://reorx.com/ |
| Phodal | Software architecture | https://www.phodal.com/ |
| DIYgod | Open source | https://diygod.me/ |
| V2EX | Developer community | https://www.v2ex.com/ |
| 智源社区 | AI research community | https://hub.baai.ac.cn/ |
| Solidot | Tech and digital culture | https://www.solidot.org/ |
| HelloGitHub | Project discovery | https://hellogithub.com/ |
| 开源中国 | Open-source community | https://www.oschina.net/ |
| 掘金 | Developer articles | https://juejin.cn/ |
| 机器之心 | AI reporting | https://www.jiqizhixin.com/ |
| 量子位 | AI reporting | https://www.qbitai.com/ |
| 36氪 | Startup reporting | https://36kr.com/ |
| 晚点 LatePost | Interviews and business | https://www.latepost.com/ |
| 虎嗅 | Business and opinion | https://www.huxiu.com/ |
| 极客公园 | Technology reporting | https://www.geekpark.net/ |
| 财新 | Business and investigations | https://www.caixin.com/ |
| 少数派 | Software and culture | https://sspai.com/ |
| DeepSeek | Primary source | https://github.com/deepseek-ai |
| Qwen | Primary source | https://qwenlm.github.io/ |
| Moonshot AI | Primary source | https://github.com/MoonshotAI |
| MiniMax | Primary source | https://github.com/MiniMax-AI |
| ByteDance Seed | Research | https://seed.bytedance.com/ |
| Tencent Hunyuan | Primary source | https://github.com/Tencent-Hunyuan |
| 中国数字时代 | Censorship and social context | https://chinadigitaltimes.net/chinese/ |

Discovery resources: https://github.com/timqian/chinese-independent-blogs, https://github.com/ginobefun/BestBlogs, https://github.com/DIYgod/RSSHub. Related editorial projects: https://chinai.substack.com/ and https://www.chinatalk.media/. Add traditional-Chinese and diaspora perspectives to the candidate pool; distinguish original authors from translated or republished material.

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
