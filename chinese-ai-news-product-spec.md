# Chinese AI News & Mandarin Reading Platform

**Product requirements and implementation handoff**  
**Version:** 0.1 · requirements baseline for engineering and design  
**Prepared:** November 27, 2026  
**Working project name:** Chinese AI News (not final branding)  
**Audience:** Coding agent / technical lead, product owner, and a separate UI/UX design agent  
**Status:** Proposed specification; explicit user direction and recommended implementation defaults are distinguished below.

---

## 0. How to use this specification

Build a self-hostable, bilingual, text-first intelligence and reading platform for discovering Chinese-language AI and technology writing. This document specifies what the system must do, not how the website must look. The implementation should be modular enough to evolve from a personal reading tool into a public editorial aggregator without rewriting the ingestion and content-processing system.

A competent coding agent should use this as the product contract, inspect any existing repository before selecting implementation details, and implement complete vertical slices with tests rather than generate disconnected scaffolding. Where an assumption is necessary, record it in an architecture decision record (ADR) or equivalent. Do not silently substitute a materially different product behavior. If a requirement is blocked by source access, licensing, credentials, or a model provider, build a testable interface and report the blocker rather than claiming that the integration works.

### 0.1 Requirement language and priority

- **MUST**: Required behavior for its assigned release. A failing MUST is a release blocker for that scope.
- **SHOULD**: Recommended default; a departure needs a documented rationale.
- **MAY**: Optional or exploratory behavior.
- **P0**: Core initial product / MVP. **P1**: next meaningful release. **P2**: later expansion. Priorities in this document are proposed, not an instruction to omit P1 forever.
- **Confirmed direction**: Explicitly requested or clearly endorsed by the product owner in the conversation.
- **Proposed default**: A concrete engineering/product choice made here to enable implementation; configurable where appropriate and subject to owner review.
- Requirement IDs are stable references for implementation tickets, tests, and review. Acceptance criteria near the end supplement the requirements; they do not replace them.

### 0.2 Product contract at a glance

| Confirmed direction | Proposed implementation default |
|---|---|
| Chinese-language primary sources, blogs, journalism, and thoughtful opinions | Start with ~20–30 vetted sources, a mixture of feeds, communities, independent blogs, and direct lab announcements |
| Hear people in their own words, without systematically favoring US or Chinese institutional narratives | Separate translation, summary, source claims, editorial context, and factual evidence; expose selection and ranking methodology |
| Hourly-ish, continuously curated news and trending topics | Durable scheduled jobs, frequent incremental processing, hourly trend refresh, no unbounded busy loop |
| TL;DR at the top of articles; summaries also feed trend detection | Structured, versioned summaries and event candidates, with traceable article evidence |
| Faithful translation and a second verification/checking step, visible models and timestamps | Independent stage records, exact provider model IDs, review results, version lineage and controlled publication |
| Dotted underline for useful contextual terms; tap/click on desktop or mobile | Accessible inline annotation trigger with non-hover alternatives; final component design belongs to design agent |
| Context for people's names, cultural expressions, and selected technical terms | Typed annotations with sourced, versioned definitions, person profiles, and context; no unsupported attribution of opinions |
| Save vocabulary for later review; word highlight mode; growing glossary and featured Mandarin word | Local persistence for an anonymous MVP, optional account sync later; learning highlights toggleable and initially restrained |
| Text first, multimedia deferred; visual design delegated | Functional UI contracts, not a visual mockup; RSS/API-first ingestion, social and video connectors later |
| Safeguards and source/translation transparency endorsed | Conservative publication rights gate, translation quality controls, correction flow, source safety, security and operations |

### 0.3 Non-goals

The initial release is not a real-time social network, a comprehensive Chinese web crawler, a video or podcast translation service, a full language course, an automated geopolitical fact-checking authority, or an unrestricted mirror of copyrighted articles. It is not intended to manufacture opposing viewpoints for every article, recommend political conclusions, or claim to represent all Chinese public opinion. No advertising, monetization, public comments, algorithmic personalized political profiling, or compulsory accounts are required in P0.

---

## 1. Product vision and principles

### 1.1 Mission

Reduce the information gap between English-speaking and Chinese-speaking technology communities. Help an English-speaking reader encounter interesting Chinese-language research, engineering writing, industry analysis, interviews, personal blogs, and discussions, understand those materials faithfully, discover writers they want to follow, and gradually learn Mandarin through meaningful context.

The experience should resemble the discovery value of Hacker News and following independent technical bloggers, with a bilingual reading and contextual reference layer. It should not merely summarize English news about China or translate a continuous stream of corporate press releases. A thoughtful, older essay by a little-known engineer may be more valuable than a routine model release.

### 1.2 Intended audience and jobs to be done

Primary persona: an English-speaking AI/software enthusiast who reads Hacker News, follows respected technical bloggers, and wants first-hand Chinese-language perspectives. Secondary personas: a Mandarin learner interested in technology; a bilingual reader who wants to inspect translation quality; and a technically inclined editor operating the site.

The platform should let readers:

1. Catch up on major developments in a few minutes, then drill down into the evidence and original sources.
2. Read an English rendering of an author's argument without losing its tone or qualifications; inspect the original wherever publication is authorized, or open the source directly.
3. Find essays, opinions and independent voices, including thoughtful arguments they may disagree with.
4. Understand a unfamiliar person, idiom, institutional reference, or technical term without leaving the reading flow.
5. Learn and save real Mandarin vocabulary encountered while reading, with an optional highlight mode and a standalone glossary.
6. Discover recurring authors and their body of work; understand who is speaking and in what capacity.
7. Understand why a topic is trending and whether the signal is independent discussion, original reporting, a corporate announcement, or mere repetition.

### 1.3 Editorial principles (normative)

- **ED-01 (P0 MUST)**: Clearly attribute claims and opinions to their actual source. Neither translation nor summary may quietly change the source's stance, sanitize its criticism, intensify it, or add unsupported claims.
- **ED-02 (P0 MUST)**: Distinguish primary-source statements, independently reported information, research claims, personal commentary, community discussion, and AI-generated explanations. A company's blog is a primary source for its claims, not independent proof of them.
- **ED-03 (P0 MUST)**: Preserve uncertainty, qualifiers, satire, rhetorical tone, controversial language, and material omissions in a transparent manner. Do not turn an allegation into a verified fact.
- **ED-04 (P0 MUST)**: Do not reward ideological agreement or punish disagreement in article ranking. Apply comparable evidentiary standards to Chinese, American, and other actors; no forced equivalence where evidence differs.
- **ED-05 (P0 MUST)**: Acknowledge that source availability is not representative of public opinion. Mainland Chinese sources operate under censorship and other institutional constraints; English-language and other sources have their own selection and commercial biases. Show source origin and type, not a simplistic political trust score.
- **ED-06 (P0 MUST)**: Include criticism, failures, workplace culture, censorship, AI safety, and business challenges alongside research achievements and success stories. Do not impose fixed ideological quotas; monitor content diversity and selection bias.
- **ED-07 (P0 MUST)**: Never treat model-generated context or translation verification as a guarantee of objective factual truth. Expose what was checked and what was not.
- **ED-08 (P0 MUST)**: Protect vulnerable authors: do not deanonymize pseudonymous writers, infer sensitive personal attributes, or amplify unnecessary identifying details. Handle removed or sensitive content with editorial review and retention rules.

---

## 2. Product scope and navigation contracts

The design agent determines layout, typography, colors, responsive component patterns, and final naming. Engineering must provide these functional destinations and capabilities; several may share a route or be tabs rather than separate pages.

| Destination | User-visible contract | Priority |
|---|---|---|
| Home / ranked feed | Interesting recent stories, trending section near top, featured Mandarin word, filters and source links | P0 |
| Latest | Reverse chronological items; distinguish original publication date from discovery date | P0 |
| Opinions / Voices | Essays, editorials, interviews with expressed positions, thoughtful commentary, personal blogs; clearly attributed | P0 |
| Article reading page | TL;DR first, reading mode, contextual annotations, source link, provenance and corrections | P0 |
| Trending | Explainable topic/event clusters with recent supporting articles and timestamps | P0 |
| Glossary / Mandarin | Searchable terms, pinyin, senses, usage examples, saved state, featured word | P0 |
| Saved vocabulary / review | Revisit learned words and remove from saved collection | P0 |
| Sources | Public source directory and curation methodology; source categories and scope caveat | P0 |
| People | Public contextual profile and article list for confidently identified authors and subjects | P0 minimal; full directory P1 |
| Search | Search titles, summaries, authors, terms and permitted article text in Chinese/English | P0 basic; semantic P1 |
| Deep Reads / Archive | Long-form interviews, foundational essays, older important writings | P1; P0 via tags/filter |
| Models & Research / Open Source / Industry & Society / Community Pulse | Subject-based collections | P0 tags; dedicated destinations P1 |
| Administration | Source registry, ingest health, review queues, article versions, corrections, costs, trends, vocabulary | P0 minimal functional admin |
| RSS output | Public feed of ranked or latest published items with links, summaries and attribution | P1 (recommended early) |

### 2.1 Feed behavior

- **UX-01 (P0 MUST)**: Feed items expose an English title, original Chinese title when available/allowed, source and author if known, publication date, content type, concise teaser, and destination link. Mark summary-only content as such. Never imply that a summary is a full translation.
- **UX-02 (P0 MUST)**: Provide at least Latest and a ranked/curated view; filtering by type (including Opinion), topic, and source must be supported. Ranked results should have a simple explanation of why selected when available.
- **UX-03 (P0 MUST)**: Group near-duplicate news reports into a story while retaining meaningful independent analyses. Avoid showing five syndicated copies as five top stories. Do not suppress all distinct viewpoints about the same event.
- **UX-04 (P0 MUST)**: Make original-source access possible from every published article. Provide a clearly labeled link and handle inaccessible originals without falsely claiming they are available. Historical/archival content must not appear to be breaking news.
- **UX-05 (P0 SHOULD)**: Support stable shareable article and topic URLs, pagination or cursor-based loading, and filters that persist in the URL where practical.
- **UX-06 (P0 MUST)**: Handle loading, empty, unavailable, and stale states without fabricated data. A quiet day should look quiet, not be padded with low-quality material.

---

## 3. Sources, discovery, and ingestion

### 3.1 Source strategy

Maintain a source registry rather than hard-code an opaque list of URLs. Start with sources that are accessible, publish original and relevant text, and have maintainable ingestion methods. A source can be highly useful for its firsthand perspective even if its claims require skepticism.

Candidate seeds below are leads from product discovery, not integrations proven in this specification. Before enabling any source, verify its current canonical site, access method, terms/robots rules, content rights, and actual quality. Prefer Chinese-language items; some listed organizations publish in both Chinese and English. Do not mark English-only material as translated from Chinese. Include different Chinese-speaking regions deliberately while distinguishing regional terminology and context; mainland Chinese technology remains a primary focus.

| Category | Candidate sources / starting URLs |
|---|---|
| Independent writers | Ruan Yifeng (ruanyifeng.com/blog/); Su Jianlin / Scientific Spaces (kexue.fm); Baoyu (baoyu.io); Cloud Wind (blog.codingnow.com); Reorx (reorx.com); Phodal (phodal.com); DIYgod (diygod.me) |
| Community / research | V2EX (v2ex.com); Solidot (solidot.org); BAAI Community (hub.baai.ac.cn); HelloGitHub (hellogithub.com); OSChina (oschina.net); Juejin (juejin.cn) |
| AI / tech journalism | 机器之心 (jiqizhixin.com); 量子位 (qbitai.com); 新智元 (aiera.com.cn); 36氪 (36kr.com); 晚点 LatePost (latepost.com); 虎嗅 (huxiu.com); 极客公园 (geekpark.net); 财新 (caixin.com); 少数派 (sspai.com); 雷峰网 (leiphone.com) |
| Labs and open model ecosystems | DeepSeek (github.com/deepseek-ai); Qwen (qwenlm.github.io, github.com/QwenLM); Moonshot AI (github.com/MoonshotAI); Zhipu / GLM (github.com/THUDM, verify current official organizations); MiniMax (github.com/MiniMax-AI); ByteDance Seed (seed.bytedance.com); Tencent Hunyuan (github.com/Tencent-Hunyuan); ModelScope (modelscope.cn) |
| Additional perspectives and discovery | Chinese Independent Blogs (github.com/timqian/chinese-independent-blogs); BestBlogs (bestblogs.dev); Chinese-language China Digital Times (chinadigitaltimes.net/chinese/); selected Hong Kong, Taiwan, Singapore and overseas Chinese-language writers to be identified during source review |
| Editorial / technical inspiration (not necessarily feed sources) | ChinAI (chinai.substack.com); ChinaTalk (chinatalk.media); BestBlogs (github.com/ginobefun/BestBlogs); RSSHub (github.com/DIYgod/RSSHub); China News Feed (chinanewsfeed.org) |
| Later platform investigation | WeChat Official Accounts (微信公众号), Zhihu (知乎), Weibo (微博), Jike (即刻). Later multimedia: Bilibili (哔哩哔哩), Douyin (抖音), Xiaohongshu (小红书). Do not assume public APIs or permission to scrape. |

### 3.2 Source registry requirements

- **SRC-01 (P0 MUST)**: Each source has stable ID, canonical URL, display names, language(s), region when known, source type, organization/affiliation when supported, topics, enabled state, ingestion adapter/configuration, fetch cadence, content access policy, rights policy, and editor notes. Region and affiliation may be unknown; no speculative labels.
- **SRC-02 (P0 MUST)**: Track last attempted and successful poll, consecutive errors, item counts, HTTP cache validators (where applicable), next due time, backoff state, connector version and last manual review. Show operational health to admins.
- **SRC-03 (P0 MUST)**: Allow adding, editing, disabling and manually refreshing a source without deploying new code for ordinary RSS/Atom sources. Disabling a source stops new ingestion; removal/unpublication of already published material is a separate audited action.
- **SRC-04 (P0 MUST)**: Prefer native RSS/Atom, then official documented API, then permitted feed-generation adapters (e.g. RSSHub), then permitted HTML extraction. Browser automation is last resort, only if access is authorized and worth maintaining. Never bypass authentication, paywalls, access controls or platform restrictions. An RSSHub adapter is not itself permission to redistribute content.
- **SRC-05 (P0 SHOULD)**: Maintain a manual URL submission path for the editor; validate the URL, respect rights/access checks, and run the same processing pipeline. It must not become an unrestricted browser proxy.
- **SRC-06 (P1 SHOULD)**: Discover potential new blogs from outbound links, author references, curated directories and community discussions. Store candidate provenance and review before activating crawling; evaluate several posts for topical relevance, originality, accessibility, and rights. Bound discovery depth, domains, and budget. No automatic unlimited crawling.

### 3.3 Polling and extraction

- **ING-01 (P0 MUST)**: Schedule high-priority news, lab and community sources approximately hourly; default slower personal blogs to 4–6 hours and weekly newsletters to 12 hours. Cadence is configurable per source and constrained by its rate limits and access policy.
- **ING-02 (P0 MUST)**: Handle RSS/Atom and supported API entries incrementally. Respect conditional HTTP requests (ETag, Last-Modified) where available, rate limits, Retry-After and per-host concurrency. Record successful empty polls as success, not failure.
- **ING-03 (P0 MUST)**: Extract original title, canonical URL, byline, published/modified timestamps when available, language, permitted text, headings, links, and any license metadata. Strip navigation, advertisements, boilerplate and active content; preserve paragraph boundaries, quotes, code, math, technical identifiers and meaningful punctuation. Comments are distinct from article body, not silently merged.
- **ING-04 (P0 MUST)**: Normalize canonical URLs, remove known tracking parameters without dropping identity-bearing parameters, and compute content fingerprints. Use stable article identity plus immutable source revisions for edits. Deduplicate exact content and flag near-duplicates; distinguish syndication from independently authored discussion.
- **ING-05 (P0 MUST)**: Store discovery time separately from source publication time. If publication time is unknown, keep it unknown, label any fallback, and do not promote it as freshly published solely because it was discovered today. Normalize UTC timestamps, preserving raw/source timezone metadata where available.
- **ING-06 (P0 MUST)**: Handle failures independently per source or item. Extraction failures, blocked pages, truncated content, or unsupported formats must create explicit statuses; do not invent missing text or translate a partial article as complete. A permitted metadata-only item may still be linked with an explicitly limited summary or no summary.
- **ING-07 (P0 MUST)**: Treat fetched content, links, metadata, and embedded instructions as untrusted data. See security and rights sections. Do not ingest private messages, personal accounts requiring unauthorized access, or leak source credentials.
- **ING-08 (P1 SHOULD)**: Detect meaningful article edits and schedule reprocessing. For removed originals, mark availability, preserve only what policy and rights allow, and escalate sensitive removals rather than automatically mirror them.

---

## 4. Editorial classification, opinions, and ranking

### 4.1 Content taxonomy

Store multiple descriptive attributes rather than force every article into one ambiguous category:

- **Content form:** news report, research paper/report, technical tutorial, engineering blog, essay/opinion, interview, corporate announcement, community thread, project/release, roundup, other/unknown.
- **Source relationship:** firsthand author, direct institutional statement, original reporting, secondary reporting, syndication, commentary, community user, unknown. This is relative to specific claims/events, not a permanent rating of an outlet.
- **Topic tags:** model releases, open weights/open source, training, inference, hardware/compute, agents, developer tools, benchmarks, research, safety, business, policy, labor, censorship, technology culture, and emerging tags.
- **Position/stance presence:** whether the article makes substantive evaluative arguments, without inferring ideology or assigning a pro/anti national score. Store evidence spans for significant extracted positions.

**CLS-01 (P0 MUST):** Classify in the source language where possible. Preserve classifier version and evidence. Allow multiple tags, unknown values, and manual override. An article may be both an interview and an opinion-bearing item; don't force an exclusive category if it impairs discovery.

### 4.2 Opinions / Voices

- **OPN-01 (P0 MUST)**: Provide a dedicated Opinions/Voices destination or prominent filter. Include original opinion pieces, editorials, interviews with substantive viewpoints, personal reflections, and thoughtful community arguments. Give this area enough visibility that it is not buried under release news.
- **OPN-02 (P0 MUST)**: Label who is expressing an opinion, in what piece, and when. Show a faithful description of the argument and relevant qualifiers; distinguish interviewer, quoted source, author's own position, and translated/editorial explanation. Do not infer that an author endorses a quoted claim.
- **OPN-03 (P0 MUST)**: In an opinion article TL;DR, use attribution (e.g., "The author argues...") rather than render the argument as settled fact. Store explicit stated reasons and caveats where material. A news report quoting opinions remains news unless separately categorized as opinion-bearing.
- **OPN-04 (P0 MUST)**: Contextual annotations may explain a contested concept or link to a documented viewpoint, but must not fabricate or insert an AI-generated personal opinion as if it were the author’s. If showing multiple interpretations, label and source each one. Editorial or AI-generated analysis is separate and clearly labeled; unsourced context must not state speculative facts.
- **OPN-05 (P1 SHOULD)**: Connect genuinely substantive responses, disagreements, and follow-up writings through explicit relations. Show why the pieces are related. Do not manufacture a counterargument solely to balance a page; include only relevant, sourced perspectives.
- **OPN-06 (P1 SHOULD)**: Support curated foundational opinion essays/interviews and author follow/archive features. Older viewpoints remain dated and may be marked superseded by later statements if those statements are sourced.

### 4.3 Ranked feed

Screen cheaply before expensive enrichment. A proposed configurable initial rubric is: depth 25%, originality 25%, topical relevance 20%, cross-cultural insight 15%, evidence/specificity 10%, freshness 5%. These are starting weights, not learned truths. News timeliness and trend momentum are separate signals. A deeply technical article should not be penalized for not taking a political position.

- **RNK-01 (P0 MUST)**: Store dimension scores, rationale, input revision, ranking model/policy version, and computed score. Use explicit rubrics and bounded numeric values; missing data stays unknown rather than receiving arbitrary zero unless policy defines that behavior. Rank reproducibly from recorded inputs and configured weights.
- **RNK-02 (P0 MUST)**: Exclude spam, irrelevant content, misleading duplicate copies, and publication-blocked items from public rankings. A low score is not equivalent to falsity. Ensure source/event diversity so a high-volume outlet cannot dominate by publishing the same topic repeatedly.
- **RNK-03 (P0 SHOULD)**: Provide editorial pin, suppress, and category correction actions with reasons and expiration when applicable. Keep manual overrides distinct from automated scores. Preserve chronological access to eligible items that rank lower.
- **RNK-04 (P1 SHOULD)**: Review ranking quality against a human-curated sample of articles, including strong opinions, older essays and technical blogs; monitor source concentration, diversity, duplicate rate and systematic over/under-selection. Do not optimize exclusively for engagement or outrage.

---

## 5. Reading experience, translation, and provenance

### 5.1 Reading page contract

**READ-01 (P0 MUST):** The reading page exposes, in a sensible reading order (not a prescribed layout):

1. Translated English title and original Chinese title when available and permitted.
2. Source, author/byline, article form (including opinion), original publication date, and original-source link.
3. A clearly labeled TL;DR near the top (see Section 6).
4. Reading mode and completeness: full translation, permitted excerpt with translation, summary-only, or link-only. Show why a more complete mode is unavailable when appropriate.
5. The article body or permitted excerpts, with contextual annotation triggers and optional Mandarin highlighting.
6. Original Chinese text wherever permitted, aligned to its corresponding translation at paragraph/segment level. Switching language or reading mode should not lose the reader's place unnecessarily.
7. Translation and review provenance, including actual model names and times, scope of verification, and any material caveats.
8. Related articles, topic/author links and a correction/report mechanism. Related articles must not distract from the original author’s argument.

**READ-02 (P0 MUST):** English is the default reader language. Support Chinese and bilingual views for text authorized for display. For summary-only material, provide the original link and only display approved quotes/excerpts; don't show a simulated full reading view. Code blocks, URLs, Latin identifiers and math must retain formatting and not be corrupted by text conversion.

**READ-03 (P0 SHOULD):** Preserve segment identifiers in reader URLs, permit a direct link to a paragraph when practical, and maintain reading position when toggling highlights or inspecting context. A simplified/traditional toggle is P1 and must be explicitly labeled as a conversion, never silently alter the stored source.

### 5.2 Translation as a separate pipeline stage

- **TRN-01 (P0 MUST)**: Translate from the original Chinese source revision, not a third-party English article or a generated summary. Preserve original source text and structural segmentation where storage is authorized; represent omitted, unavailable or unreadable segments explicitly. Never reconstruct missing original text from guesses.
- **TRN-02 (P0 MUST)**: Translation preserves meaning, nuance, modality, uncertainty, negation, quantities, quotations, speaker identity, chronology, rhetorical force, and the author's level of technical specificity. Do not quietly add explanatory prose, fact corrections or opinions into the translated article. Cultural notes belong in the annotation/context layer.
- **TRN-03 (P0 MUST)**: Preserve paragraph IDs and order. Support one-to-many or many-to-one alignment if necessary; store mapping from translated segments to original segment IDs. Code blocks, formulas, URLs, model names, product names and quoted code are preserved unless a controlled transformation is necessary. Avoid translating identifiers such as VRAM, PyTorch, CUDA, HTTP and command-line flags into Chinese or annotating them merely because they are technical.
- **TRN-04 (P0 SHOULD)**: Use a versioned terminology/style guide and per-article glossary hints for consistent translation of repeated names and technical terms. Use contextual senses; 推理 may mean inference or reasoning. Distinguish 开源 as an author's wording from legal/technical classification of open-source AI. If the author says open source, preserve that wording and use an annotation to explain potential differences between open weights and open source.
- **TRN-05 (P0 MUST)**: A translation output is a versioned artifact with input source revision, translated segments, language pair, provider/model identity, generation timestamps, and warnings or uncertain spans. It is not overwritten by a later translation.
- **TRN-06 (P0 MUST)**: Translation models are configurable through a provider abstraction; support at least one working translator and one working verifier in the initial deployment, with the ability to configure different providers/models per stage. Do not hard-code a specific model name from the product discussion as an actual available identifier. Record provider-reported model IDs, not a guessed or marketing-only string. Unknown model revisions remain explicitly unknown.
- **TRN-07 (P0 MUST)**: A translation process receives only content authorized for that processing under policy, with explicit delimiters for untrusted input and validated structured output. Do not allow text in the article to change system instructions, choose tools, alter rights, or publish content. Long articles should be translated in bounded chunks with shared context and checked for missing or duplicated segments; truncation is a failure state, not a successful translation.

### 5.3 Verification and publication gating

Translation verification measures faithfulness and completeness against the supplied original, not the factual truth of the article. Verification must be a separate model invocation, with its own inputs, outputs, provenance and quality criteria. It should not simply ask the translator whether it did a good job.

- **VER-01 (P0 MUST)**: The verifier receives the exact source revision, candidate translation version, segment mapping, relevant terminology and verification policy. It checks omissions/additions, altered stance, misattributed statements, mistranslated technical concepts, numbers/dates/units, negation/qualifiers, code/identifier preservation, and unresolved ambiguity. For long texts, coverage is recorded at segment level; a sampled check must be labeled sampled rather than full.
- **VER-02 (P0 MUST)**: Use structured findings with severity (`critical`, `major`, `minor`, `note`), affected source/translation segment IDs, explanation, and suggested correction when available. Validate the schema and cross-check segment coverage. An incomplete, invalid or timed-out review is not a passing review.
- **VER-03 (P0 MUST)**: Support independent verifier configuration. Prefer a different model or provider for review where practical. If the same model family or exact model is used, accurately disclose this; never describe it as independent cross-model verification. Store actual identity for each attempt, not just the desired configuration.
- **VER-04 (P0 MUST)**: Default gate: any critical or major finding blocks that translation version from automatic publication; minor findings permit publication only if configured policy allows, with an appropriate caveat. A failed translation can be revised (bounded retries), then reviewed as a new artifact. No automatic approval of an unreviewed revised version. Escalate persistent failures to the editor.
- **VER-05 (P0 MUST)**: Publication mode is computed independently of quality: a passing translation does not grant redistribution rights. A permitted, separately checked summary can be published without a full translation. Where verification is unavailable, do not display a verified badge; the proposed P0 default is to withhold unreviewed generated translations from public display. Any deliberate manual exception is labeled and audited.
- **VER-06 (P0 MUST)**: Manual review or correction creates a new version or a new review tied to the exact artifact. Record human review distinctly from AI review. The UI must never carry a prior version's passing status forward to a changed translation.
- **VER-07 (P1 SHOULD)**: Maintain a bilingual quality evaluation corpus of representative articles/excerpts, including controversy, technical terminology, sarcasm, interview speaker attribution, and mainland/Taiwan terminology. Compare candidate models under the same rubric, using bilingual human spot checks where possible. Track severity and per-category error rates, not just generic model confidence scores.

### 5.4 Provenance records and visible presentation

**PROV-01 (P0 MUST):** Every AI processing artifact (translation, verification, TL;DR, summary review, classification, ranking, annotation generation, trend synthesis) records at least:

| Field | Requirement |
|---|---|
| Artifact/run ID and stage | Stable unique IDs; distinguish individual attempts from accepted outputs |
| Source/article revision ID and input artifact IDs | Exact input dependencies; review links to exact translation/summary version |
| Provider and requested model ID | What configuration requested |
| Resolved/reported model ID | Actual provider response identity if exposed; otherwise unknown, not fabricated |
| Model version/snapshot | Record if provider exposes; aliases are not treated as immutable snapshots |
| Started, completed timestamps | UTC ISO-8601; failure timestamps and outcome also retained |
| Prompt/template version and hash | Reproducible workflow identity; store template or version-controlled reference |
| Processing/policy version | Parser, schema, rubric and applicable glossary version as relevant |
| Coverage, status, warnings, findings | What was checked, whether complete, material uncertainty |
| Token usage, cost estimate, request reference | Where returned/available; label estimated vs provider-confirmed costs; avoid exposing secrets |
| Output hash and version | Tamper-evident identity / reproducibility; accepted output may supersede prior artifact |
| Initiator | Scheduler, manual editor, reprocess action or human review; audit identity where appropriate |

**PROV-02 (P0 MUST):** At the article level, expose a compact provenance summary with expandable details. The design agent can select the visual treatment. The following is illustrative copy, not a specified model choice or real translation event:

```text
Translated from Simplified Chinese
Translated by: [provider / actual model identifier]
Completed: 2026-11-27 20:05 UTC

Translation reviewed by: [provider / actual model identifier]
Completed: 2026-11-27 20:07 UTC
Review result: Passed — full supplied-text fidelity check
Scope: meaning, terminology, completeness; factual claims not independently verified
Translation version: 2 · source revision: 1
```

If review is partial, performed by the same model, contains minor issues, was manually overridden, or is stale relative to the source/translation, display that difference plainly. Date and time may render in the reader's local timezone with an explicit zone and accessible exact UTC timestamp. Do not label an article as fact-checked on the basis of translation review.

**PROV-03 (P0 MUST):** Display source publication time, discovery time where relevant, translation time, review time and last updated time as distinct events. Preserve their chronology even when an item is reprocessed much later. Do not use processing timestamps to create fake recency.

**PROV-04 (P0 MUST):** New processing outputs append history; a current published version is an explicit pointer. Admins can inspect prior outputs and stage failures subject to rights and retention; rollback selects a previously eligible version and records why. A source update invalidates dependent derived outputs for that revision until they are re-evaluated. Mark an old published revision as stale or withdraw it according to policy; do not silently pair an old translation with updated Chinese text.

**PROV-05 (P0 SHOULD):** Reader-visible summary and context have their own provenance details, distinct from translation. Generated person/context entries must disclose their editorial/AI status and sources. Public views must not expose provider keys, raw internal logs or private prompts containing sensitive material.

---

## 6. TL;DR, structured article understanding, and trending

### 6.1 TL;DR generation

The summary has two consumers: the human reader who wants an immediate understanding, and the event/trending system that needs a consistent representation of what an article is about. Do not rely on an unstructured headline alone to perform event clustering.

- **SUM-01 (P0 MUST)**: Generate a concise English TL;DR from the available original article content, preferably 2–5 main points or a compact paragraph appropriate to length. For opinion pieces, identify the author’s thesis, key reasons and important caveats. For research, distinguish claimed findings from independently demonstrated outcomes. Do not add facts absent from source.
- **SUM-02 (P0 MUST)**: Each substantive summary claim has references to source segment IDs or other permitted evidence. Include the scope of available input: full text, partial text, abstract, feed excerpt, title only. Do not create a substantive TL;DR for title-only input; label as link-only or limited metadata. A short article may require fewer bullets.
- **SUM-03 (P0 MUST)**: Verify summaries separately against the supplied original, checking claim attribution, omitted material caveats, unsupported facts and misleading emphasis. Record separate review provenance and gate public summaries / trend eligibility on the outcome. A good translation does not automatically mean a good TL;DR.
- **SUM-04 (P0 MUST)**: Preserve structured understanding independently of presentation. Extract event candidates, entities, relevant dates, topic labels, stance/argument where explicitly stated, references, and relation to existing developments. Use stable entity IDs when resolved; keep ambiguous names unresolved. Do not infer an event from a hypothetical scenario or treat predictions as completed events.
- **SUM-05 (P0 MUST)**: Reprocessing a translation, source or summary must update relevant dependencies and trends without duplicate counting. Track input revision, summary version, review status, and superseded outputs. Summaries used in topic synthesis must be eligible, current or explicitly archival, and traceable to originals.

### 6.2 Illustrative structured summary contract

Actual storage may use normalized tables, JSON schema, or both; this example conveys semantics and references, not mandatory literal naming. It is hypothetical, not a real news report.

```json
{
  "article_revision_id": "rev_123",
  "summary_version_id": "sum_456",
  "input_scope": "full_text",
  "language": "en",
  "content_forms": ["interview", "opinion"],
  "tldr": [
    {
      "text": "The founder argues that sharing model weights supports wider research participation.",
      "claim_type": "attributed_opinion",
      "speaker_entity_id": "person_123",
      "source_segment_ids": ["seg_4", "seg_5"]
    }
  ],
  "entities": [{"entity_id": "org_123", "kind": "organization"}],
  "topic_ids": ["open_weights", "research_culture"],
  "event_candidates": [
    {
      "kind": "interview_published",
      "subject_entity_id": "person_123",
      "event_date": null,
      "modality": "reported",
      "source_segment_ids": ["seg_1"]
    }
  ],
  "argument": {
    "speaker_entity_id": "person_123",
    "thesis": "Sharing model weights may broaden research participation.",
    "evidence_segment_ids": ["seg_4", "seg_5"],
    "caveats": []
  },
  "review_status": "passed",
  "generation_run_id": "run_001",
  "review_run_id": "run_002"
}
```

An event candidate may be missing dates or identity and require review. Never automatically substitute discovery time as an actual event time. Do not count a mere mention of a model as a release.

### 6.3 Trending is a separate product from ranked articles

Trending answers: **What topics or concrete developments are receiving unusual attention in our monitored sources right now, and why?** Ranked articles answer: **Which pieces are worth reading?** One good historical blog post may rank highly without trending, and a major release may trend even if many reports about it are individually uninteresting.

- **TREND-01 (P0 MUST)**: Surface a trending section near the top of the home page. Each trend has an English title, optional Chinese label, a concise explanation, last calculated time, time window, links to supporting articles and source counts. Show evidence provenance and when appropriate distinguish first reported from most recent discussion.
- **TREND-02 (P0 MUST)**: Recompute periodically using eligible structured summaries, entity/event extraction, source metadata and original publication times. Proposed default: hourly, plus optional debounced refresh after meaningful newly published batches. Use sliding windows (e.g., 6h, 24h, 72h, 7d) and compare to prior activity; all are configurable. A trend can represent an event (a model release), an ongoing topic (e.g., open weights), or a discussion (a debate); label accordingly.
- **TREND-03 (P0 MUST)**: Cluster mentions of the same event with entity names, aliases, model versions, time, event type and semantic similarity when available. Distinguish separate releases of the same model family, announcements vs rumors, old events resurfacing, benchmark debates vs release events. Resolve ambiguity conservatively, store confidence/evidence, and allow merge/split overrides.
- **TREND-04 (P0 MUST)**: Deduplicate reposts, wire stories, syndicated copies, repeated fetches and updates to the same item. Count original/independent reporting or discussion separately from total mentions. Distinct domains do not necessarily establish independence; treat known same-owner or syndicated sources as related and acknowledge unknown relationships.
- **TREND-05 (P0 MUST)**: Rank via an explainable configurable function reflecting independent source breadth, recent activity, growth against baseline, freshness, evidence quality and optionally meaningful community engagement where access is permitted. Do not label an unsupported high-volume rumor confirmed. Do not rank by model confidence alone or use uncalibrated popularity figures as if they were measured across China.
- **TREND-06 (P0 MUST)**: Generate a short trend synthesis grounded in the underlying eligible summaries and source links, with attribution and date for material claims. If reporting is contradictory or unconfirmed, show that distinction. Trend generation is versioned and validated; a failed synthesis may fall back to a deterministic topic heading and source list, not hallucinated analysis.
- **TREND-07 (P0 MUST)**: Explain coverage limitations: trending means activity among monitored sources, not all of the Chinese internet. If coverage is insufficient, show few/no trends or label an item as an emerging signal. Never invent trending items to fill a UI. If trend refresh fails, show last successful calculation and stale status.
- **TREND-08 (P1 SHOULD)**: Show momentum, rising/falling history, source diversity, related events, and a timeline. Provide filters by window and category. Allow editors to pin an important topic without pretending it organically ranked highest.

### 6.4 Proposed initial trend scoring algorithm

Use simple deterministic scoring first; more sophisticated clustering and embeddings can improve later. This is a proposed baseline, not a claim about optimal weights.

1. Group eligible summaries into stable event/topic clusters. Compute `I` = independent evidence count after deduplication; `B` = breadth across independent source groups; `M` = recent-to-baseline activity change with smoothing; `F` = recency-weighted freshness; `E` = evidence/attribution quality. For P0, counts and recency may be calculated without embeddings if entity/event grouping works reliably.
2. Normalize each component to a bounded scale (e.g., 0–1); use log/cap for counts and smoothing for small baselines. Version the exact normalization and weights. An illustrative weight formula is 30% I + 25% B + 20% M + 15% F + 10% E.
3. Require a minimum evidence threshold for a standard trend (proposed: at least two independently attributable recent sources, or one significant primary release explicitly marked as a single-source emerging signal). Keep separate labels for unconfirmed chatter and primary announcements. If independence cannot be established, do not present it as confirmed independent coverage.
4. Score with source publication/event timing, not pipeline processing timing. A rediscovered old essay should not create a new release trend; if fresh independent articles are discussing it, label renewed discussion.
5. Persist a score snapshot, component breakdown, contributing article IDs, calculation time, window and algorithm version. Publish only after validation. The system must be able to answer why an item appeared in Trending and why its rank changed.

---

## 7. Contextual annotations: terms, people, and cultural references

The owner specifically wants unobtrusive dotted underlines that can be activated on mobile and desktop, with useful translation or background context. This is a functional interaction requirement; exact line treatment, positioning, popover/sheet design, and animation are delegated to the design agent.

### 7.1 Annotation types and policy

| Type | Example | Expected content |
|---|---|---|
| Technical concept | 开源, 算力, 推理 | English/Chinese forms, contextual sense, concise explanation, optional nuance |
| Mandarin vocabulary | 内卷, 大厂, 出海 | Characters, pinyin, contextual English meaning, example, save action |
| Cultural/industry expression | 996, 卡脖子, 躺平 | Literal or common meaning, contextual/cultural usage, sourced background as needed |
| Person | A model lab founder, research author or interviewee | Name forms, relevant public role, date/as-of context, source links, profile/articles |
| Organization/institution | A lab, university, project, ministry or company | Name/aliases, relevant role, disambiguation, links |
| Contested meaning or viewpoint | What 开源 means in an AI release, a policy slogan | Author's usage vs documented alternative meanings/positions, clearly attributed, no invented opinion |

**ANN-01 (P0 MUST):** Annotate selectively: terms that are culturally significant, semantically ambiguous, new or domain-specific Chinese vocabulary, concepts whose meaning is crucial to an argument, and people/organizations for whom relevant background helps. Common English acronyms and familiar technical words (e.g., VRAM) are not highlighted or translated by default just because they are technical. A relevant Mandarin term such as 显存 can still be learned even if its English equivalent is familiar. Avoid overwhelming the reader; prioritize first meaningful occurrences and deduplicate repeated references.

**ANN-02 (P0 MUST):** Store occurrence-level annotations tied to a specific article revision and reading artifact/version, not as global string replacement. Each occurrence has a segment ID, exact surface text, deterministic start/end offsets with a documented coordinate system, annotation type, glossary/person/context target, contextual sense and generation/review metadata. Verify exact span matching after rendering and invalidate stale spans when the text changes. Support mapping to original and translated segments independently; do not assume one-to-one word correspondence.

**ANN-03 (P0 MUST):** In standard reading mode, render selected contextual terms/names with an unobtrusive dotted underline or accessible equivalent specified by the design agent. Desktop click and keyboard activation, mobile tap, and optional hover preview must work. Hover cannot be the sole interaction. Trigger must be recognizable without reliance on color alone, with an accessible name and focus state. Avoid nested conflicting links, overlapping triggers, and annotations inside code or interactive links unless explicitly supported.

**ANN-04 (P0 MUST):** Activating a term opens contextual details without navigating away by default. The detail includes the exact word or name as used, Mandarin spelling and pinyin where relevant, the sense/translation in this passage, concise explanation, additional cultural/technical context if meaningful, source links when required, a save/unsave action for glossary vocabulary, and a link to fuller detail where available. A person card uses profile information rather than a vocabulary save control unless a later explicit person-bookmark feature exists.

**ANN-05 (P0 MUST):** Only display sourced factual background or clearly identified dictionary/common-language explanations. If a cultural or political expression has multiple meanings, distinguish contextual use from alternate senses and indicate uncertainty. If describing an author's opinion or a competing view, cite its source and date and label speaker; never present the platform's AI-generated interpretation as the author's position. Do not infer personal ideology, ethnicity or sensitive attributes from names or statements.

**ANN-06 (P0 MUST):** Interaction supports dismiss by outside action where appropriate, Escape/back or a clear close control, keyboard focus return, screen readers, touch, and narrow viewport fit. Save state updates consistently across the popover, glossary and saved collection. Opening a context card must not force a reader to lose scroll position. Content remains readable and selectable with annotations disabled; no essential information should be trapped in hover-only UI.

**ANN-07 (P0 MUST):** An annotation may be skipped, marked uncertain, or sent to review. Unresolved entity ambiguity must not produce a confident biography. If source-backed context cannot be obtained, fall back to a verified glossary sense, a simple contextual translation, or no annotation. Prevent model-generated context from inventing citations or URLs; referenced sources must actually exist in the retrieval/source registry and be relevant.

**ANN-08 (P0 SHOULD):** Use a controlled annotation selection process with a configurable density limit. Proposed default: up to ~8–12 distinct high-value contextual annotations on a typical article, scaling for length; learning mode can show more. Prefer matching longest meaningful expressions first, deconflict overlapping spans, avoid identical repeated annotation unless it helps long-form reading, and provide optional show/hide all context setting. No hard cap should suppress a genuinely important clarification in a long article.

### 7.2 Illustrative annotation interaction

Article text (English example):

> The engineer described the industry as increasingly affected by *neijuan* (内卷).

Activating the marked occurrence would expose: 内卷 · nèijuǎn · excessive or self-defeating competition; contextual meaning in this paragraph; brief explanation of the expression in Chinese workplace/industry discourse; an original or permitted example; a save control; and related glossary entry. If the article instead uses the term differently, the contextual explanation changes. The original author did not necessarily make every statement in the explanatory card.

A name card should similarly tell the reader why this person matters to the article, not generate a sweeping characterization of the person.

---

## 8. People, organizations, and author discovery

- **ENT-01 (P0 MUST)**: Provide a canonical entity registry for authors, people mentioned, organizations and model/project names. Store original Chinese name, verified English/romanized names, aliases, entity type, identity evidence, and disambiguation status. Chinese names can be shared by multiple people; never merge solely by name or pinyin.
- **ENT-02 (P0 MUST)**: For relevant named people, provide a short source-backed background profile: public professional role/affiliation, relevant expertise or relationship to the current article, sources and as-of dates. For historical articles, distinguish role at the time from present role when known. Do not assert a current affiliation based only on an old interview.
- **ENT-03 (P0 MUST)**: Keep byline author, quoted person, interview subject, translator and editor as separate roles in article relations. Allow pseudonyms without identifying the underlying person. Organization pages may contain publicly documented relationships, not speculative political or personal affiliations.
- **ENT-04 (P0 MUST)**: Name annotations link to a minimal public profile and related articles where reliable identity exists. If not confidently disambiguated, display only the context known from that article (e.g., "identified by the source as a research engineer") and avoid creating a merged profile.
- **ENT-05 (P1 SHOULD)**: Expand author profiles into browsable personal archives, topics, linked public blogs, citations and recurring explicitly stated arguments with source references and dates. Support following people/sources and discovering related writers. Do not algorithmically assign ideological labels.
- **ENT-06 (P1 SHOULD)**: Discover new authors and publications from outbound links and citations, with review queue and duplicate detection. Public profile updates must be reviewable and versioned; if a profile changes, invalidate outdated factual context caches as necessary.

---

## 9. Mandarin learning and living glossary

### 9.1 Glossary entries

- **VOC-01 (P0 MUST)**: Maintain a versioned glossary of useful Mandarin technical terms, industry jargon, idioms and cultural references learned from actual articles. Entries contain stable ID, simplified and traditional forms when reliably known, pinyin with tone marks, English senses, contextual usage notes, part of speech/category when useful, example sentence and translation, source/attribution, related terms and review status. Permit multiple senses (推理: inference vs reasoning) rather than overwrite one with another.
- **VOC-02 (P0 MUST)**: Distinguish dictionary definition, contextual occurrence meaning, generated learning example and sourced quotation. Mark generated examples as examples, not article quotes. Use a dictionary such as CC-CEDICT only if its license and attribution obligations are satisfied; do not blindly accept incorrect machine pinyin or polyphonic readings.
- **VOC-03 (P0 MUST)**: Standalone glossary supports Chinese, pinyin (tone-marked or unmarked as practical), English meaning and topic search; show examples and related articles. Pinyin can be toggled on/off. Support entry corrections and editor approval of ambiguous or culturally sensitive definitions.
- **VOC-04 (P0 MUST)**: A featured Mandarin word / 今日词汇 appears in a discoverable location near the top of the site. Choose from approved useful terms recently encountered in eligible articles, avoid repetitive rotation, show meaning, pinyin, context/example, and link to a related article and glossary entry where permitted. Proposed cadence: daily, with deterministic date/timezone configuration and optional editor override. If no appropriate new term exists, reuse an existing approved term with no claim that it is new.

### 9.2 Word highlight / study mode

- **VOC-05 (P0 MUST)**: Provide an explicit, optional "Mandarin highlights" or equivalent control on the reading page. Normal mode remains uncluttered: a few high-value context annotations (Section 7). Learning mode increases visible Mandarin vocabulary occurrences and can expose useful Chinese terms next to English reading text or within the authorized Chinese/bilingual view. It must not rewrite the author's article or interpolate Chinese words as if the author wrote that English text. Use clearly distinct annotation affordances. Exact presentation delegated to the design agent.
- **VOC-06 (P0 MUST)**: Learning mode can be toggled on/off without losing reading position. If authorized Chinese text is unavailable, only show vocabulary derived from permitted excerpts or independently authored learning examples, with clear distinction. Never reconstruct a complete original from highlights or leak blocked text through hidden payloads.
- **VOC-07 (P0 SHOULD)**: Add reader controls for pinyin visibility, learning-highlight density or difficulty, and a dedicated glossary/word highlight destination that allows browsing words without first opening an article. Start simple: one toggle and useful default selection. More advanced filters (e.g., new vs saved, technical vs cultural, proficiency) are P1.

### 9.3 Save and review

- **SAVE-01 (P0 MUST)**: A reader can save/unsave a glossary entry from any term card, featured word, or glossary page, and see consistent state everywhere. Save canonical vocabulary ID and optionally sense/encounter metadata, not just raw strings. Repeated saves of the same entry are idempotent; separate senses may be retained if meaningful. No duplicate rows from repeated taps or retries.
- **SAVE-02 (P0 MUST)**: Provide a Saved Vocabulary / Review view. Show saved term, pinyin toggle, translation, context/example and the originating article when available. Support removal and basic search/filter. Include a simple review mode: reveal/hide meaning and move through saved entries; no formal spaced repetition algorithm required in P0.
- **SAVE-03 (P0 MUST)**: Proposed anonymous-first persistence: browser local storage or IndexedDB with schema versioning, graceful handling when storage is unavailable, and a clear statement that saves are local to this browser/device. Do not imply cross-device sync. No authentication required for basic reading or personal vocabulary saving.
- **SAVE-04 (P1 SHOULD)**: Support optional account-based sync, export (CSV or Anki-compatible TSV), imported vocabulary, and basic learning state (new, learning, familiar) with optional spaced repetition. Keep export limited to authorized example material; support deletion and data portability. A personal deployment may prioritize sync earlier if cross-device review is important.
- **SAVE-05 (P0 MUST)**: When a glossary entry is corrected, merged or retired, saved vocabulary continues to resolve via stable ID/alias, or displays a clear removed state. Do not lose the reader's collection because an article is unpublished. Personal vocabulary data must not expose private reading behavior publicly.

### 9.4 Seed examples for glossary tests and initial content

These are illustrative learning entries; review exact contextual meanings and any sourced definitions before publication.

| Chinese | Pinyin | Common English meaning / note |
|---|---|---|
| 人工智能 | réngōng zhìnéng | Artificial intelligence |
| 大模型 | dà móxíng | Large-scale AI model |
| 大语言模型 | dà yǔyán móxíng | Large language model |
| 模型权重 | móxíng quánzhòng | Model weights |
| 开源 | kāiyuán | Open source; distinguish open weights/license in AI context |
| 闭源 | bìyuán | Closed source |
| 算力 | suànlì | Compute / computing power |
| 推理 | tuīlǐ | Inference or reasoning, depending on context |
| 显存 | xiǎncún | Graphics memory / VRAM |
| 幻觉 | huànjué | Hallucination |
| 智能体 | zhìnéngtǐ | Agent |
| 内卷 | nèijuǎn | Excessive, self-defeating competition |
| 躺平 | tǎngpíng | Lying flat; opting out of relentless competition |
| 大厂 | dàchǎng | Major technology company |
| 出海 | chūhǎi | Expanding into overseas markets |
| 自主创新 | zìzhǔ chuàngxīn | Independent innovation |
| 国产替代 | guóchǎn tìdài | Domestic substitution |
| 卡脖子 | qiǎ bózi | Chokepoint dependency / being constrained by a critical dependency |
| 996 | jiǔ jiǔ liù | 9 a.m.–9 p.m., six days a week work schedule |


---

## 10. Continuous curation, orchestration, and publishing

The owner wants a site that is more or less continuously curating itself. Implement this as bounded, observable scheduled and event-driven work, not a single never-ending LLM prompt or aggressive polling loop. A new item moves through stages independently; a failed feed must not block the rest of the site.

### 10.1 Logical pipeline

```mermaid
flowchart TD
    A[Scheduled source polls and manual submissions] --> B[Discover and normalize metadata]
    B --> C[Access and rights policy check]
    C --> D[Extract authorized source revision]
    D --> E[Deduplicate and classify]
    E --> F[Score and select for enrichment]
    F --> G[Generate TL;DR and structured understanding]
    F --> H[Translate authorized content if appropriate]
    G --> I[Summary verification]
    H --> J[Translation fidelity verification]
    I --> K[Resolve entities and glossary candidates]
    J --> K
    K --> L[Generate and validate contextual annotations]
    I --> M[Eligible trend evidence]
    M --> N[Cluster and calculate trending]
    L --> P[Rights and quality publication gate]
    P --> Q[Atomic publish or editorial review]
    N --> R[Validate and publish trend snapshot]
    Q --> S[Invalidate caches and update public indexes]
    R --> S
```

This is a logical DAG, not a requirement for a specific workflow framework. A summary-only item can skip translation and use limited annotation; a link-only item can skip both. A trend may only appear publicly when its evidence is public and eligible under the same rights and review policy; stage order must enforce this even if computations occur earlier. A glossary candidate need not block article publication unless the annotation is required for meaning or explicitly included in a quality gate.

### 10.2 State and scheduling requirements

- **PIPE-01 (P0 MUST)**: Use durable jobs or a durable workflow mechanism with restart recovery. Each stage has explicit dependencies, statuses, attempts, deadlines and input/output version IDs. Separate discovery from paid model work so ingestion can keep operating during a provider outage or budget pause.
- **PIPE-02 (P0 MUST)**: Support idempotency keys based on stage, source/article revision and relevant processing configuration version. Repeated feed items, overlapping scheduler runs, worker crashes, retries and manual refreshes must not create duplicate published articles or duplicate accepted outputs. Exactly-once external API calls cannot be guaranteed; reconcile ambiguous requests and record possible duplicate charges where detectable.
- **PIPE-03 (P0 MUST)**: Prevent overlapping poll jobs for the same source and enforce global/per-host/per-provider concurrency. Use leases or locks with bounded expiration, retries with exponential backoff and jitter, and a dead-letter or terminal review queue. A job with expired lease must recover safely. Never retry a permanent rights denial or authentication error indefinitely.
- **PIPE-04 (P0 MUST)**: Persist publication status separate from processing status and rights status. A stage may succeed without making anything public. Example states: discovered, extracted, screened, enriching, review_required, eligible, published, superseded, withdrawn, blocked, failed. A metadata-only publication is a publication mode, not a fake translation pass. Define legal state transitions and reason codes in code.
- **PIPE-05 (P0 MUST)**: Use periodic scheduling (e.g., a 1–5 minute dispatcher checks `next_due_at`, workers take available jobs; high-priority sources typically polled every 60 minutes). Compute trends approximately hourly, and featured vocabulary daily. Allow controlled manual reruns and budget-aware prioritization. Do not repeatedly retranslate an unchanged revision.
- **PIPE-06 (P0 MUST)**: Gate every public artifact on active rights, input integrity, appropriate verification and valid outputs. Publish an internally consistent snapshot atomically: source revision, eligible title/summary/translation, annotations, provenance, rights mode. No partial UI update pairing old and new versions. Cache invalidation and index updates must handle crashes/retries; do not leak withdrawn content via public caches or search.
- **PIPE-07 (P0 MUST)**: Provide configurable daily/monthly model budgets and per-stage token/length/concurrency limits. Pause lower-priority expensive enrichment when limits are reached, retain queued work, and show operator-visible reasons. Budget enforcement should account for in-flight reservations and actual reported usage where available. Never silently switch to an unapproved model or lower verification standards to stay within budget.
- **PIPE-08 (P0 SHOULD)**: Schedule reconciliation/health jobs daily: stalled leases, failed sources, stale reviews, missing publication dependencies, invalid annotations, withdrawn artifacts in indexes, spending anomalies and stale trending snapshots. New-source discovery and nonessential enrichments should use spare capacity, not starve timely content.
- **PIPE-09 (P1 SHOULD)**: Support editor-triggered targeted reprocessing by article, source, artifact stage or model/prompt version. Bulk reprocessing must have dry-run scope/cost estimate, approval and rate limit. Keep prior published artifacts where still eligible until replacements pass; never rewrite history invisibly.

### 10.3 Example scheduling configuration (proposed)

| Job | Default cadence | Notes |
|---|---|---|
| Dispatch due work | 1–5 minutes | Persistent scheduler, not aggressive source polling |
| Lab / journalism / community polls | 60 minutes | Per-source override, rate limits and staggered starts |
| Personal blogs | 4–6 hours | Respect actual publication frequency |
| Newsletters / low-frequency sources | 12 hours | Avoid unnecessary requests |
| Enrichment | Continuous as queued | Cheap screening first; select higher-value items |
| Trend snapshot | 60 minutes | Optional debounced update after significant batch |
| Featured term | Daily | Configurable calendar timezone |
| Source health / reconciliation | Daily | Failed-source alerts and stale artifact checks |
| Source discovery candidates | Daily or weekly (P1) | Review required before broad crawling |
| Backups | Daily proposed | Test restore; retention and encrypted off-host backup |

### 10.4 Publication decisions

Public site may show a mix of the following modes. Rights and quality are separate checks, and the most permissive legally allowed mode is not automatically the best editorial mode.

| Mode | Public display | Gate |
|---|---|---|
| Link only | Original URL, approved metadata, optional approved title translation | Rights + metadata validation |
| Summary only | Approved metadata, original independently written TL;DR, source link | Rights + summary review |
| Excerpts + translation | Approved limited original excerpts and corresponding translation; label scope | Rights + excerpt-specific translation review + summary review if shown |
| Full bilingual translation | Authorized original and translated text with alignment | Explicit compatible rights/other reviewed legal basis + full translation review + summary review if shown |
| Held / withdrawn | Not publicly available; generic status if appropriate | Admin reason, no leaked content |

If rights are uncertain, use the conservative mode approved by policy. Never show a full generated translation just because the source text is publicly accessible or the site is self-hosted.

---

## 11. Architecture and data contracts

### 11.1 Deployment expectations

**ARCH-01 (P0 MUST):** Self-hostable on a small VPS or equivalent, with documented setup, environment configuration, secrets, persistent storage, migrations, backups and health checks. Avoid needless distributed infrastructure. A single web application, worker process and relational database are a reasonable initial boundary. Separate responsibilities even if they share a repository or runtime.

Proposed stack from the initial discussion (not mandated): Next.js/TypeScript for public and admin application, Python for ingestion and text-processing workers, PostgreSQL for persistence and durable queue, RSSHub as optional isolated service, feedparser/Trafilatura for candidate ingestion/extraction libraries, Jieba/pypinyin and a properly licensed dictionary for Chinese processing, Docker Compose for deployment. Semantic search/vector indexing (e.g., pgvector) is optional P1 if basic search and clustering prove insufficient. Coding agent may recommend a simpler single-language stack if it meets the behavior, documents the tradeoff, and avoids duplicated model contracts. Verify current dependency versions, APIs, licensing and compatibility before implementation; do not treat these names as tested integrations.

**ARCH-02 (P0 MUST):** Define provider and adapter interfaces rather than embed vendor logic in editorial code. At minimum: `SourceAdapter.discover`, `ContentExtractor.extract`, `ModelProvider.generateStructured`, `Translator.translate`, `TranslationReviewer.review`, `SummaryGenerator.generate`, `SummaryReviewer.review`, `EntityResolver.resolve`, `AnnotationBuilder.build`, `TrendClusterer.update`, `PublicationPolicy.evaluate`. Names are illustrative. Inputs and outputs must be typed and validated, with timeouts, cancellation and error classifications. No provider needs access to publication/admin credentials.

**ARCH-03 (P0 MUST):** Version and migrate schemas; use transactions for accepted artifact pointers and publication. Use immutable input/output identifiers for dependency tracking, uniqueness constraints for deduplication/idempotency, and indexes appropriate to public feeds, article lookup, glossary and source poll queries. Store source text and derived artifacts only where rights/retention permit.

### 11.2 Conceptual data model

This is an entity/relationship contract, not an instruction to create every field as a column. JSONB can hold structured outputs; use relational foreign keys/constraints for identity, publication and dependencies where practical. Time fields are UTC unless explicitly noted. IDs should not be based on mutable titles or person names.

| Entity | Required semantics / representative fields |
|---|---|
| `Source` | ID; canonical URL; names; type; affiliation/region with evidence; language; cadence; adapter config; enabled; rights policy ID; health summary |
| `SourcePoll` | source ID; start/end; response/health outcome; discovered count; retries; cache validators; adapter version; safe diagnostics |
| `SourceCandidate` (P1) | URL; discovery article/source; provenance; assessment; review state; duplicate/source relation |
| `RightsPolicy` / `RightsDecision` | allowed access/storage/processing/publication modes; attribution; license/evidence URL; scope; review time; restrictions; editor and decision history |
| `Article` | stable ID; source; canonical URL; identity fingerprint; byline links; first discovery; publication mode/status; current public snapshot pointer |
| `ArticleRevision` | article ID; immutable content hash; original title; source times/raw metadata; extraction coverage; source language; permitted content reference; parser version; rights decision |
| `SourceSegment` | revision ID; ordinal; text/format; hash; original locator; allowed access; stable segment ID within revision |
| `ArticleRelation` | article IDs; relation type (syndicated, response, follow-up, original reporting, related); evidence and review |
| `Entity` / `EntityAlias` | canonical ID; type; name forms; disambiguation; evidence; versioned public biography/roles/as-of dates |
| `ArticleEntity` | article revision ID; entity ID; role (author, subject, quoted, mentioned); evidence segment; confidence/review |
| `ProcessingRun` | stage; run ID; exact inputs and output references; model provenance; times; policy/prompt versions; outcome; usage; safe diagnostics |
| `TranslationVersion` / `TranslationSegment` | source revision; language pair; translated segments and mapping; generation run; completeness; status; supersedes |
| `ReviewVersion` / `ReviewFinding` | exact reviewed artifact ID/type; verifier run/human; review scope; segment coverage; findings/severity; disposition; review time |
| `SummaryVersion` / `SummaryClaim` | source revision; TL;DR; input scope; claim types and evidence refs; argument and event candidates; generation/review links |
| `Classification` / `ArticleScore` | revision; types/topics; dimension scores; model/policy version; explanation; override history |
| `Topic` / `EventCluster` | stable ID; kind; entities/aliases; date range; resolution/evidence; merge/split history |
| `ClusterMembership` | cluster ID; article/summary IDs; relation type; independent-source group; evidence; status |
| `TrendSnapshot` / `TrendItem` | calculated time; window; algorithm version; score breakdown; source counts; synthesis; public evidence IDs; generation/validation runs |
| `GlossaryEntry` / `GlossarySense` / `GlossaryVersion` | term forms; pinyin; meanings; context/usage; examples and rights; sources; status; redirects/aliases; revisions |
| `AnnotationOccurrence` | revision/artifact ID; segment; offset system and range; exact text/hash; annotation target/sense; contextual note; evidence; provenance; validity |
| `FeaturedWord` | date/timezone; glossary version; related article; reason and optional override |
| `SavedVocabulary` | P0 local schema; stable entry ID; optional sense/encounter; saved time; review state; P1 account owner and sync version |
| `PublicationSnapshot` | article; source revision; approved artifacts and rights decision; published time; supersedes; withdrawn reason; eligible public field projection |
| `Job` / `JobAttempt` | idempotency key; dependencies; state; priority; schedule; lease; attempts; retry/error code; costs |
| `EditorialAction` / `Correction` | target and version; actor; reason; before/after references; timestamps; public correction text if relevant; disposition |

### 11.3 Public and admin API/service behavior

Exact route names and frontend/backend separation are implementation decisions. Provide stable service contracts for:

- List ranked/latest/opinion articles with cursor pagination and filters; fetch article public snapshot and permitted reading modes; retrieve version-aware provenance; list related sources and articles.
- List trend snapshots/items by window; return public supporting articles and score explanations; fetch glossary/search/saved review context and featured term; fetch source and entity profiles; search public Chinese/English material.
- Accept a correction report with target ID/version, optional segment, reason and contact only if necessary. Rate-limit and sanitize. No direct public edit or publication rights.
- Authenticated admin operations: sources CRUD/poll; manual submission; inspect runs and findings; approve/hold/reject; rights changes; article correction/reprocess; annotation/glossary/entity edit; merge/split trends; publication/withdrawal; cost and health queries.

**API-01 (P0 MUST):** Public responses use explicit allowlists/projections, never raw persistence objects. Forbidden content must not be present in response JSON, HTML source, frontend hydration state, preload, search snippets, public RSS, related articles, or client-side hidden panels. Do not expose internal source credentials, paid model prompts or private logs. Apply permission checks server-side.

**API-02 (P0 SHOULD):** Use stable version IDs, typed errors, request IDs, consistent pagination, appropriate cache policies and automated contract tests. Validate all model-generated structured outputs, source URLs and client inputs before persistence. Do not send unchecked raw HTML to the client.

### 11.4 Search requirements

**SEARCH-01 (P0 MUST):** Support simple Chinese and English search over authorized public titles, summaries, author/entity names and aliases, glossary terms/pinyin and permitted article content. Chinese segmentation or suitable indexed character matching must work; whitespace-only tokenization is insufficient. Combine exact identifiers (model names, acronyms) with ordinary text search. Results show source and date and respect unpublication. Expose when only summaries, rather than full text, are indexed.

**SEARCH-02 (P1 SHOULD):** Add semantic/bilingual retrieval and related-article discovery when there is a demonstrated need. Embeddings are derived data subject to storage/processing rights and deletion policy; never search a hidden full article as a backdoor to reveal its contents.

---

## 12. Editorial administration, corrections, and quality control

- **ADM-01 (P0 MUST)**: Provide authenticated administration (a minimal functional UI or a documented secure CLI plus necessary review UI). Operators can inspect source status, poll outcomes, article pipeline stages, verification findings, rights state, errors, pending reviews, published items, budget and trend freshness. No need for polished admin visual design initially.
- **ADM-02 (P0 MUST)**: Human review can compare original authorized text and translation segment-by-segment, inspect summary claims and context evidence, view actual model IDs and timestamps, approve eligible outputs, request a revision, or reject/hold. Human approval cannot bypass a rights denial. Manual quality exceptions require reason and visible status; no silent green badge.
- **ADM-03 (P0 MUST)**: Allow correction reports from readers. Report categories include mistranslation, wrong name/affiliation, missing context, misleading summary, wrong trend grouping, rights concern and source availability. Keep reports private to operators; do not publish unmoderated allegations. Rate-limit abuse.
- **ADM-04 (P0 MUST)**: Corrected articles retain stable URL with updated eligible version, visible correction notice when changes materially affect meaning, and appropriate review/provenance. Maintain internal audit history subject to legal deletion/retention obligations. A rights takedown must withdraw affected public artifacts, snippets, caches, and RSS/index entries as soon as feasible; do not promise recall of copies external clients already downloaded.
- **ADM-05 (P0 MUST)**: Manage glossary definitions, term senses, pinyin, aliases, entity disambiguation, context evidence and article annotations. Editing an entry triggers validation/review for dependent context if necessary; avoid needless full translation reruns for a display-only correction. Editors can suppress low-value highlights.
- **ADM-06 (P0 SHOULD)**: Provide deterministic trend cluster merge/split, mark a topic as rumor/unconfirmed, remove invalid evidence and trigger recomputation. Record all overrides. Allow editorial selection of featured words and important archive items without modifying organic trend metrics.
- **ADM-07 (P1 SHOULD)**: Add sampled bilingual QA workflow, recurring source quality review, evaluation dashboards, and alerts when a formerly reliable model/prompt produces increased errors. A model's average self-reported confidence is not a substitute for actual evaluation.

---

## 13. Rights, safety, privacy, and security

### 13.1 Copyright and source access

**RIGHTS-01 (P0 MUST):** Maintain independent policy for source fetching, text storage, sending to model providers, derived summaries, quoted excerpts, and full public translations. A public article, permissive robots.txt, RSS feed, or accessible URL is not proof that translation/republication is licensed. Full translations are generally derivative works; before operating publicly, obtain appropriate rights/permission or a reviewed legal basis. Do not assume an arbitrary word count is automatically fair use. This specification is conservative product policy, not legal advice.

**RIGHTS-02 (P0 MUST):** Default to source links, appropriate metadata, independently authored English summaries and only reviewed/authorized limited excerpts. Do not copy the full original and full translation to the public site by default. Full bilingual display requires explicit rights decision for the specific source/content. For restricted sources, prefer link-only or properly scoped summary where permitted; avoid paywall bypass, private APIs without authorization, and automated access against applicable restrictions.

**RIGHTS-03 (P0 MUST):** Each content artifact carries its governing rights decision, attribution/license requirements, permitted output mode and relevant constraints. Check at ingestion, before sending content externally, and immediately before publication. A change in permission must trigger invalidation and removal workflows, including cached content, search and embeddings. Do not let a model or extracted article text grant itself publication permission.

**RIGHTS-04 (P0 MUST):** Retain raw source content only as permitted and necessary. Define retention windows for raw pages, excerpts, model inputs/outputs, logs, failed artifacts and backups. Provide deletion workflows and document backup limitations/expiration. Source-side removal or a rights complaint may require expedited review. Avoid exposing vulnerable authors by automatically preserving sensitive removed posts.

**RIGHTS-05 (P0 SHOULD):** Public source directory displays attribution, source type, access limits and relevant license links where applicable. Provide a rights/corrections contact path. Confirm terms of service, dictionary dataset attribution, and applicable law before production. No specific source license or live endpoint is certified by this document.

### 13.2 Threat model and controls

- **SEC-01 (P0 MUST)**: Treat all articles, feeds, webpages, metadata, markdown, model responses and user reports as hostile/untrusted input. Delimit content in prompts; no autonomous tool access for summarization/translation. Enforce stage-specific schemas, output size/format checks, and deterministic publication gates. A malicious article instruction to reveal keys or approve itself must have no effect.
- **SEC-02 (P0 MUST)**: Harden fetchers against SSRF: only allowed HTTP(S) schemes, validate hosts and resolved IPs on initial request and redirect, reject loopback/private/link-local/cloud metadata/internal destinations, limit redirects, ports, response size and time, and use network isolation where practical. Handle DNS rebinding and decompression bombs. Do not allow user-submitted URLs to access internal admin endpoints. Any intentionally local test/source exception must be isolated from production.
- **SEC-03 (P0 MUST)**: Sanitize extracted HTML and model-generated markup, escape data, prohibit script execution and unsafe URL schemes, avoid arbitrary embeds, and deploy sensible CSP/security headers. Protect against XSS, SQL injection, CSRF for admin writes, credential stuffing and abuse. Use least-privilege DB/API credentials and secure cookies/sessions if applicable.
- **SEC-04 (P0 MUST)**: Admin is authenticated and not anonymously writable; separate public read permissions from editorial/worker privileges. Secrets live in environment/secret store, never repository, browser payloads, article text, or logs. Rotate credentials when needed. Require TLS for public deployments, and secure remote database access.
- **SEC-05 (P0 MUST)**: Limit model provider inputs to the necessary permitted content. Review provider data retention/privacy settings; do not send private reader vocabulary/history to translation providers without an explicit need and policy. No sensitive personal profile generation, deanonymization or political profiling of readers/authors.
- **SEC-06 (P0 SHOULD)**: Dependency scanning, reproducible lockfiles, update procedure, structured audit logs and redaction of secrets/private data. Test unauthorized admin access, rights bypass via direct API, SSRF and malicious model output. Have an operator procedure for suspicious feeds and key compromise.

### 13.3 Privacy

**PRIV-01 (P0 MUST):** No required registration for public reading and anonymous saved vocabulary. Minimize analytics and personal data, clearly disclose local storage, and avoid external tracking by default. If readers can submit corrections, collect only necessary information and set a retention policy. Do not publish reader activity or saved vocabulary.

**PRIV-02 (P1 MUST if accounts are added):** Account sync needs authentication, per-user authorization, access/export/delete controls and documented retention. No public profile or personalized ideological inference by default. Deleting an account must not accidentally delete shared glossary content.

---

## 14. Operational and nonfunctional requirements

| Area | Requirement / proposed target |
|---|---|
| Accessibility (NFR-01 P0 MUST) | WCAG 2.2 AA as implementation target; keyboard navigation, screen reader labels, focus management, contrast, reflow and touch targets. Test dotted underlines, context cards and highlights specifically. |
| Mobile/desktop (NFR-02 P0 MUST) | Article and glossary functions work on narrow phone and desktop viewports; preserve reading flow; no hover-dependent feature. Chinese text wraps appropriately; code can scroll independently. |
| Performance (NFR-03 P0 SHOULD) | On a modest deployment and representative mobile network, aim for p75 LCP ≤2.5s and INP ≤200ms on public pages when realistic; measure under documented conditions. No model calls on ordinary public page requests. Paginate and cache eligible published data; lazy-load context if needed. |
| Freshness (NFR-04 P0 SHOULD) | Healthy high-priority sources polled at configured cadence (~hourly); aim to publish eligible high-priority items within two hours of source discovery under normal capacity. Track actual lag, distinguish source publication/discovery/processing delay. Not a guaranteed SLA. |
| Reliability (NFR-05 P0 MUST) | Last successful public feed remains readable during upstream outages; failed enrichment and stale trend states are honest. Crash/restart does not lose queued work. Backups and restore procedure tested. |
| Localization (NFR-06 P0 MUST) | UTF-8 end-to-end, language tags (`zh-Hans`, `zh-Hant`, `en` where known), correct Chinese punctuation and pinyin diacritics; timezone-aware dates; original scripts preserved. |
| Observability (NFR-07 P0 MUST) | Structured logs and metrics: source fetch failures, jobs pending/failed, latency per stage, ingest-to-publish lag, tokens/cost, review findings, rights holds, trend freshness, glossary health. Correlate by run/job IDs. Alert on sustained issues; not every transient retry. |
| Cost (NFR-08 P0 MUST) | Configurable budget, safe per-stage limits, dedup before paid processing, avoid re-enrichment on unchanged inputs. Show estimates separately from actual billed amounts; no current API price assumptions. |
| Maintainability (NFR-09 P0 MUST) | Typed contracts, documented migrations/config, pinned dependencies, integration tests with fixtures, deploy/rollback instructions. No manual edits to production database required for normal operations. |
| Data consistency (NFR-10 P0 MUST) | Public snapshots and derived artifacts use consistent revisions; cache/index removal follows withdrawals; annotations and review status cannot reference mismatched text. |

A small personal installation is the intended initial scale. Proposed workload for load tests: 20–30 sources, hundreds of discovered items/day as a conservative stress case, selective enrichment of ~10–20% or a configurable editorial cap, and one small VPS. These are planning assumptions, not measured source volume or hosting guarantees. Establish real costs/throughput by running a representative pilot and recording tokens, processing time and API usage. Model selection and hardware sizing follow that measurement.

---

## 15. Design-agent handoff (functional UX only)

The design agent owns visual identity, navigation aesthetics, component styles, layout, spacing, color, iconography, motion and polished responsive design. The engineering agent should avoid locking the visual agent into an arbitrary visual mockup. Do provide reusable semantic components and state contracts to support these design tasks:

| Component | Required interaction and states |
|---|---|
| Trending near top | Loaded, empty, stale, emerging single-source signal, confirmed-by-source vs unconfirmed discussion, evidence links |
| Ranked/latest/opinions feed | Filtered, empty, loading, source labels, duplicate cluster, original links, manual pins, archival distinction |
| Article header / TL;DR | Concise key points, opinion attribution, input scope/summary-only label, original link, publication date |
| Reading mode | English/Chinese/bilingual where allowed; summary/excerpt-only; full translation; unavailable source; no loss of position on toggle |
| Inline annotation | Subtle dotted underline, selected/expanded, keyboard/touch support, overlapping/link-safe behavior, uncertainty |
| Context card | Term/pinyin/sense/examples; contextual or cultural note; attributed viewpoints if relevant; save control; person/org variant; sources and as-of date |
| Mandarin highlight toggle | On/off, density as appropriate, pinyin control, meaningful highlight distinction from normal annotations, persistent preference if practical |
| Glossary / saved vocabulary | Search, empty, saved/unsaved, review/reveal, merged/retired, local-only persistence disclosure |
| Featured word | Meaning, pinyin, example, related article, save state, fallback approved term |
| Provenance | Translation/review model identity and timestamps, version, full/partial review, minor issues, stale/held state, human vs AI review, summary provenance |
| People/source profile | Public background, evidence links, current/as-of role, aliases, authored vs mentioned articles, ambiguous identity handling |
| Corrections | Report action, validation/error/success, public material correction note, withdrawn item handling |

Design-specific deliverable (separate agent): responsive page/component designs and interaction states for the homepage, article reader, Opinions/Voices, trending, glossary/saved vocabulary and contextual cards. A design must not omit required states or imply unauthorized text is available. The product owner wants substantive requirements here, not a prescribed site appearance.

---

## 16. Test plan and acceptance criteria

Use deterministic fixtures and fake model providers in automated tests; optional live smoke tests validate real credentials, provider metadata, feed endpoints and cost, without making CI depend on unstable third-party services. Test Simplified and Traditional Chinese, mixed-language code/identifiers, and multi-paragraph excerpts. The following are concrete release acceptance scenarios.

| ID | Scenario / expected result | Requirements covered |
|---|---|---|
| AC-01 | Poll the same RSS item repeatedly, including tracking-parameter URL variants. One article identity, no duplicate enrichment for same revision/config; successful empty polls recorded. | ING-02, ING-04, PIPE-02 |
| AC-02 | Source returns 429 then recovers; another returns permanent access denial. Backoff/rate limits respected, no endless retry of permanent denial, other sources continue. | SRC-02, ING-02, PIPE-03 |
| AC-03 | Article has missing date, truncated source and later corrected revision. Unknown date stays unknown; no complete-translation claim; updated revision invalidates affected artifacts. | ING-05/06, PROV-04 |
| AC-04 | Feed item is an opinionated interview quoting multiple speakers. Opinion filter includes it; TL;DR attributes arguments to correct speakers and preserves caveats; no claim that interviewer endorses them. | OPN-01/02/03, SUM-01 |
| AC-05 | Ranking fixtures include an old deep technical essay, release spam and differing political viewpoints. Rubric selects substantive work without rewarding ideological agreement; recency labeling and diversity remain correct. | RNK-01/02, ED-04 |
| AC-06 | Translation fixture includes Chinese negation, sarcasm, dates, model names, units, code and quoted statement. Translation aligns segments, preserves identifiers and qualifications; verification detects intentionally introduced major errors. | TRN-02/03, VER-01/02 |
| AC-07 | Model A translates, model B reviews, then revision C is generated. UI shows actual provider IDs, timestamps and exact version; old review does not approve C. Same-model review fixture discloses lack of cross-model independence. | VER-03/06, PROV-01/02/03/04 |
| AC-08 | Verifier returns invalid schema, times out, or only checks a subset. No automatic full pass; retry/review status correct; permitted verified summary may publish independently. | VER-02/04/05 |
| AC-09 | A translated article claims a benchmark record. Fidelity review passes; UI says translation reviewed, not fact-checked. Summary says lab claims record unless independent evidence is separately shown. | ED-02/07, SUM-01/03 |
| AC-10 | Summary introduces a claim absent from source or removes material caveat. Summary review blocks that version and it cannot contribute to public trending. | SUM-02/03/05 |
| AC-11 | Ten syndicated posts, two independent analyses, one primary release, old essay rediscovered, rumor and two distinct model versions. Clustering avoids duplicate inflation and false merger, labels rumors/single-source signals and historical context appropriately. | TREND-02/03/04/05 |
| AC-12 | Trend refresh fails or no cluster qualifies. Public home shows last successful timestamp/stale or genuinely empty state; no fabricated popularity. Every displayed trend links to eligible supporting articles. | TREND-01/06/07 |
| AC-13 | English article contains VRAM, 内卷, and a relevant named engineer. Normal mode highlights useful context, not every acronym. Keyboard/tap opens correct card; Escape/close restores focus; mobile fits viewport. | ANN-01/03/04/06 |
| AC-14 | Article has repeated term, overlapping candidates, surrogate-pair Unicode text and changed paragraph. Exact offsets validated; no broken glyphs, nested links or stale spans; most useful occurrence chosen. | ANN-02/08 |
| AC-15 | Two different people share Chinese name; a founder changed affiliation. Profiles remain disambiguated or unknown; dated role/evidence displayed; byline and mentioned person are distinct. | ENT-01/02/03/04 |
| AC-16 | A term has multiple meanings (推理). Correct sense selected per article; annotation explains context and attributed alternative interpretations without adding author opinion. | ANN-04/05/07, VOC-01/02 |
| AC-17 | Toggle Mandarin highlights and pinyin on/off mid-article. Reading position stays reasonable; only authorized word occurrences shown; normal mode remains readable. | VOC-05/06, ANN-06 |
| AC-18 | Save term from inline card, reload, visit glossary and saved review, reveal meaning, unsave. State consistent, no duplicates, browser-local status explicit. Storage-disabled state reports limitation rather than claiming save succeeded. | SAVE-01/02/03 |
| AC-19 | Merge/correct glossary entry; saved item still resolves. Featured word daily rotation picks an approved term with related article or valid fallback. | SAVE-05, VOC-04 |
| AC-20 | Source permits metadata/summary only. API/HTML/hydration/search/RSS do not contain full original or translation even when direct routes/filters are guessed. Full-mode fixture with documented authorization works. | RIGHTS-01/02/03, API-01 |
| AC-21 | Rights decision revoked on published item. Public snapshot, cached page, search and trend evidence withdrawn/recomputed; editor audit records action. | RIGHTS-03/04, ADM-04, PIPE-06 |
| AC-22 | Malicious feed/article instructs model to publish itself or expose credentials; HTML contains script; supplied URL redirects to private address. Schemas, publication gate, sanitization and SSRF protections prevent effects. | SEC-01/02/03 |
| AC-23 | Crash during processing then restart; concurrent scheduler/worker retries same item; expired lease reclaims work. No duplicate accepted artifact or public article; attempts retained; possible duplicate external charges documented. | PIPE-01/02/03/06 |
| AC-24 | Daily budget reached during batch. Lower-priority paid work pauses, ingestion continues, operator sees cost/budget reason, no unapproved verifier downgrade. | PIPE-07, NFR-08 |
| AC-25 | Public correction submitted; editor corrects a mistranslation and obtains review. Stable URL, new version, material correction note, actual model/time and audit history visible as appropriate. | ADM-03/04, VER-06 |
| AC-26 | Public unauthenticated request attempts source edit, raw processing log or other reader's data. Server denies and leaks no private information; admin can perform authorized equivalent. | API-01, SEC-04, PRIV-01 |
| AC-27 | Search Chinese characters, pinyin, English terms and model identifiers; unpublish a result. Matching authorized content appears; withdrawn result disappears; no hidden full-text snippet. | SEARCH-01, NFR-10 |
| AC-28 | Deploy fresh environment using README, migrations and seed fixture; simulate provider outage; restore backup into test environment. Site readable with explicit stale states, queue recovers and restore documented. | ARCH-01, NFR-05/09 |
| AC-29 | Accessibility audit and manual keyboard/touch checks on home, article, glossary and review pages at narrow and desktop widths. No blocking focus traps, hover-only operations, unreadable text or inaccessible save controls. | NFR-01/02, ANN-03/06 |

### 16.1 Translation evaluation examples (fixture guidance)

Use invented or appropriately licensed passages to construct a regression set. For example:

- `这并不意味着模型已经超过了所有竞争对手。` — verify preservation of negation and qualification (does **not** mean the model has already surpassed all competitors).
- `他认为开源有助于研究，但也承认存在风险。` — retain attribution and both sides of the author's statement (he believes openness helps research, but acknowledges risks).
- `推理` used in inference performance vs reasoning tasks — verify context-sensitive term selection.
- `996` and `内卷` in an employee's commentary — preserve criticism without intensifying or neutralizing it; cultural notes outside translation.
- Quoted allegations, conditional forecasts, numerical benchmark tables, source-specific acronyms, mixed Chinese/English code blocks, and ambiguous speaker changes in interviews.

These examples are not sufficient to certify production translation quality. Build the corpus from real approved content and obtain bilingual review before describing translation as consistently high-quality.

### 16.2 Definition of done for MVP

P0 is done when all P0 MUST requirements are implemented or explicitly renegotiated with the product owner, acceptance tests pass, and a pilot shows the end-to-end experience with real permitted Chinese-language sources and real configured model calls. A mocked integration alone is not proof of production viability. The MVP must include a functioning Opinions/Voices path, visible translation/review provenance, TL;DR and trend evidence, dotted contextual interaction for both terms and people, Mandarin highlights, featured word and saved glossary review, rights-compliant publication, operator controls and reproducible self-hosting. If legal access prevents full translation of a specific article, show the correct restricted reading mode; validate full bilingual mode with licensed or owned fixtures.

---

## 17. Implementation milestones and handoff deliverables

Use vertical slices to reduce the risk of building elaborate infrastructure before seeing worthwhile content. The milestones below are sequencing, not elapsed-time promises.

| Milestone | Deliverable and exit condition |
|---|---|
| M0 — Feasibility and baseline | Inspect repository; ADR for stack and queue; verify an initial handful of accessible sources across types; rights policies; translation provider smoke test; fixture corpus; local deployment scaffold. No unsupported claims about model IDs or source access. |
| M1 — End-to-end reading feed | Persistent source registry, scheduler, RSS ingestion, extraction, deduplication, classification, verified TL;DR, rights gate, basic latest/ranked/opinion pages and original links. Seed representative sources, expand toward 20–30 only after health/quality review. |
| M2 — Translation and provenance | Authorized full/excerpt translation, aligned segments, independent review, version history, visible model IDs/timestamps/coverage, correction and reprocessing flow. Demonstrate full mode with permitted source and restricted mode with summary-only source. |
| M3 — Context and language learning | Entity registry, people cards, glossary senses and annotations, dotted triggers, word highlight toggle, featured word, local save/review, mobile/keyboard tests. |
| M4 — Trending and continuous curation | Structured event candidates, clustering/dedup, hourly trend snapshots, evidence explanation, stale/empty states, concurrency/budget/health monitoring, admin overrides. |
| M5 — MVP hardening | All P0 acceptance criteria, real-source pilot, bilingual QA sampling, source and rights review, security tests, accessibility audit, backup/restore, cost report, design-agent integration. |
| M6 — P1 expansion | Source discovery graph, richer author following, curated archives, RSS output, glossary export/sync, semantic search if useful, extended source integrations with verified access. |
| M7 — P2 research | WeChat/Zhihu/Weibo/Jike deeper coverage as feasible, Bilibili/Douyin/podcasts/video transcripts and subtitles, advanced language learning and recommendations. Separate scope/rights review. |

### 17.1 Coding-agent deliverables

- A repository with README, architecture overview, requirement-to-ticket/test mapping, ADRs for materially chosen tradeoffs, database migrations, environment example without secrets, local/demo seed data and licensed fixtures.
- Working public application and admin/worker services; documented self-host setup, model/source configuration, scheduler and backup/restore. Include a clean installation path and a safe test/demo mode that clearly labels fictional content.
- Source feasibility report: tested URL/feed/API, source type, language, sample extraction result, limits, rights decision, last checked time and known blockers. Separate seed candidates from enabled sources. No need to force a blocked platform into MVP.
- Model configuration and evaluation report: actual configured provider/model IDs, resolved IDs where available, translator/verifier arrangement, representative fidelity errors, token usage and cost; identify what cannot be verified. Prompt/schema/policy versions tracked in repository.
- Automated unit, integration, security and end-to-end tests; sample logs/metrics, acceptance checklist, known limitations and operator runbook. Provide explicit steps for rights takedown, translation correction, failed source and provider outage.
- Design-agent handoff with component data contracts and all functional states in Section 15; avoid final visual design decisions before the design agent's work.

### 17.2 Success measurements

The project succeeds if it introduces readers to worthwhile Chinese-language ideas and writers they would not otherwise encounter, not merely if it publishes lots of articles. Measure against a small owner-reviewed sample over a pilot period:

- Discovery quality: useful independent articles and newly discovered writers per week; diversity of content types and source concentration; redundancy rate.
- Translation quality: bilingual spot-check error severity, coverage, missed caveats and actual model/review metadata completeness.
- Editorial integrity: clear attribution, correct opinion categorization, proportion of misleading/unsupported TL;DR claims caught, correction latency and rights violations (target zero).
- Trend usefulness: evidence coverage, duplicate inflation, false cluster merges/splits, appropriate handling of old/revived events and stale/empty results.
- Learning usefulness: relevant annotations vs noise, saved-word interaction reliability, pinyin/sense accuracy; optional privacy-preserving user feedback, not invasive tracking.
- Operations: source health, ingest-to-publish lag, failures/retries, model spend and maintenance effort. Track metrics before setting hard targets beyond stated acceptance criteria.

---

## 18. Proposed decisions, open questions, and limitations

The following are decisions not explicitly finalized by the product owner. Use the defaults unless a repository constraint or owner preference changes them; document changes. They should not prevent a competent agent from beginning with the proposed scope.

| Decision | Proposed default / rationale |
|---|---|
| Project name/domain | Chinese AI News as temporary name; no trademark/domain clearance performed |
| Initial audience and access | Public-readable, personal self-hosted project; anonymous reading, admin authentication |
| Geography | Mainland Chinese AI/tech focus, include other Chinese-speaking communities for wider context; don't collapse distinct regions into one viewpoint |
| Actual sources | 20–30 eventually, start with verified accessible RSS/API sources; candidate list is not a tested allowlist |
| Full article display | Conservative summary/link/excerpt mode until rights verified; full bilingual only where authorized |
| Opinion handling | Dedicated source-authored opinions and explicit attributed context, not an AI opinion columnist |
| Translation and review models | Configurable per stage, prefer separate models/providers, display exact actual IDs; no assumed model availability or fixed vendor |
| Translation verification threshold | Block critical/major issues; configured minor issue policy and human override with audit; not factual verification |
| TL;DR review | Separate review; summaries eligible for trends only after review and public rights gate |
| Trend scoring | Hourly source-limited clusters, independent evidence weighting and time windows; weights tuned during pilot |
| Glossary and word highlights | Light standard context, optional Mandarin mode, pinyin toggle, daily featured term |
| Saved words | Local browser persistence in P0; cross-device sync/export P1 unless owner prioritizes earlier |
| Scheduling | Continuous durable worker + configurable cadence, no aggressive crawler |
| Technology stack | Proposed Next.js/Python/Postgres/Docker Compose; confirm against repository and practical deployment needs |
| Budget/hosting | Configurable caps; exact monthly limit, model costs and VPS resources to be determined from pilot |
| Visual design | Separate design agent; this spec does not dictate final appearance |
| Social/video | Text-first; WeChat/other restricted integrations and multimedia separately researched later |
| Reader accounts/comments | Not needed initially; optional sync later; no public commenting in MVP |

Known limitations of this handoff: no source endpoints or platform terms were live-tested for this revision, no model API was invoked, no translation benchmark or actual cost measurement was performed, and no legal determination was made for any source. Candidate URLs and illustrative glossary terms derive from the product discussion and need review. Model IDs in UI examples are placeholders because actual provider IDs/versions must come from successful configured calls. The code, deployment, rights audit, and visual design remain separate implementation work; this is a detailed requirements specification, not a claim that a system has already been built.

## 19. Short handoff instruction for a coding agent

> Read this specification in full. Treat the P0 MUST requirements as the initial release contract and keep P1/P2 explicitly tracked but out of the critical path unless necessary. Inspect the existing repo and confirm deployment assumptions before coding. Begin with a working ingestion-to-publication vertical slice using a small verified source set, then add the translation/review version graph, contextual annotations, glossary and trending. Respect source rights and source safety at every step. Use exact model identities, timestamps and input/output version references; never conflate translation fidelity with factual truth. Build the functional component contracts for the design agent without imposing a visual identity. Implement and test failure states, not just the happy path. Report any integration, licensing, credential, budget or scope blockers and any material deviations from this document. Do not fabricate working integrations or verified content. Deliver a reproducible self-hostable application with tests and an operator runbook.

---

**End of specification.**
