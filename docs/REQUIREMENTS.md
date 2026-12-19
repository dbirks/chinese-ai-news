# Requirement traceability — spec → code → tests

Maps every requirement ID in `chinese-ai-news-product-spec.md` to the code that implements it and the test that
exercises it. Requirement text is abbreviated (≤ 12 words); read the spec for the normative wording.

**Status vocabulary**

| Status | Meaning |
| --- | --- |
| `implemented` | Code exists **and** an automated test (server pytest or web vitest) exercises the behaviour. |
| `implemented (untested)` | Code exists; no automated test found. |
| `partial` | Something exists but a named clause does not — see the footnote under the table. |
| `renegotiated` | A decision in `docs/DECISIONS.md` changed the MVP scope; cited as D-xxx / ADR nnnn. |
| `P1 – not in scope` | Milestone is later-stage (`docs/IMPLEMENTATION.md` "Later"). |

Honesty notes: the Playwright suite lives in `e2e/` (AC-13/17/18/20/29, search, masthead, axe + the screenshot record)
and runs against the real API with `cain demo seed` content; CI's `e2e` job gates image publishing. Dependency updates arrive as Dependabot PRs (`.github/dependabot.yml`); there is no
`pip-audit`/`pnpm audit` CI job. Accessibility is audited by `e2e/tests/a11y.spec.ts` (axe, desktop + phone). Cost
figures are tokens, not billed dollars (ADR 0003).

**Path convention**: full paths are relative to the repo root; inside table cells a module is written relative to
`server/src/cain/` (e.g. `pipeline/screen.py`) or `web/src/` (e.g. `components/feed/StoryList.tsx`), and test files
relative to `server/tests/` or `web/src/`.

---

## §1.3 Editorial principles

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| ED-01 | P0 MUST | Attribute claims; never change the source's stance | implemented | `server/src/cain/prompts/summarize.v2.md` (rules 2–3), `prompts/translate.v1.md`, `pipeline/review_summary.py` | `server/tests/acceptance/test_ac_ingest_summary.py::test_ac04_interview_keeps_arguments_attributed_and_shows_in_voices`, `::test_ac09_lab_record_claim_stays_a_claim_and_is_only_reviewed_not_fact_checked`, `server/tests/test_enrich_summary.py::test_summarize_drops_unknown_evidence_and_flags_unsupported_bullets` |
| ED-02 | P0 MUST | Distinguish primary, reported, research, commentary, AI text | implemented | `pipeline/schemas.py:ScreenOutput.source_relationship`, `schemas.TldrClaim.claim_type` | `test_ac_ingest_summary.py::test_ac09_lab_record_claim_stays_a_claim_and_is_only_reviewed_not_fact_checked` (claim types survive to the public doc), `server/tests/test_enrich_summary.py::test_screen_stores_classification_and_score_with_policy_version` |
| ED-03 | P0 MUST | Preserve qualifiers, tone, satire, omissions transparently | implemented | `prompts/summarize.v2.md` r3, `prompts/translate.v1.md`, `pipeline/review_translation.py` | `server/tests/test_translate.py::test_dropped_negation_is_caught_by_the_reviewer`, `acceptance/test_ac_translation_trends.py::test_ac06_major_omission`, `test_enrich_summary.py::test_summarize_drops_unknown_evidence_and_flags_unsupported_bullets` |
| ED-04 | P0 MUST | No ideological reward in ranking; comparable standards | implemented | `prompts/screen.v2.md` (score rule: "Do NOT reward or penalize political viewpoints"), `pipeline/ranking.py` | `acceptance/test_ac_ingest_summary.py::test_ac05_rubric_selects_the_deep_essay_and_keeps_both_viewpoints`, `test_enrich_summary.py::test_screen_archival_essay_scores_without_freshness_signal` |
| ED-05 | P0 MUST | Availability of sources ≠ public opinion; censoring stated | implemented | `web/src/pages/SourcesPage.tsx` (caveat copy), `server/config/sources.yaml` | `web/src/components/feed/feed.test.tsx` ("shows the sampling caveat and rights wording in words") |
| ED-06 | P0 MUST | Include criticism/failure/censorship topics; monitor mix | implemented (admin Overview content mix, `test_final_gaps.py`) | `prompts/screen.v2.md` (topics: `safety`, `policy`, `labor`, `censorship`), `api/feeds.py:home` sections | `test_enrich_summary.py::test_screen_stores_classification_and_score_with_policy_version` (topic capture only) |
| ED-07 | P0 MUST | Never present verification as fact-checking; show what was checked | implemented | `web/src/components/Footer.tsx` ("Translation review is not fact-checking."), `web/src/components/article/HowThisWasMade.tsx` ("…it does not fact-check the article"), `publish/gate.py` | `acceptance/test_ac_ingest_summary.py::test_ac09_lab_record_claim_stays_a_claim_and_is_only_reviewed_not_fact_checked` (asserts no "fact-check" wording anywhere in public payloads), `article.test.tsx::'names the models in friendly words, with the date and the no-fact-check caveat'`, `e2e/tests/article.spec.ts` |
| ED-08 | P0 MUST | Protect vulnerable authors; no deanonymising, careful removals | renegotiated (D-025) | `prompts/annotate.v1.md` ("Never add biography, affiliation, nationality, ideology"), `pipeline/annotate.py` note filter, `publish/withdraw.py` | `server/tests/test_annotate.py::test_notes_that_look_like_citations_are_not_stored`, `::test_unresolved_mention_keeps_article_only_context` |

¹ ED-06: the topic taxonomy carries criticism/censorship/labour items and no quota is imposed, but nothing monitors
the resulting content mix (no by-topic view in `admin/service.py:overview`).
² ED-08: enforcement is prompt-level plus the article-only-context rule; there is no pseudonym/sensitive-attribute
policy in code and no "sensitive removal" escalation beyond ordinary withdrawal, and neither clause is tested.

## §2.1 Feed behaviour

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| UX-01 | P0 MUST | Cards expose titles, source, author, date, type, teaser, mode | implemented | `publish/projection.py:STORY_CARD_KEYS`, `web/src/components/feed/StoryList.tsx`, `web/src/components/home/TopPick.tsx` | `server/tests/test_api_public.py` (feed/section/cursor tests), `web/src/components/feed/feed.test.tsx` ("mode chip", "both ages"), `web/src/components/home/home.test.tsx` ("marks link-only stories…") |
| UX-02 | P0 MUST | Latest plus ranked/curated view; type/topic/source filters | implemented³ | `api/feeds.py:latest,ranked,voices,home`, `api/public.py`, `web/src/pages/TopPage.tsx`, `web/src/components/feed/FeedFilters.tsx`, `web/src/api/feeds.ts:getRanked` | `test_api_public.py::test_ranked_diversity_cap`, `::test_ranked_pins_come_first`, `::test_latest_filters`, `feed.test.tsx` (section + form + source + topic filters; `/top` states the basis and shows each row's selection reason; `?topic=` round-trip), `home.test.tsx` (section order) |
| UX-03 | P0 MUST | Group near-duplicates; keep distinct viewpoints | renegotiated (D-017) | `pipeline/extract.py:_link_near_duplicate` (`articles.duplicate_of`), `pipeline/screen.py` (skip), `api/feeds.py:ranked` per-source cap | `test_ingest.py::test_near_duplicate_copy_is_linked_to_the_earlier_one`, `test_enrich_summary.py::test_screen_duplicate_copy_skipped_without_model_call`, `test_trends.py::test_ac11_syndicated_release_does_not_dominate` |
| UX-04 | P0 MUST | Original-source link from every article; archival labelled | implemented | `publish/projection.py` (`original_url`, `is_archival`), `web/src/components/article/ArticleHeader.tsx` | `article.test.tsx` (modes + link), `feed.test.tsx` ("archive" chip), `test_publish.py::test_a_link_only_source_publishes_nothing_at_all` |
| UX-05 | P0 SHOULD | Shareable URLs, cursor paging, filters persist in URL | implemented | `api/feeds.py:encode_keyset_cursor/decode_keyset_cursor` (latest/voices), `encode_offset_cursor/decode_offset_cursor` (ranked/search), `web/src/api/feeds.ts:feedParams`, `web/src/components/feed/LoadMore.tsx` | `feed.test.tsx` ("writes the section filter to the URL", "appends the next cursor page"), `test_api_public.py::test_latest_cursor_pagination_stable`, `::test_latest_filters` (malformed cursor → 400) |
| UX-06 | P0 MUST | Honest loading/empty/unavailable/stale states | implemented | `web/src/pages/HomePage.tsx`, `web/src/components/feed/LoadMore.tsx:FeedState`, `web/src/pages/TrendingPage.tsx` | `home.test.tsx` ("says it is quiet…", "warns… pipeline is stale", "error state with a retry"), `feed.test.tsx` (quiet-day, filtered-empty, error+retry), `glossary/glossary.test.tsx` ("honest about empty, stale and never") |

³ UX-02: the ranked view is `/top` (`pages/TopPage.tsx` → `getRanked`, linked from `/latest` with `data-testid="ranked-link"`),
the topic filter is a `FeedFilters` select written to `?topic=`, and "Why it's here: …" renders on the ranked rows only
(`StoryList showWhy` — the chronological list never claims a selection reason). The topic options are collected from the
stories currently loaded (`observeTopics`) because the API has no topic-vocabulary endpoint, so a topic with no live
story cannot be picked from the UI.
⁴ UX-03: syndicated copies are detected, linked (`article_relations`/`duplicate_of`) and excluded from enrichment,
ranking and clustering, but the reader-facing feed shows no story grouping — a duplicate is simply absent, not
folded into its story.

## §3.2 Source registry

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| SRC-01 | P0 MUST | Full registry fields per source; no speculative labels | implemented | `server/migrations/0001_init.sql:sources`, `sources/registry.py` | `test_ingest.py::test_registry_sync_is_idempotent_and_preserves_health`, `::test_registry_sync_validates_its_input`, `::test_registry_syncs_the_shipped_production_config` |
| SRC-02 | P0 MUST | Track poll health, errors, counts, validators, backoff | implemented | `sources/registry.py`, `pipeline/poll_source.py`, `pipeline/reconcile.py` (`source_health`), `admin/service.py:list_sources` | `test_ingest.py::test_ac02_rate_limit_backs_off_denial_is_dead_others_continue`, `::test_ac02_repeated_transient_errors_widen_the_backoff`, `test_admin.py::test_overview_shape`, `test_trends.py::test_reconcile_handler_sweeps_health_leases_and_rights` |
| SRC-03 | P0 MUST | Add/edit/disable/refresh sources without deploying | implemented | `admin/service.py:create_source,update_source,enable_source,disable_source,poll_source_now`, `api/admin.py` | `test_admin.py::test_create_source_valid`, `::test_enable_disable_source`, `::test_poll_now_enqueues`, `test_ingest.py::test_poll_skips_disabled_source` |
| SRC-04 | P0 MUST | Preference order RSS → API → adapter → HTML; never bypass | implemented⁵ | `sources/adapters/{base,rss,html_list}.py`, `fetch/robots.py`, `fetch/safe.py` | `test_adapters.py` (all), `test_ingest.py::test_extract_rights_modes` (robots-blocked page), `acceptance/test_ac_rights_security.py::test_ac22_untrusted_page` |
| SRC-05 | P0 SHOULD | Manual URL submission path through the same pipeline | implemented (untested) | `admin/service.py:submit_url`, `api/admin.py:POST /submit-url` | — |
| SRC-06 | P1 SHOULD | Discover candidate blogs with bounded review | P1 – not in scope | — | — |

⁵ SRC-04: the ordering and the access rules hold, but today only two adapters exist (`rss`, `html_list`); there is no
vendor-API adapter and no RSSHub adapter, so tiers 2 and 3 are unimplemented rather than bypassed.

## §3.3 Polling and extraction

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| ING-01 | P0 MUST | Cadence per source: hourly news, slower blogs | implemented | `sources/adapters/base.py` (`poll_interval_s`), `pipeline/poll_source.py`, `jobs/scheduler.py`, `server/config/sources.yaml` (3600/14400/21600 s) | `test_ingest.py::test_scheduler_tick_enqueues_due_sources_once_per_slot`, `::test_poll_skips_a_source_still_in_backoff`, `test_adapters.py` |
| ING-02 | P0 MUST | Incremental, conditional GET, rate limits, empty = success | implemented | `fetch/safe.py` (ETag/If-Modified-Since, Retry-After), `pipeline/poll_source.py`, `jobs/queue.py` (`host:`/`fetch` buckets) | `test_ingest.py::test_ac01_empty_feed_is_recorded_as_success`, `::test_ac02_rate_limit_backs_off_denial_is_dead_others_continue`, `test_fetch_safe.py::test_conditional_get_returns_not_modified`, `test_jobs_queue.py::test_resource_limit_never_exceeded_under_contention` |
| ING-03 | P0 MUST | Extract title, byline, dates, language, text, headings | renegotiated (D-026) | `extract/extract.py:extract_article` (title/byline/date/`_promote_headings`/code segments), `pipeline/extract.py` | `test_ingest.py::test_extract_article_keeps_code_and_punctuation`, `::test_extract_article_fenced_code_and_traditional_script`, `::test_language_detection_boundaries`, `::test_extract_article_empty_and_thin_pages` |
| ING-04 | P0 MUST | Canonical URLs, fingerprints, immutable revisions, near-dups | implemented | `extract/urls.py`, `extract/fingerprint.py`, `pipeline/extract.py`, `pipeline/poll_source.py` | `test_urls_fingerprint.py` (all), `test_ingest.py::test_ac01_repeated_polls_one_identity_and_idempotent_extract`, `::test_near_duplicate_copy_is_linked_to_the_earlier_one` |
| ING-05 | P0 MUST | Discovery time separate from publication time; unknown stays | implemented | `pipeline/poll_source.py`, `pipeline/extract.py`, `pipeline/ranking.py:freshness_dimension`, `web/src/components/feed/StoryList.tsx` | `test_ingest.py::test_ac03_unknown_date_stays_unknown`, `test_enrich_summary.py::test_screen_archival_essay_scores_without_freshness_signal`, `home.test.tsx` ("shows a found-time when there is no publish date") |
| ING-06 | P0 MUST | Explicit failure/truncation statuses; never invent text | implemented | `extract/extract.py` (`extraction_scope`/`extraction_status`), `pipeline/extract.py`, `pipeline/state.py`, `jobs/runner.py` error classes | `test_ingest.py::test_extract_transient_fetch_error_retries_without_changing_state`, `::test_extract_permanent_fetch_error_fails_the_article`, `::test_extract_retries_an_empty_body`, `::test_extract_rights_modes`, `::test_re_extract_of_a_screened_article_makes_a_revision_without_crashing`, `test_jobs_runner.py::test_resolver_outage_requeues_without_using_attempts`, `::test_unknown_domain_is_not_an_outage` |
| ING-07 | P0 MUST | Fetched content/links/metadata are untrusted data | implemented | `prompts/__init__.py:wrap_untrusted`, `pipeline/article_text.py`, `pipeline/schemas.py`, `fetch/safe.py`, `fetch/robots.py` | `test_runs.py::test_wrap_untrusted_strips_injected_delimiters`, `test_providers.py::test_wrap_untrusted_strips_injected_delimiters`, `acceptance/test_ac_security_gaps.py::test_private_article_url_is_rejected`, `::test_redirect_to_private_address_is_rejected` |
| ING-08 | P1 SHOULD | Detect meaningful edits, reprocess; mark removed originals | P1 – not in scope⁷ | `pipeline/extract.py` (content-hash change ⇒ new revision + superseded artifacts) | `test_ingest.py::test_ac03_content_change_supersedes_derived_artifacts`, `acceptance/test_ac_ingest_summary.py::test_ac03_corrected_page_supersedes_the_old_summary_and_reaches_the_public_doc` |

⁶ ING-03: text, headings, code, quotes, punctuation, byline, dates and language are captured and boilerplate plus
comments are stripped, but links are flattened to plain text and no license metadata is read from the page.
⁷ ING-08 is P1: the edit-detection half is in fact implemented and tested (footnote above); availability marking for
removed originals and sensitive-removal escalation are not.

## §4.1 Content taxonomy / §4.2 Opinions / §4.3 Ranked feed

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| CLS-01 | P0 MUST | Multi-attribute classification, versioned, overridable | implemented⁸ | `pipeline/screen.py` (classification + `prompt_id` + evidence), `pipeline/schemas.py:ScreenOutput`, `admin/service.py:reclassify_article` | `test_enrich_summary.py::test_screen_stores_classification_and_score_with_policy_version`, `::test_screen_title_only_uses_the_source_hint_without_a_model_call`, `::test_screen_low_score_skips_and_offers_nothing_to_publish` |
| OPN-01 | P0 MUST | Dedicated Opinions/Voices destination | implemented | `api/feeds.py:voices`, `web/src/pages/VoicesPage.tsx`, `web/src/routes.tsx` | `acceptance/test_ac_ingest_summary.py::test_ac04_interview_keeps_arguments_attributed_and_shows_in_voices`, `pages/voices.test.tsx` |
| OPN-02 | P0 MUST | Label who argues, in what piece, when | implemented | `pipeline/schemas.py:TldrClaim.speaker`, `web/src/components/article/Tldr.tsx`, `ArticleHeader.tsx` | `test_enrich_summary.py::test_summarize_stores_pending_review_with_full_segment_ids`, AC-04 acceptance test, `feed.test.tsx` |
| OPN-03 | P0 MUST | Opinion TL;DR uses attribution, keeps caveats | implemented | `prompts/summarize.v2.md` r2/r6, `publish/projection.py:_tldr` (caveats) | `test_enrich_summary.py::test_summarize_stores_pending_review_with_full_segment_ids` (attributed_opinion speakers), AC-04 acceptance test |
| OPN-04 | P0 MUST | Annotations may explain contested concepts, never invent AI opinion | implemented | `prompts/annotate.v1.md`, `pipeline/annotate.py` (note sanitising, contested kind) | `test_annotate.py::test_notes_that_look_like_citations_are_not_stored`, `::test_model_inventions_are_dropped_not_repaired`, `acceptance/test_ac_annotations.py::test_ac16_the_sense_that_fits_the_article_is_the_one_shipped` |
| OPN-05 | P1 SHOULD | Link substantive responses and disagreements | P1 – not in scope | — | — |
| OPN-06 | P1 SHOULD | Curated foundational essays; author follow/archive | P1 – not in scope | — | — |
| RNK-01 | P0 MUST | Store dimensions, rationale, revision, policy version | implemented | `pipeline/ranking.py:compute_score`, `pipeline/screen.py` (`article_scores` + `policy_version` + `config_hash`) | `test_enrich_summary.py::test_compute_score_renormalizes_known_dimensions`, `::test_freshness_dimension_shape`, `::test_screen_stores_classification_and_score_with_policy_version`, `::test_screen_is_idempotent_per_revision_and_config` |
| RNK-02 | P0 MUST | Exclude spam/irrelevant/duplicate/blocked items; diversity | implemented | `pipeline/screen.py` (spam, duplicate, cap), `api/feeds.py:ranked` (`per_source_cap`), `publish/gate.py` | `test_enrich_summary.py::test_screen_spam_skipped_without_enrichment_or_publish`, `test_api_public.py` (suppressed absent from feeds), `test_publish.py::test_suppressed_story_still_publishes_but_leaves_the_feed`, AC-05 |
| RNK-03 | P0 SHOULD | Editorial pin/suppress/category correction with reasons | implemented (untested)⁹ | `admin/service.py:pin_article,unpin_article,suppress_article,reclassify_article`, `web/src/admin/ArticleDetail.tsx` | — (feed effects only: `test_api_public.py`, `test_publish.py::test_suppressed_story_still_publishes_but_leaves_the_feed`) |
| RNK-04 | P1 SHOULD | Review ranking quality against curated samples | P1 – not in scope | — | — |

⁸ CLS-01: classification runs on the source-language text and preserves `prompt_id`, dimensions and evidence. The
editor override (`reclassify_article`) exists and is wired into the admin UI but has **no automated test**.
⁹ RNK-03: the three actions, their reason gate and `pinned_until` expiry are implemented; no test drives these
admin endpoints (`server/tests/test_admin.py` never posts to `/pin`, `/suppress` or `/reclassify`).

## §5.1 Reading page / §5.2 Translation / §5.3 Verification / §5.4 Provenance

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| READ-01 | P0 MUST | Reading page exposes full reading-order contract | implemented (renegotiated D-023) | `web/src/pages/ArticlePage.tsx`, `components/article/{ArticleHeader,Tldr,ReadingView,HowThisWasMade,RelatedList}.tsx` (contract items 1, 4 and 8 are narrowed by the owner: no original-Chinese subtitle under the headline, no reading-mode/completeness badge with the reason, no report mechanism — the data is still in `title_zh` / `reading.{mode,reason}` / `corrections[]`) | `web/src/components/article/article.test.tsx` (26 cases: 'never repeats the Chinese headline under the title', 'shows no reading-mode badge and no right rail', 'has no report-a-problem control on the page'), `e2e/tests/article.spec.ts` |
| READ-02 | P0 MUST | English default; bilingual where authorized; link otherwise | implemented | `ReadingView.tsx` (language tabs; no simulated reading view when no text is permitted), `publish/projection.py:_reading_segments` | `article.test.tsx::'defaults to English and lists both other tabs'`, `::'keeps both language tabs after switching…'`, `::'renders no reading view for a summary-only article (READ-02, VER-05)'` (and asserts no mode badge — the reason text stays in `reading.reason`, not on the page, per D-023) |
| READ-03 | P0 SHOULD | Segment anchors in URLs; keep place when toggling | implemented | `ReadingView.tsx` (`#seg-` scroll + paragraph anchor link), `annotations/AnnotatedText.tsx` | `article.test.tsx` (anchor scroll), `annotations.test.tsx::'restores the reading position when a toggle changes the layout'` |
| TRN-01 | P0 MUST | Translate the original Chinese revision, not third-party text | implemented | `pipeline/translate.py` (loads `source_segments` of the revision; `RightsDenied` otherwise; scope `full` only since D-038) | `test_translate.py::test_full_rights_translation_covers_every_segment_exactly_once`, `::test_full_rights_translates_every_stored_segment` |
| TRN-02 | P0 MUST | Preserve meaning, modality, negation, quantities, speakers | implemented | `prompts/translate.v1.md`, `translate.py` warnings, `review_translation.py` | `test_translate.py::test_a_lost_number_is_a_warning_and_not_a_failure`, `::test_dropped_negation_is_caught_by_the_reviewer` |
| TRN-03 | P0 MUST | Keep paragraph IDs/order; store segment mapping; code verbatim | implemented | `pipeline/translate.py` (chunk plan, `source_segment_ids`), `providers/fake_generators.py` | `test_translate.py::test_merged_segments_keep_every_source_id_and_are_emitted_once`, `::test_code_segments_are_copied_verbatim_and_never_sent_to_model`, `::test_plan_chunks_keeps_order_and_never_drops`, `acceptance/test_ac_reading_trends.py::test_ac07_translation_provenance_and_alignment` |
| TRN-04 | P0 SHOULD | Versioned terminology guide plus per-article glossary hints | implemented | `translate.py` (approved-entry hints into system prompt), `prompts/translate.v1.md` `{glossary_hints}` | `test_translate.py::test_glossary_hints_from_approved_entries_reach_the_system_prompt` |
| TRN-05 | P0 MUST | Translation is a versioned artifact with input, model, timestamps | implemented | `translate.py` (version increment, `processing_runs` link), `migrations/0001_init.sql:translation_versions` | `test_translate.py::test_translation_versions_increment_and_never_overwrite`, `::test_chunk_runs_link_to_the_first_run` |
| TRN-06 | P0 MUST | Translation models configurable via provider abstraction | implemented | `providers/{base,router,collective,fake}.py`, `server/config/pipeline.toml [roles]/[models]` | `test_providers.py::test_router_uses_fake_singleton_and_pipeline_models`, `::test_router_rejects_unknown_role`, `test_smoke.py::test_pipeline_config_loads` |
| TRN-07 | P0 MUST | Only authorized content, delimited, validated output | implemented | `translate.py` (`allow_model_processing`, full scope only, chunk char budget), `pipeline/article_text.py` | `test_translate.py::test_translate_refuses_when_the_source_forbids_model_processing`, `::test_duplicated_or_invented_source_ids_are_transient_and_store_nothing`, `::test_long_article_is_translated_in_bounded_chunks_with_shared_context`, `::test_an_article_of_only_code_calls_no_model_and_moves_on` |
| VER-01 | P0 MUST | Verifier sees exact revision/version/mapping; coverage checked | implemented | `pipeline/review_translation.py` (coverage accounting per chunk) | `test_translate.py::test_partial_coverage_is_never_a_full_pass`, `::test_coverage_is_only_credited_for_segments_the_chunk_was_shown`, `::test_a_missing_segment_is_recorded_incomplete_with_a_warning` |
| VER-02 | P0 MUST | Structured findings with severity and segment IDs | implemented | `pipeline/schemas.py:Finding/ReviewOutput`, `review_translation.py` | `test_translate.py::test_scripted_major_finding_gates_the_translation_and_retries_until_the_cap`, `::test_long_translation_is_reviewed_in_chunks_and_aggregates_the_weakest`, `::test_minor_and_note_findings_follow_the_allow_minor_policy` |
| VER-03 | P0 MUST | Independent reviewer preferred; same-model disclosed | implemented | `review_translation.py`, `providers/router.py` (role→model), `publish/projection.py:_review_info` | `test_translate.py::test_same_model_for_both_roles_is_recorded_as_not_independent`, `test_publish.py::test_same_model_review_is_not_reported_as_independent`, `article.test.tsx::'labels a same-model check honestly (VER-03)'`, `acceptance/test_ac_translation_trends.py::test_ac07_same_model_disclosed` |
| VER-04 | P0 MUST | Critical/major blocks; minor configurable; bounded revision loop | implemented | `review_translation.py:_gate` + `max_revision_attempts`, escalation to `review_required` | `test_translate.py::test_scripted_major_finding_gates_the_translation_and_retries_until_the_cap`, `::test_escalates_to_the_editorial_queue_only_when_the_summary_also_failed`, `::test_invalid_review_is_transient_and_stores_no_review`, `test_enrich_summary.py::test_review_invalid_output_raises_transient_and_stores_no_pass` |
| VER-05 | P0 MUST | Rights ceiling independent of quality; a passing translation never grants rights | implemented (D-038: `full` is the only publishable mode) | `publish/gate.py:evaluate` (the ceiling is unchanged; the full-translation rule sits on top of it — see ARCHITECTURE §7) | `test_publish.py::test_rights_are_a_ceiling_not_a_floor`, `::test_a_link_only_source_publishes_nothing_at_all`, `test_translate.py::test_translate_refuses_a_link_only_revision`, `test_full_publish.py::test_link_only_source_can_never_publish_under_the_policy`, `test_full_publish.py::test_no_flag_brings_the_summary_card_back` |
| VER-06 | P0 MUST | Approval binds to the exact artifact version; human review distinct | implemented | `publish/gate.py` (target-id match), `admin/service.py:correct_translation`, `projection.py` `reviewer_kind` | `test_translate.py::test_review_targets_the_exact_version_and_a_new_version_starts_pending`, `::test_a_superseded_translation_is_not_reviewed`, `test_publish.py::test_ac07_newer_unreviewed_translation_does_not_steal_the_old_approval`, `::test_a_later_issues_review_revokes_the_displayed_approval`, `article.test.tsx::'shows an editor review as a human review'` |
| VER-07 | P1 SHOULD | Bilingual quality evaluation corpus plus recurring runs | P1 – not in scope¹⁰ | `fixtures/articles/translation_eval.yaml` (seed corpus only) | `test_translate.py` uses the fixture but there is no scoring/regression corpus run |
| PROV-01 | P0 MUST | Every AI artifact records model, prompt, hashes, tokens, times | implemented | `pipeline/runs.py:run_model`, `migrations/0001_init.sql:processing_runs`, `providers/base.py:ModelResult` | `test_runs.py::test_run_model_writes_full_provenance_and_settles_ledger`, `::test_invalid_output_is_transient_and_keeps_raw_diagnostics`, `::test_timeout_outcome_and_permanent_provider_error`, `test_publish.py::test_provenance_keeps_unknown_models_null_and_events_distinct` |
| PROV-02 | P0 MUST | Article-level compact provenance with expandable details | implemented (renegotiated D-023) | `publish/projection.py:_provenance`, `api/schemas.py:Provenance`, `web/src/components/article/HowThisWasMade.tsx`, `web/src/lib/models.ts` | `article.test.tsx` ('names the models in friendly words, with the date and the no-fact-check caveat', 'keeps the exact stamps in a collapsed Details list'), `web/src/lib/models.test.ts`, `test_publish.py::test_projected_document_is_a_valid_articleview_and_serves_the_api`, `e2e/tests/article.spec.ts` |
| PROV-03 | P0 MUST | Five distinct times shown: source, discovery, translation, review, update | implemented (all five events in "How this was made" → Details) | `projection.py:_provenance` (`source_published_at/discovered_at/last_updated_at` + run/review stamps — all five stay in the payload), `web/src/components/article/HowThisWasMade.tsx` (the collapsed Details list shows four: source published / found by us / translated / reviewed) | `test_publish.py::test_provenance_keeps_unknown_models_null_and_events_distinct` (the five events in the data). No test asserts the reader list any more — the pre-ADR-0005 `article.test.tsx` case went out with the panel, and `last_updated_at` is in the payload only (D-023 simplified the copy) |
| PROV-04 | P0 MUST | Append-only outputs, explicit current pointer, invalidation on update | implemented¹¹ | `pipeline/extract.py` (supersede), `publish/snapshot.py` (`current_snapshot_id`, previous marked superseded), `publish/withdraw.py`, `admin/rollback.py` (pointer back to a still-eligible snapshot) | `test_ingest.py::test_ac03_content_change_supersedes_derived_artifacts`, `test_publish.py::test_publish_twice_makes_one_snapshot_and_a_new_summary_supersedes_it`, `::test_no_new_snapshot_when_only_provenance_timestamp_would_move`, `test_gaps_backend.py::test_rollback_points_back_and_records_why`, `::test_rollback_refuses_versions_it_must_not_publish`, `::test_rollback_refuses_a_version_whose_rights_were_reduced`, `::test_rollback_never_resurrects_a_withdrawn_article`, `::test_rollback_respects_a_revoked_source`, `::test_rollback_route`, `::test_rollback_cli`, `web/src/admin/admin.test.tsx` (rollback cases) |
| PROV-05 | P0 SHOULD | Summary/context provenance; generated context disclosed | implemented¹² | `projection.py` (`RunInfo`/`ReviewInfo` per artifact), `entities/resolve.py` (status), `web/src/components/annotations/ContextCard.tsx`, `web/src/pages/PeoplePage.tsx` | `web/src/lib/models.test.ts::'says nothing instead of guessing when the record has no model'`, `pages/people.test.tsx`, `annotations.test.tsx::'links to the full profile and hides review warnings only when the entity is reviewed'` |

¹⁰ VER-07: one synthetic evaluation fixture exists and is reused by unit tests, but there is no maintained
bilingual corpus with expected outputs, no controversy/sarcasm/interview coverage matrix, and no recurring score.
¹¹ PROV-04: appending, the pointer, invalidation, stage-failure inspection and **rollback to a previously eligible
published version** are implemented and tested. `admin/rollback.py` re-runs the gate's own rules against the *current*
rights ceiling before it moves the pointer (a version that was lawful to publish then may be unlawful now), refuses to
resurrect a withdrawn article, and writes an `editorial_actions` row with the reason. Reachable as
`POST /api/admin/articles/{id}/rollback`, `cain article rollback <id> <snapshot> --reason "…"` and the admin article
page's snapshot table. What is still missing is an operator-visible "mark this old revision stale" affordance separate
from withdrawal.
¹² PROV-05: provider keys, raw logs and prompts are never projected (asserted by `acceptance/test_ac_rights_security.py::test_ac22_untrusted_page`); entity/glossary context cards show the unreviewed marker, and summary vs
translation provenance are separate objects. The reader-facing box names models in friendly words
(`web/src/lib/models.ts`); an unrecorded model stays unnamed rather than guessed, and the exact ids remain in the
payload and in admin.

## §6.1 TL;DR and structured understanding / §6.3–6.4 Trending

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| SUM-01 | P0 MUST | 2–5 point English TL;DR; opinion thesis; attribution | implemented | `pipeline/summarize.py`, `prompts/summarize.v2.md`, `pipeline/schemas.py:StructuredSummary` | `test_enrich_summary.py::test_summarize_stores_pending_review_with_full_segment_ids`, `::test_end_to_end_fixture_sweep_keeps_state_consistent`, AC-04 |
| SUM-02 | P0 MUST | Every claim cites segment evidence; input scope recorded | implemented | `summarize.py:_validate_evidence` (drop unknown ids, flag unsupported), `schemas.py:input_scope` | `test_enrich_summary.py::test_summarize_drops_unknown_evidence_and_flags_unsupported_bullets`, `::test_summarize_title_only_never_calls_the_model_and_publishes`, `test_publish.py::test_a_link_only_source_publishes_nothing_at_all` |
| SUM-03 | P0 MUST | Summaries verified separately; review provenance gates publication | implemented¹³ | `pipeline/review_summary.py`, `publish/gate.py`, `prompts/review_summary.v1.md` | `test_enrich_summary.py::test_review_full_pass_sets_passed_and_enqueues_translate`, `::test_review_of_unsupported_bullet_blocks_even_when_model_passes`, `::test_review_major_finding_blocks_and_retries_until_attempt_cap` |
| SUM-04 | P0 MUST | Structured understanding: events, entities, dates, topics, stance | implemented¹⁴ | `schemas.py:StructuredSummary/EventCandidate/SummaryEntity`, `summarize.py`, `trends/cluster.py` | `test_trends.py::test_hypothetical_speculation_is_not_an_event_until_it_ships`, `::test_cluster_key_helpers_ignore_hypotheticals_and_people`, `test_annotate.py::test_person_names_are_annotated_in_the_summary` |
| SUM-05 | P0 MUST | Reprocessing updates dependencies/trends; no double counting | implemented | `pipeline/extract.py`, `summarize.py` (supersede), `trends/cluster.py`, `trends/snapshot.py` | `test_trends.py::test_withdrawn_article_leaves_the_evidence_on_recompute`, `::test_unreviewed_summary_is_not_evidence`, `::test_recompute_is_idempotent_and_uses_the_configured_window`, `test_ingest.py::test_ac03_content_change_supersedes_derived_artifacts` |
| TREND-01 | P0 MUST | Trending near top of home with titles, window, links, time | implemented | `api/feeds.py:home` (`trending`), `api/public.py:trends`, `api/feeds.py:trending_block`, `trends/snapshot.py`, `web/src/components/home/TrendingRail.tsx`, `components/trends/TrendCard.tsx`, `pages/TrendingPage.tsx` | `test_trends.py::test_published_snapshot_serves_the_public_api_contract`, `test_api_public.py` (home shape), `home.test.tsx` ('puts the trending rail beside the top pick, capped at five plain items'), `glossary.test.tsx` ("names kind, label and confirmation in words") |
| TREND-02 | P0 MUST | Recompute hourly from summaries/events/dates | implemented¹⁵ | `jobs/scheduler.py` (`trend_interval_s`), `pipeline/trends_job.py`, `trends/snapshot.py` | `test_ingest.py::test_scheduler_tick_enqueues_cadence_jobs`, `test_trends.py::test_trends_job_handler_through_the_queue`, `::test_recompute_is_idempotent_and_uses_the_configured_window` |
| TREND-03 | P0 MUST | Cluster by entities/aliases/versions/time/type | implemented | `trends/cluster.py` (keys, `normalize_subject`, `assign_detailed`) | `test_trends.py::test_normalisation_keeps_model_versions_distinct`, `::test_commentary_with_shared_entities_joins_the_event_cluster`, `::test_old_event_needs_fresh_independent_discussion_to_renew`, AC-11 |
| TREND-04 | P0 MUST | Dedupe reposts/syndication; independent vs total mentions | implemented | `trends/cluster.py` (`independent_group`, affiliation), `trends/score.py` | `test_trends.py::test_same_affiliation_sources_count_once`, `::test_ac11_syndicated_release_does_not_dominate`, `acceptance/test_ac_translation_trends.py::test_ac11_affiliation_and_rumor` |
| TREND-05 | P0 MUST | Explainable configurable score; rumoured/single-source labelled | implemented | `trends/score.py` (weighted components), `trends/cluster.py` (qualification/labels), `server/config/pipeline.toml [trends]` | `test_trends.py::test_weights_come_from_config_and_stay_normalised`, `::test_momentum_saturates_and_smoothing_is_bounded`, `::test_qualification_and_labels`, `::test_two_source_rumour_stays_marked_rumour`, `::test_items_are_ranked_and_capped_by_config` |
| TREND-06 | P0 MUST | Synthesis grounded in eligible summaries with attribution | implemented | `pipeline/trends_job.py`, `prompts/trend_synthesis.v1.md`, `trends/snapshot.py:_synthesize/_heading` | `test_trends.py::test_failed_synthesis_falls_back_to_the_deterministic_heading`, `::test_invalid_model_output_is_also_a_contained_failure`, `glossary.test.tsx::'says a summary is unavailable instead of inventing one'`, AC-12 |
| TREND-07 | P0 MUST | Explain coverage limits; show few/none when thin; stale states | implemented | `trends/snapshot.py` (empty/failed snapshots), `api/feeds.py:trending_block` (stale/status), `web/src/pages/TrendingPage.tsx` | `test_trends.py::test_ac12_no_evidence_gives_an_empty_snapshot`, `::test_job_level_failure_records_a_failed_snapshot`, `acceptance/test_ac_reading_trends.py::test_ac12_empty_trends`, `glossary.test.tsx` ("is honest about empty, stale and never") |
| TREND-08 | P1 SHOULD | Momentum history, timeline, category filters, editorial pin | P1 – not in scope¹⁶ | `trends/score.py` (momentum), `api/public.py:trends?window=`, `admin/service.py:pin_cluster` | `test_trends.py::test_momentum_saturates_and_smoothing_is_bounded`, `::test_editor_overrides_are_respected` |

¹³ SUM-03: reviews are separate artifacts with their own provenance and the gate will not show an unreviewed
summary; "misleading emphasis" is checked only through the reviewer's `Finding.category` free text, not a dedicated
emphasis rule.
¹⁴ SUM-04: event candidates, entities with roles, stated dates, topics and explicit thesis/stance are stored; "relation
to existing developments" has no field, so cross-article relations come only from trend clustering.
¹⁵ TREND-02: hourly cadence plus manual recompute; the "debounced refresh after meaningful new coverage" trigger is
not implemented.
¹⁶ TREND-08: window filtering and pinning exist; rising/falling history, per-category filters and a timeline do not.

## §7 Contextual annotations

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| ANN-01 | P0 MUST | Selective annotation of high-value terms/names; skip acronyms | implemented | `glossary/lookup.py:find_in_text`, `glossary/annotator.py:candidates/density_cap`, `prompts/annotate.v1.md`, `pipeline/annotate.py` | `test_annotate.py::test_normal_terms_are_anchored_and_acronyms_are_not`, `::test_code_segments_are_never_annotated`, `acceptance/test_ac_annotations.py::test_ac13_normal_mode_highlights_useful_terms_and_never_acronyms` |
| ANN-02 | P0 MUST | Occurrence-level anchors on the exact artifact version | implemented | `pipeline/annotate.py` (builder validation), `glossary/annotator.py:occurrence`, `publish/projection.py` (re-validation) | `test_annotate.py::test_occurrence_guard_rejects_any_imperfect_span`, `::test_surrogate_pair_text_keeps_code_point_offsets`, `test_publish.py::test_summary_annotation_offsets_are_revalidated`, `::test_segment_annotations_only_ship_with_their_segment`, `annotations.test.tsx` ("code point spans") |
| ANN-03 | P0 MUST | Dotted-underline trigger; click, tap and keyboard activation | implemented | `web/src/components/annotations/AnnotatedText.tsx` (`role=button`, tokens), `annotations.module.css` | `annotations.test.tsx::'renders annotation surfaces as buttons with an accessible name, never nested links'`, `::'opens with the keyboard and closes on outside click or the close button'` |
| ANN-04 | P0 MUST | Card shows word, pinyin, sense, note, save action, fuller link | implemented | `web/src/components/annotations/ContextCard.tsx`, `SaveWordButton.tsx`, `publish/projection.py` annotations | `annotations.test.tsx::'opens on click, closes on Escape, and returns focus to the trigger'`, `::'renders a person card with profile info, no save control…'`, `test_annotate.py::test_translation_layer_anchors_only_on_a_real_gloss_match` |
| ANN-05 | P0 MUST | Only sourced background; contested terms separated and labelled | implemented | `pipeline/annotate.py` (contextual vs alternative sense, uncertain flag), `entities/resolve.py` | `test_annotate.py::test_contextual_sense_survives_when_valid_for_the_entry`, `acceptance/test_ac_annotations.py::test_ac16_the_sense_that_fits_the_article_is_the_one_shipped`, `annotations.test.tsx::'marks uncertainty and separates contextual use from the alternate sense'` |
| ANN-06 | P0 MUST | Escape/close/outside dismiss, focus return, screen reader, phone fit | implemented | `ContextCard.tsx` (dialog semantics, focus restore, backdrop) | `annotations.test.tsx::'opens on click, closes on Escape, and returns focus to the trigger'`, `::'becomes a bottom sheet with a backdrop on phone widths (NFR-02)'`, `::'keeps only one card open across segments'` |
| ANN-07 | P0 MUST | Skip / uncertain / send-to-review; no confident invented biography | implemented¹⁷ | `pipeline/annotate.py` (uncertain, dictionary fallback), `glossary/annotator.py`, `entities/resolve.py` | `test_annotate.py::test_notes_that_look_like_citations_are_not_stored`, `::test_unresolved_mention_keeps_article_only_context`, `::test_model_inventions_are_dropped_not_repaired`, `acceptance/test_ac_annotations.py::test_ac15_two_approved_people_sharing_one_chinese_name_stay_unresolved` |
| ANN-08 | P0 SHOULD | Controlled density with configurable cap, scaling for length | implemented¹⁸ | `glossary/annotator.py:density_cap`, `pipeline/annotate.py` (`annotate_max` override), `config/pipeline.toml [stages]` | `test_annotate.py::test_density_cap_scales_with_length`, `::test_first_occurrence_is_normal_repeats_are_learning_only` |

¹⁷ ANN-07: "skipped" and "uncertain" are first-class; there is **no annotation review queue** — a questionable note
can only be handled by withdrawing/republishing the article, so "sent to review" is not implemented as a state.
¹⁸ ANN-08: server-side density is configured per stage; readers cannot change density or difficulty (see VOC-07).

## §8 People, organisations, author discovery

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| ENT-01 | P0 MUST | Canonical entity registry with names, aliases, type, status | implemented¹⁹ | `migrations/0001_init.sql:entities`, `entities/resolve.py` (exact-match, ambiguity ⇒ unresolved), `admin/entities.py` (create/update/approve/retire/list + `sync_from_file`), `api/admin.py:/entities*`, `cli_ext/ops.py` (`cain entities …`), `web/src/admin/Entities.tsx` | `test_annotate.py::test_resolve_never_merges_shared_names`, `test_publish.py::test_entities_are_cards_never_merged_profiles`, AC-15, `test_gaps_backend.py::test_entity_create_is_unreviewed_until_approved`, `::test_entity_validation_refuses_malformed_and_evidence_free_profiles`, `::test_entities_are_never_merged_by_name`, `::test_entity_update_and_retire`, `::test_entity_routes`, `::test_entities_cli_add_from_yaml`, `web/src/admin/admin.test.tsx` (registry cases) |
| ENT-02 | P0 MUST | Short source-backed background: role, affiliation, as-of | implemented²⁰ | `entities/resolve.py` (profile read), `api/public.py:person`, `web/src/pages/PeoplePage.tsx` | `test_annotate.py::test_unresolved_mention_keeps_article_only_context`, `pages/people.test.tsx` |
| ENT-03 | P0 MUST | Separate byline/quoted/subject/interviewer/translator roles | implemented²¹ | `pipeline/schemas.py:SummaryEntity.role/name_en`, `entities/resolve.py:_upsert`, `pipeline/annotate.py:_reading_names` | `test_entity_wiki.py` (reading name anchors and English names), `test_annotate.py::test_person_names_are_annotated_in_the_summary`, `acceptance/test_ac_annotations.py::test_ac15_two_approved_people_sharing_one_chinese_name_stay_unresolved` |
| ENT-04 | P0 MUST | Name links to minimal profile; unresolved shows article context only | implemented | `entities/resolve.py`, `publish/projection.py:_entity_card`, `web/src/components/annotations/ContextCard.tsx`, `pages/PeoplePage.tsx` | `test_annotate.py::test_unresolved_mention_keeps_article_only_context`, `annotations.test.tsx::'renders a person card…'`, `pages/people.test.tsx` |
| ENT-05 | P1 SHOULD | Browsable author archives, topics, citations | P1 – not in scope | `api/feeds.py:articles_for_entity` (related list only) | `test_api_public.py` (person endpoint) |
| ENT-06 | P1 SHOULD | Discover authors from links/citations with review queue | P1 – not in scope | — | — |

¹⁹ ENT-01: the registry, resolver, ambiguity guard and public card are in place, **and the editorial write path now
exists** — `admin/entities.py` (searchable list with a `same_name` collision report, create, update, evidence-checked
approve, retire, YAML `sync_from_file`), exposed as `/api/admin/entities*`, as `cain entities list|add|approve|retire`
and as the `/admin/entities` screen. `status='approved'` is reachable only through `approve`, which requires every
profile role to carry an ISO `as_of` date and an https `source_url`; nothing merges or dedupes by name (AC-15).
²⁰ ENT-02: `entities.profile` carries `{roles:[{role,org,as_of,source_url}], why_relevant, last_checked}` and the UI
renders it with as-of dates and the unreviewed marker; historical-vs-present role distinction is a data convention
(`as_of`), not a validated rule.
²¹ ENT-03: `author|subject|quoted|mentioned|interviewer` are stored distinctly and pseudonyms stay unresolved;
`translator`/`editor` roles are not modelled (translation provenance is per-artifact, not per-person).

## §9 Glossary, learning mode, saved vocabulary

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| VOC-01 | P0 MUST | Versioned glossary with id, forms, pinyin, senses, status | implemented²² | `migrations/0001_init.sql:glossary_entries/glossary_senses`, `glossary/seed.py:load_seed`, `glossary/lookup.py` | `test_glossary.py::test_seed_idempotent_and_update`, `::test_get_entry_redirect_and_retired`, `::test_find_in_text_offsets_and_longest_match`, `glossary.test.tsx::'renders every sense, its note and the example origin label'` |
| VOC-02 | P0 MUST | Separate definition, contextual meaning, example, quotation | implemented²³ | `schemas:example_kind`, `pipeline/annotate.py` (contextual note), `api/schemas.py:Annotation.note` | `test_glossary.py::test_seed_idempotent_and_update`, `annotations.test.tsx` (context vs alternate sense), `test_annotate.py::test_contextual_sense_survives_when_valid_for_the_entry` |
| VOC-03 | P0 MUST | Standalone glossary with zh/pinyin/en search, pinyin toggle | implemented | `glossary/lookup.py:search/find_in_text`, `api/public.py:glossary`, `web/src/pages/GlossaryPage.tsx`, `lib/prefs.ts` | `test_glossary.py::test_search_and_pagination`, `test_api_public.py` (glossary search), `glossary.test.tsx` ("search term in the URL", "category chip", "hides pinyin until…") |
| VOC-04 | P0 MUST | Featured word near the top, non-repetitive, with article/fallback | implemented | `glossary/featured.py:pick_for_day`, `pipeline/featured_job.py`, `web/src/components/home/WordOfDay.tsx` | `test_glossary.py::test_featured_word_fallback_determinism_and_no_repeat`, `::test_featured_word_recent_article_and_override`, `test_trends.py::test_featured_word_handler_picks_a_day`, `glossary.test.tsx` ("featured word… related article", "labels a reused featured word") |
| VOC-05 | P0 MUST | Optional "Mandarin highlights"; normal mode stays uncluttered | implemented | `pipeline/annotate.py` (`learning_only`), `annotations/ReadingToggles.tsx`, `lib/prefs.ts` | `test_annotate.py::test_first_occurrence_is_normal_repeats_are_learning_only`, `acceptance/test_ac_annotations.py::test_ac17_repeated_term_first_card_plus_learning_only_occurrences`, `annotations.test.tsx::'keeps learning_only vocabulary hidden until Mandarin highlights is on'` |
| VOC-06 | P0 MUST | Toggle without losing place; only authorized vocabulary | implemented | `annotations/AnnotatedText.tsx`, `ReadingView.tsx`, `publish/gate.py` (mode ceiling) | `annotations.test.tsx::'restores the reading position when a toggle changes the layout'`, `::'scrolls back through the anchor after a toggle click'`, `::'does not leak annotations from another layer or segment'` |
| VOC-07 | P0 SHOULD | Pinyin, density/difficulty controls, browse-without-article | partial²⁴ | `ReadingToggles.tsx` (pinyin), `GlossaryPage.tsx` (browse), `glossary/annotator.py:density_cap` (server config) | `annotations.test.tsx::'shows ruby pinyin on the zh layer only when the pinyin pref is on'`, `glossary.test.tsx` (pinyin pref, browse, category) |
| SAVE-01 | P0 MUST | Save/unsave from card, featured word, glossary; consistent | implemented | `web/src/lib/vocab.ts`, `annotations/SaveWordButton.tsx`, `glossary/TermRow.tsx` | `vocab.test.ts::'repeated saves are idempotent…'`, `annotations.test.tsx::'saves once, keeps every control in sync via the vocab event…'`, `glossary.test.tsx::'saving twice leaves one row'` |
| SAVE-02 | P0 MUST | Saved/review view with pinyin, meaning hidden until revealed | implemented | `web/src/pages/SavedPage.tsx`, `components/glossary/ReviewDeck.tsx` | `glossary.test.tsx::'shows a saved word, refreshes the gloss… removes it'`, `::'review mode reveals one meaning at a time, moves with the keyboard and exits on Escape'` |
| SAVE-03 | P0 MUST | Versioned browser-local storage, graceful when unavailable, disclosed | implemented | `lib/vocab.ts` (`cain.vocab.v1`, availability probe, events), `SavedPage.tsx` disclosure | `vocab.test.ts::'reports unavailable storage instead of pretending the save worked'`, `::'reads never throw on corrupt or foreign-version documents'`, `glossary.test.tsx::'says when browser storage is blocked…'` |
| SAVE-04 | P1 SHOULD | Account sync, export/import, learning states, SRS | P1 – not in scope (renegotiated D-007) | — | — |
| SAVE-05 | P0 MUST | Saved ids keep resolving after merge/retire, or show removed | implemented | `glossary/lookup.py:get_entry` (follows `redirect_to`), `publish/projection.py`, `web/src/lib/vocab.ts`, `pages/SavedPage.tsx` | `test_glossary.py::test_get_entry_redirect_and_retired`, `glossary.test.tsx::'keeps a saved id working after the entry was merged elsewhere'`, `::'says so when an entry is retired and links the redirect target'`, `::'filters locally and keeps the row removable when the entry disappeared'`, `acceptance/test_ac_reading_trends.py::test_ac19_redirect_and_featured_word` |

²² VOC-01: stable id, both scripts, tone-marked plus plain pinyin, category, senses with notes/examples, status,
`version` and `source` are all stored; there is no per-entry **aliases** column (aliases exist on `entities` only).
²³ VOC-02: `example_kind` is `generated_example | sourced_quote` with `example_source_url`, and generated examples
are labelled in the UI. The seed corpus contains only generated examples — no sourced quotation or licensed
dictionary (CC-CAS-style) source has been loaded, so "use a dictionary … where licensed" is unmet in content.
²⁴ VOC-07: pinyin visibility and a standalone glossary destination exist; there is no reader control for highlight
density or difficulty (density is a server `[stages]` setting).

## §10 Continuous curation, orchestration, publishing

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| PIPE-01 | P0 MUST | Durable jobs with restart recovery; discovery ≠ paid enrichment | implemented | `jobs/queue.py`, `jobs/runner.py`, `jobs/scheduler.py`, `migrations/0001_init.sql:jobs/job_attempts` | `test_jobs_queue.py::test_reap_expired_returns_job_and_blocks_late_complete`, `::test_claim_respects_priority_and_run_after`, `test_jobs_runner.py` (all), `acceptance/test_ac_ingest_summary.py::test_ac23_expired_lease_is_reaped_and_retried_without_duplicate_artifacts` |
| PIPE-02 | P0 MUST | Idempotency keys on stage + revision + config version | implemented | `jobs/queue.py:enqueue` (ON CONFLICT), stage `config_hash` in `screen/summarize/translate/annotate` | `test_jobs_queue.py::test_enqueue_returns_id_and_is_idempotent`, `test_enrich_summary.py::test_screen_is_idempotent_per_revision_and_config`, `test_ingest.py::test_ac01_repeated_polls_one_identity_and_idempotent_extract`, AC-01 |
| PIPE-03 | P0 MUST | No overlapping polls; global/per-host/per-provider limits; leases, backoff, dead-letter | implemented²⁵ | `jobs/scheduler.py` (due-slot key), `jobs/queue.py` (`claim` SKIP LOCKED, buckets, `reap_expired`), `pipeline/poll_source.py` | `test_jobs_queue.py::test_resource_limit_serializes_one_slot`, `::test_resource_limit_never_exceeded_under_contention`, `::test_transient_requeues_with_backoff_then_dies`, `::test_permanent_and_rights_kill_immediately`, `test_ingest.py::test_scheduler_tick_enqueues_due_sources_once_per_slot` |
| PIPE-04 | P0 MUST | Publication status separate from processing and rights | implemented | `pipeline/state.py` (transition table), `publish/gate.py`, `migrations/0001_init.sql:articles.status/publication_snapshots` | `test_ingest.py::test_state_machine_table_matches_the_contract`, `::test_state_machine_transitions_are_enforced`, `test_publish.py::test_screened_out_article_is_held_not_published`, `::test_withdraw_clears_snapshots_and_blocks_republish` |
| PIPE-05 | P0 MUST | Dispatcher polls `next_due_at`; hourly sources, trends, daily jobs | implemented | `jobs/scheduler.py:tick`, `config/pipeline.toml [schedule]` (`dispatch_interval_s=30`, `trend_interval_s=3600`) | `test_ingest.py::test_scheduler_tick_enqueues_due_sources_once_per_slot`, `::test_scheduler_tick_enqueues_cadence_jobs`, `::test_run_dispatcher_loops_until_stopped` |
| PIPE-06 | P0 MUST | Gate public artifacts on rights/integrity/verification; atomic snapshot | implemented | `publish/gate.py`, `publish/snapshot.py` (one transaction + row lock), `publish/withdraw.py` | `test_publish.py::test_assert_no_forbidden_catches_a_leaked_segment`, `::test_gate_evaluate_standalone_reports_mode_and_reason`, `::test_publish_job_handler_publishes_through_the_queue`, `::test_disabling_a_link_only_source_withdraws_as_revoked`, AC-21 |
| PIPE-07 | P0 MUST | Configurable budgets and per-stage limits; pause low priority, retain work | implemented²⁶ | `pipeline/runs.py` (reserve/settle/release, daily + monthly ceilings), `jobs/queue.py:fail` budget class, `config/pipeline.toml [budget]` (`daily_tokens`, `monthly_tokens`, `stage_max_input_chars`, `reserve_per_call_tokens`, `max_output_tokens`) | `test_runs.py::test_run_model_pauses_when_daily_budget_is_exhausted`, `::test_inflight_reservations_count_toward_the_budget`, `::test_failed_run_releases_its_reservation`, `test_jobs_queue.py::test_budget_pause_does_not_consume_attempt`, `acceptance/test_ac_rights_security.py::test_ac24_budget_pause`, `test_gaps_backend.py::test_monthly_budget_pauses_although_today_is_fresh`, `::test_last_months_usage_does_not_pause_this_month`, `::test_monthly_ceiling_is_configured` |
| PIPE-08 | P0 SHOULD | Daily reconciliation for leases, sources, stale reviews, index hygiene | implemented²⁷ | `pipeline/reconcile.py`, `jobs/scheduler.py` | `test_trends.py::test_reconcile_handler_sweeps_health_leases_and_rights`, `::test_reconcile_calls_publish_when_the_stage_exists` |
| PIPE-09 | P1 SHOULD | Targeted reprocessing; bulk runs with dry-run, approval, rate limit | P1 – not in scope²⁸ | `admin/service.py:reprocess_article`, `api/admin.py`, `web/src/admin/ArticleDetail.tsx` | `test_admin.py::test_reprocess_enqueues_manual_key`, `::test_reprocess_unknown_stage_422` |

²⁵ PIPE-03: all clauses hold (per-source due-slot key, `model:*`/`host:*`/`fetch` buckets, bounded leases, exp
backoff with jitter, dead jobs inspectable/retryable through the admin API).
²⁶ PIPE-07: daily **and** monthly token ceilings (`[budget].monthly_tokens`, checked against committed usage plus
in-flight reservations over the same UTC calendar month in `runs.py:_reserve`), per-stage input/output caps
(`stage_max_input_chars`, `max_output_tokens`, optional `max_output_tokens_by_stage`) and the `[concurrency]` buckets, all
re-read live. Operators see the pause and the daily figure (`/api/admin/budget`, the Overview budget card,
`cain budget`, the job's `last_error`); the day-vs-month distinction sits in the `budget_paused` run row's `diagnostics`
and the `budget_paused` log line rather than in an admin view. `processing_runs.cost_estimate_usd` is never written — the
Collective is self-hosted, so cost is recorded as tokens only (ADR 0003) and `budget_ledger.cost_usd` stays 0.
²⁷ PIPE-08: sweeps stalled leases, source health and rights-invalidated snapshots; stale-review and spending-anomaly
checks named in the spec are not part of the sweep.
²⁸ PIPE-09: single-article/stage reprocessing with a `:manual:` key is implemented and tested; bulk reprocessing by
source/prompt version with dry-run cost estimate, approval and rate limit does not exist.

## §11 Architecture, APIs, search

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| ARCH-01 | P0 MUST | Self-hostable with documented setup, migrations, backups, health | implemented²⁹ | `README.md`, `compose.yaml`, `server/src/cain/db.py` (migrations and pool recovery), `api/public.py:health`, `docs/RUNBOOK.md` | `test_api_public.py::test_health`, `test_api_public.py::test_health_recovers_when_pool_reconnect_budget_expires`, `test_smoke.py::test_migrations_applied`, `acceptance/test_ac_rights_security.py::test_ac28_bootstrap_idempotent` |
| ARCH-02 | P0 MUST | Provider/adapter interfaces instead of vendor logic | renegotiated (D-027) | `sources/adapters/base.py:SourceAdapter`, `providers/base.py:ModelProvider`, `pipeline/schemas.py`, `jobs/runner.py` error classes | `test_providers.py::test_collective_is_a_model_provider`, `test_adapters.py`, `test_fetch_safe.py`, `test_publish.py::test_gate_evaluate_standalone_reports_mode_and_reason` |
| ARCH-03 | P0 MUST | Migrations, transactions, immutable ids, uniqueness, indexes | implemented | `server/migrations/0001_init.sql` (14 indexes, unique keys), `publish/snapshot.py`, `db.py` | `test_smoke.py::test_migrations_applied`, `test_jobs_queue.py::test_enqueue_returns_id_and_is_idempotent`, `test_ingest.py::test_extract_twice_on_a_link_only_source_makes_one_revision`, `test_annotate.py::test_rerun_invalidates_previous_occurrences` |
| API-01 | P0 MUST | Public responses via allowlisted projection only | implemented | `publish/projection.py` (`STORY_CARD_KEYS`, `assert_no_forbidden`), `api/schemas.py`, `api/public.py` | `test_publish.py::test_assert_no_forbidden_catches_a_leaked_segment`, `::test_related_cards_are_stripped_to_story_fields`, `test_api_public.py`, `acceptance/test_ac_rights_security.py::test_ac20_rights_public_surfaces`, `acceptance/test_ac_security_gaps.py::test_related_cards_do_not_expose_body_text` |
| API-02 | P0 SHOULD | Version ids, typed errors, request IDs, paging, cache policy, contract tests | implemented³¹ | `api/app.py` (request-id middleware, CSP, cache-control, error envelope), `api/feeds.py` cursors, `pipeline/schemas.py` | `test_api_public.py::test_security_headers_and_request_id`, `::test_openapi_and_error_envelope`, `::test_latest_cursor_pagination_stable`, `::test_latest_filters` (rejects a malformed cursor with 400) |
| SEARCH-01 | P0 MUST | Chinese+English search over authorized text, pinyin, snippets | implemented³² | `api/feeds.py:search` (pg_trgm + `websearch_to_tsquery`), `glossary/lookup.py:search`, `publish/projection.py:_search_text` | `test_api_public.py::test_search_chinese_and_english`, `::test_withdrawn_absent_from_feeds_and_search`, `test_publish.py::test_search_index_holds_the_projected_text_only`, `acceptance/test_ac_reading_trends.py::test_ac27_search_and_withdrawal`, `feed.test.tsx` ("/search") |
| SEARCH-02 | P1 SHOULD | Semantic/bilingual retrieval, embeddings with deletion policy | P1 – not in scope | — | — |

²⁹ ARCH-01: single compose topology (db + api + worker), `.env.example`, plain-SQL migrations, `/api/health`, and a
RUNBOOK with `pg_dump`/`pg_restore` steps. The restore is documented and manual; it is not exercised by any test,
and no backup job exists in the repo.
³⁰ ARCH-02: the two vendor-facing seams are declared `Protocol`s and every stage crosses a validated pydantic
contract with classified errors and timeouts; translator/reviewer/summariser/clusterer/gate are module functions
rather than swappable interfaces (the spec says names are illustrative), and there is no cancellation propagation
into an in-flight provider call.
³¹ API-02: the contract is testable at the server (`/api/openapi.json` asserted); the browser side mirrors schemas by
hand in `web/src/api/types.ts` — `pnpm gen:api` exists but `web/src/api/schema.gen.ts` is git-ignored and never
compared in CI, so the client contract is not automatically checked.
³² SEARCH-01: CJK uses trigram similarity/ILIKE and Latin uses a `simple` tsvector, glossary hits match pinyin
(tone-marked and plain), snippets come from the rights-safe search text only. Author **entity aliases** are not
indexed (only `author`, titles, teaser, source name and displayed segments), and there is no ranking by
freshness-plus-relevance tuning beyond ts_rank/similarity ordering.

## §12 Editorial administration, corrections, quality control

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| ADM-01 | P0 MUST | Authenticated admin UI plus documented secure CLI | implemented | `admin/auth.py`, `api/admin.py`, `web/src/admin/*`, `server/src/cain/cli_ext/ops.py`, `docs/RUNBOOK.md` | `test_admin.py::test_login_wrong_token_401`, `::test_login_right_token_sets_cookie`, `::test_unauthenticated_admin_401_no_data`, `::test_login_rate_limit_429`, `admin/admin.test.tsx`, `acceptance/test_ac_security_gaps.py::test_admin_requires_session`, `::test_admin_unsafe_methods_require_csrf` |
| ADM-02 | P0 MUST | Segment-by-segment review, approve, request correction, flag | implemented³³ | `admin/service.py:approve_review,hold_review,reject_review,correct_translation`, `web/src/admin/{ReviewQueue,ArticleDetail}.tsx` | `test_admin.py::test_approve_keeps_rights_ceiling`, `::test_translation_correction`, `::test_list_and_detail`, `test_translate.py::test_escalates_to_the_editorial_queue_only_when_the_summary_also_failed` |
| ADM-03 | P0 MUST | Reader correction reports with categories and rate limit | implemented (renegotiated D-023) | `api/schemas.py:CorrectionIn`, `api/public.py:post_correction`, `api/ratelimit.py`, `admin/service.py:list_corrections,update_correction`, `web/src/pages/GlossaryEntryPage.tsx:EntryCorrectionForm` (the only public form) | `test_api_public.py::test_corrections_accepted_then_rate_limited`, `test_admin.py::test_jobs_and_corrections_lists`, `article.test.tsx::'has no report-a-problem control on the page'`, `::'shows published correction notes at the top of the body'`, `acceptance/test_ac_rights_security.py::test_ac25_correction`, `e2e/tests/article.spec.ts` |
| ADM-04 | P0 MUST | Stable URL, new version, visible correction note, audit trail | implemented³⁴ | `admin/service.py:correct_translation,update_correction`, `publish/withdraw.py`, `migrations/0001_init.sql:editorial_actions`, `web/src/pages/ArticlePage.tsx` | `test_admin.py::test_translation_correction`, `test_publish.py::test_only_fixed_corrections_with_public_notes_are_shown`, `test_admin.py` withdraw test (`::test_withdraw_hides_public_article`), `article.test.tsx::'shows published correction notes at the top of the body'` |
| ADM-05 | P0 MUST | Manage glossary senses, pinyin, aliases, entities, annotations | renegotiated (D-029) | `admin/service.py:update_glossary,delete_glossary_sense,retire_glossary,feature_word`, `admin/entities.py`, `api/admin.py`, `web/src/admin/Glossary.tsx`, `web/src/admin/Entities.tsx` | `test_gaps_backend.py::test_entity_routes`, `::test_entities_cli_add_from_yaml`, `admin.test.tsx` (registry + reason-gated writes), `test_glossary.py::test_seed_idempotent_and_update` (seed path), `acceptance/test_ac_reading_trends.py::test_ac19_redirect_and_featured_word` |
| ADM-06 | P0 SHOULD | Trend merge/split/mark-rumor/pin/remove evidence, recorded | implemented (untested)³⁶ | `admin/service.py:merge_cluster,split_cluster,mark_cluster,pin_cluster,recompute_trends`, `web/src/admin/Trends.tsx` | `test_admin.py` (recompute only), `test_trends.py::test_editor_overrides_are_respected` (data level) |
| ADM-07 | P1 SHOULD | Sampled bilingual QA, source-quality reviews, eval dashboards, alerts | P1 – not in scope | — | — |

³³ ADM-02: the review UI compares source and translation segments and shows run/review metadata; approve, hold and
reject are reason-gated and tested, but the **hold/reject endpoints have no direct test** (only approve and
correct_translation are driven through the API).
³⁴ ADM-04: human corrections mint a new translation version plus a human review, public notes appear on the same
URL, and every action writes an `editorial_actions` row; an admin-facing audit-history *view* is served by
`admin/service.py` (article detail) rather than a dedicated audit page.
³⁵ ADM-05: glossary CRUD, sense deletion, retire-with-redirect, featured-word pinning and the **entity registry**
(create / update / evidence-checked approve / retire / search-with-collisions, over the API, the CLI and
`/admin/entities`) all exist. Two clauses are still unmet: no test posts to `/api/admin/glossary*` (only the acceptance
retire in AC-19), editing a glossary entry does **not** revalidate dependent annotations (only `reprocess → annotate`
does), and there is no article-annotation editing surface — the editor's levers remain reprocess, suppress and withdraw.
³⁶ ADM-06: cluster merge/split/mark/pin are implemented with reason capture and recompute; no automated test drives
these endpoints — `test_trends.py::test_editor_overrides_are_respected` only proves the recomputation honours
override rows written by SQL.

## §13 Rights, safety, privacy, security

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| RIGHTS-01 | P0 MUST | Independent policy per use: fetch, store, model, publish | implemented³⁷ | `migrations/0001_init.sql:sources` (`rights_mode/rights_basis/allow_model_processing/max_excerpt_chars/robots_checked_at/terms_notes`), `pipeline/extract.py` (`rights_decision`, `stored_text`), `docs/adr/0004-rights-default.md` | `test_ingest.py::test_extract_rights_modes`, `test_ingest.py::test_extract_payload_only_carries_content_when_the_feed_ships_it`, `test_translate.py::test_translate_refuses_when_the_source_forbids_model_processing`, `acceptance/test_ac_rights_security.py::test_ac20_rights_public_surfaces` |
| RIGHTS-02 | P0 MUST | Nothing of a source is published unless its terms allow the full translation (D-038) | implemented (D-038 supersedes the D-022/ADR 0004 summary-card default) | `admin/service.py:RIGHTS_MODES` (`link_only`, `full`), `migrations/0007_full_only.sql`, `publish/gate.py`, `publish/projection.py`, `pipeline/translate.py`, `server/config/sources.yaml` (`rights_mode: full`, `rights_basis: owner_accepted`) | `test_publish.py::test_rights_are_a_ceiling_not_a_floor`, `::test_a_link_only_source_publishes_nothing_at_all`, `::test_full_rights_shows_bilingual_segments`, `test_admin.py::test_only_two_rights_modes_exist`, `::test_a_removed_rights_mode_is_rejected`, `test_full_publish.py::test_the_database_rejects_a_removed_rights_mode`, `::test_registry_load_rejects_a_removed_rights_mode`, AC-20 |
| RIGHTS-03 | P0 MUST | Every artifact carries its rights decision, checked at each hop | implemented | `pipeline/extract.py` (decision copied per revision), `translate.py`, `publish/gate.py`, `admin/service.py:revoke_rights`, `pipeline/reconcile.py` | `test_publish.py::test_revoking_the_rights_takes_the_whole_source_down`, `::test_disabling_a_link_only_source_withdraws_as_revoked`, `test_admin.py::test_rights_downgrade_uses_revoke`, `::test_rights_upgrade_requires_basis`, `acceptance/test_ac_rights_security.py::test_ac21_revoke_and_withdraw` |
| RIGHTS-04 | P0 MUST | Retention windows and deletion workflows for raw text/logs/artifacts | implemented³⁸ | `publish/withdraw.py` (unpublish, not delete), `admin/retention.py` (`prune`, `retention_windows`), `pipeline/reconcile.py` (the scheduled half), `cli_ext/ops.py` (`cain retention prune`), `api/admin.py:POST /retention/prune`, `server/config/pipeline.toml [retention]`, `docs/RUNBOOK.md` (dump retention) | `test_publish.py::test_withdraw_clears_snapshots_and_blocks_republish` (visibility only), `test_gaps_backend.py::test_retention_windows_live_in_the_config_file`, `::test_retention_prune_clears_restricted_text_only`, `::test_retention_dry_run_changes_nothing`, `::test_retention_window_zero_disables_that_part`, `::test_reconcile_runs_the_retention_sweep`, `::test_retention_cli_prune_and_dry_run`, `::test_retention_route_deletes_only_for_admin` |
| RIGHTS-05 | P0 SHOULD | Public source directory with attribution, access limits, license links | partial³⁹ | `api/public.py:sources`, `api/schemas.py:SourceInfo`, `web/src/pages/SourcesPage.tsx`, `api/public.py:post_correction` (rights_concern category) | `feed.test.tsx::'shows the sampling caveat and rights wording in words'` |
| SEC-01 | P0 MUST | Treat all content and model output as hostile; delimited, validated | implemented | `prompts/__init__.py:wrap_untrusted`, `pipeline/schemas.py`, `pipeline/article_text.py`, `api/schemas.py` | `test_providers.py::test_wrap_untrusted_strips_injected_delimiters`, `test_runs.py::test_invalid_output_is_transient_and_keeps_raw_diagnostics`, `acceptance/test_ac_rights_security.py::test_ac22_untrusted_page` |
| SEC-02 | P0 MUST | SSRF-hardened fetch: schemes, IP checks, redirects, size/time | implemented⁴⁰ | `fetch/safe.py`, `pipeline/extract.py` (accepted response content types: `_content_allowed` / `TEXT_CONTENT_TYPES`) | `test_fetch_safe.py` (22 cases incl. `::test_rejected_before_any_connection`, `::test_redirect_to_private_address_is_rejected`, `::test_streamed_body_over_limit_is_permanent`, `::test_decompressed_size_counts_against_limit`), `test_gaps_backend.py::test_extract_refuses_a_non_html_page_and_keeps_the_feed_text`, `::test_extract_with_no_feed_summary_falls_back_to_the_title`, `::test_extract_still_reads_html_and_plain_text`, `acceptance/test_ac_security_gaps.py` |
| SEC-03 | P0 MUST | Sanitize markup, escape data, CSP, no script execution or XSS | implemented | `extract/extract.py` (plain-text segments), `api/app.py:CSP + headers`, `web/src/components/**` (text nodes only; no `dangerouslySetInnerHTML` anywhere) | `test_api_public.py::test_security_headers_and_request_id`, `acceptance/test_ac_rights_security.py::test_ac22_untrusted_page` (script/`onerror` stripped, no script in any public payload) |
| SEC-04 | P0 MUST | Admin authenticated, not anonymously writable; secrets out of clients | implemented | `admin/auth.py` (token hash, HttpOnly SameSite=Strict cookie, CSRF header), `config.py`, `deploy/` + `docs/RUNBOOK.md` (sops secrets) | `test_admin.py::test_write_without_csrf_403`, `::test_read_needs_no_csrf`, `::test_public_client_cannot_see_admin_data`, `acceptance/test_ac_rights_security.py::test_ac26_admin_auth`, `acceptance/test_ac_security_gaps.py::test_admin_unsafe_methods_require_csrf`, `admin.test.tsx` |
| SEC-05 | P0 MUST | Limit provider inputs to permitted content; reader data stays local | implemented⁴¹ | `sources.allow_model_processing` (`translate.py`, `extract.py`), `[budget].stage_max_input_chars`, `web/src/lib/vocab.ts` (browser-local) | `test_translate.py::test_translate_refuses_when_the_source_forbids_model_processing`, `::test_code_segments_are_copied_verbatim_and_never_sent_to_model`, `test_runs.py::test_run_model_truncates_overlong_input` |
| SEC-06 | P0 SHOULD | Dependency scanning, lockfiles, updates, audit logs, redaction, attack tests | partial⁴² | `server/uv.lock`, `web/pnpm-lock.yaml`, `.github/dependabot.yml`, `.github/workflows/ci.yml`, `log.py`, `admin/service.py` audit | `acceptance/test_ac_security_gaps.py` (auth bypass + SSRF + rights leak), `test_api_public.py::test_security_headers_and_request_id` |
| PRIV-01 | P0 MUST | No registration for reading; anonymous local saves, disclosed, no tracking | implemented | `api/public.py` (no auth), `web/src/pages/SavedPage.tsx` disclosure, `web/src/styles/fonts.ts` (self-hosted fonts), `api/app.py` (no analytics) | `glossary.test.tsx` (saved disclosure string), `vocab.test.ts`, `admin.test.tsx` (public paths need no cookie) |

³⁷ RIGHTS-01: the five uses are governed by distinct fields (`rights_mode` for public output,
`allow_model_processing` for external sending, `stored_text`/`extraction_scope` for storage, robots + `fetch/safe` for
fetching) with a recorded basis per revision. `max_excerpt_chars` is a leftover column: since D-038 nothing quotes part
of an article, so no code reads it. The policy is **per source**, not
per article, so a single article needing an exception requires a source-level change plus re-ingest.
³⁸ RIGHTS-04: withdrawal is still *not* deletion. Two windows are now enforced and tested — `[retention].raw_text_days`
(clears `source_segments.text` and sets `stored_text = false` on revisions **whose own rights decision was
`link_only`** (D-038: the only mode below `full`), skipping anything in `review_required`, so ids/`text_hash`/`content_hash` survive for
provenance) and `[retention].failed_artifact_days` (nulls `processing_runs.diagnostics`). Run by the daily `reconcile`
sweep and on demand by `cain retention prune [--dry-run]` / `POST /api/admin/retention/prune`; `0` disables a part.
Still open: revisions whose decision was `full` are never touched (they are what the site shows), there is no
window for application logs or for the `pg_dump` files (the 30-day rule in the RUNBOOK is an instruction to a human),
and there is no expedited-sensitive-removal path beyond ordinary withdrawal.
³⁹ RIGHTS-05: the directory shows name, type, region, affiliation, rights mode in words, health and the methodology
note, and readers can file a `rights_concern` correction. `sources.license_url` / `attribution` are **not exposed**
publicly, and there is no dictionary/thesaurus ToS confirmation recorded.
⁴⁰ SEC-02: schemes, ports, resolved-IP pinning (DNS-rebinding safe), redirect re-validation, decompressed size cap
and timeouts are implemented and tested. A body whose declared media type is not `text/html`, `application/xhtml+xml`
or `text/plain` is no longer handed to the parser: `pipeline/extract.py:_content_allowed` records
`extraction_status = 'unsupported'` and falls back to the feed excerpt, or to the title alone, instead of inventing
content out of binary noise. `fetch/safe.py` still returns whatever bytes arrive — the check lives in the stage that
parses them, which is also where the feed-excerpt fallback belongs.
⁴¹ SEC-05: input scoping and truncation are enforced and tested. The spec's "review provider data
retention/privacy settings" is an operational step with no artefact in the repo (ADR 0003 covers model choice only).
⁴² SEC-06: lockfiles are committed and CI installs `--frozen-lockfile`; every editorial/admin action writes an
`editorial_actions` row with actor + reason; and secrets/private data are kept out of the record by construction —
admin session tokens are stored as SHA-256 (`admin/auth.py`), correction clients as a salted hash with the raw IP never
stored (`api/ratelimit.py:correction_client_hash`), and `log.py` documents that bodies and keys are never logged (there
is no automatic redaction filter, so this is a convention plus review, not a mechanism). Unauthorized admin access,
rights bypass via direct API, SSRF and malicious model output are all tested. `.github/dependabot.yml` opens update PRs
weekly for `uv` (`server/`) and `pnpm` (`web/`) and monthly for Actions and the Dockerfile, which is the documented
update route. Still open: no `pip-audit`/`pnpm audit`/`osv-scanner` job in CI (Dependabot alerts depend on repository
settings we do not control from this repo), and the e2e/a11y suites are not run in CI either.

## §14 Non-functional requirements

| ID | Priority | Requirement | Status | Code | Tests |
| --- | --- | --- | --- | --- | --- |
| NFR-01 | P0 MUST | WCAG 2.2 AA target: keyboard, labels, focus, contrast, reflow | implemented (axe in CI e2e, `e2e/tests/a11y.spec.ts`) | `web/src/styles/tokens.css`, ARIA roles/labels in `annotations/`, `feed/`, `article/`, `glossary/` components (98 `aria-*` uses) | `annotations.test.tsx` (keyboard open, Escape, focus return, accessible names, phone sheet), `glossary.test.tsx` (review deck keyboard + Escape), `e2e/tests/a11y.spec.ts` (axe + one h1 + Tab-to-nav at 1280 and 390), `e2e/tests/home.spec.ts` (no sideways scroll at 390) |
| NFR-02 | P0 MUST | Article and glossary work on phone and desktop; no hover-only | implemented⁴⁴ | CSS modules with `--bp-md/--bp-lg`, `ContextCard` bottom sheet, `article.module.css` code `overflow-x` | `annotations.test.tsx::'becomes a bottom sheet with a backdrop on phone widths'`, `e2e/tests/screens.spec.ts` (every page at 390 / 768 / 1280), `e2e/tests/article.spec.ts` (tap opens a sheet inside the viewport at 390), `e2e/tests/home.spec.ts` (no sideways scroll at 390) |
| NFR-03 | P0 SHOULD | p75 LCP ≤2.5 s, INP ≤200 ms; no model calls on public reads | partial⁴⁵ | `api/app.py` cache-control, `api/feeds.py` cursors, `publish/snapshot.py` (precomputed `public_doc`), static SPA build | `test_api_public.py::test_health` (no-store), `::test_latest_filters` (`public, max-age=60` asserted there) |
| NFR-04 | P0 SHOULD | Publish eligible items ≤2 h after discovery; track lag | implemented⁴⁶ | `jobs/scheduler.py`, `sources.poll_interval_s`, `api/feeds.py:home` (`pipeline.stale`), `api/public.py:health`, `admin/service.py:_lag_stats` (24 h window, p50/p90 ingest lag + separate source-delay p50), `web/src/admin/Overview.tsx` (lag card vs the 2 h target) | `test_ingest.py::test_scheduler_tick_enqueues_due_sources_once_per_slot`, `home.test.tsx` ("warns… when the pipeline is stale"), `test_gaps_backend.py::test_overview_reports_lag_and_source_delay`, `::test_overview_lag_is_honest_with_no_data`, `::test_overview_lag_measures_the_first_publication`, `admin.test.tsx` (lag cases) |
| NFR-05 | P0 MUST | Last good feed readable; restart-safe queue; backups/restore tested | implemented⁴⁷ | `publish/snapshot.py` (immutable snapshots), `trends/snapshot.py` (keeps last published), `jobs/queue.py` leases, `docs/RUNBOOK.md` | `acceptance/test_ac_ingest_summary.py::test_ac23_expired_lease_is_reaped_and_retried_without_duplicate_artifacts`, `test_jobs_queue.py::test_reap_expired_returns_job_and_blocks_late_complete`, `test_trends.py::test_job_level_failure_records_a_failed_snapshot`, `test_publish.py::test_withdraw_clears_snapshots_and_blocks_republish` |
| NFR-06 | P0 MUST | UTF-8, language tags, Chinese punctuation/pinyin, tz-aware dates | implemented | `extract/extract.py:detect_language`, `sources.languages`, `db.py`/migrations (timestamptz), `api/schemas.py` (ISO-8601 `Z`), `web/src/**` `lang` attributes, `glossary/pinyin.py` | `test_ingest.py::test_language_detection_boundaries`, `::test_extract_article_fenced_code_and_traditional_script`, `test_glossary.py::test_pinyin_utils`, `test_annotate.py::test_surrogate_pair_text_keeps_code_point_offsets`, `test_api_public.py::test_health` |
| NFR-07 | P0 MUST | Structured logs and metrics across the pipeline; alert on sustained issues | renegotiated (D-018) | `log.py` (JSON lines with job/run ids), `api/public.py:health`, `admin/service.py:overview,jobs_overview,budget_usage`, `pipeline/reconcile.py` | `test_admin.py::test_overview_shape`, `::test_jobs_and_corrections_lists`, `::test_budget_endpoint_reflects_ledger`, `test_trends.py::test_reconcile_handler_sweeps_health_leases_and_rights` |
| NFR-08 | P0 MUST | Budget plus safe stage limits; dedupe before paid work; no re-enrichment | implemented⁴⁹ | `pipeline/runs.py`, `jobs/queue.py` idempotency + `config_hash`, `admin/service.py:budget_usage,today_budget`, `web/src/admin/Budget.tsx` | `test_runs.py` (budget cases), `test_enrich_summary.py::test_screen_is_idempotent_per_revision_and_config`, `test_admin.py::test_budget_endpoint_reflects_ledger`, `acceptance/test_ac_rights_security.py::test_ac24_budget_pause` |
| NFR-09 | P0 MUST | Typed contracts, documented migrations/config, pins, tests, rollback docs | implemented | `api/schemas.py`, `pipeline/schemas.py`, `server/migrations/`, `server/config/pipeline.toml`, `uv.lock`/`pnpm-lock.yaml`, `.github/workflows/ci.yml`, `docs/RUNBOOK.md` | `test_api_public.py::test_openapi_and_error_envelope`, `test_smoke.py::test_pipeline_config_loads`, `test_providers.py::test_prompt_file_rejects_bad_front_matter`, CI `test` job |
| NFR-10 | P0 MUST | Consistent revisions; caches/index follow withdrawals; no mismatched references | implemented | `publish/snapshot.py`, `publish/withdraw.py`, `pipeline/reconcile.py`, `api/feeds.py:_CURRENT_FROM`, `glossary` redirects | `test_api_public.py::test_withdrawn_absent_from_feeds_and_search`, `test_publish.py::test_search_index_holds_the_projected_text_only`, `test_annotate.py::test_rerun_invalidates_previous_occurrences`, `test_trends.py::test_withdrawn_article_leaves_the_evidence_on_recompute`, AC-21/AC-27 |

⁴³ NFR-01: the interaction surfaces named by the spec (dotted-underline triggers, context cards, learning
highlights) have keyboard/screen-reader/phone tests, and `e2e/tests/a11y.spec.ts` runs axe at 1280 px and 390 px over
every public page (no serious/critical violations, exactly one h1, Tab reaches the nav). What is still missing is a
contrast/reflow policy beyond axe's rules, coverage of the admin screens, and a CI job that runs the suite (see Known
gaps).
⁴⁴ NFR-02: verified by jsdom width-switch tests **and** by the e2e suite — `e2e/tests/screens.spec.ts` photographs every
page at 390 / 768 / 1280 px and refuses to shoot a skeleton, while `home.spec.ts` asserts nothing scrolls sideways at
phone width. Those specs are run locally (`cd e2e && pnpm exec playwright test`), not from CI.
⁴⁵ NFR-03: the structural conditions (snapshot reads, cursor paging, `max-age=60`, no provider call in the public
request path) hold; no LCP/INP measurement has ever been recorded under documented conditions.
⁴⁶ NFR-04: lag is measured, not just configured. `admin/service.py:_lag_stats` reports, over the articles that **first**
went public in the last 24 h, the p50/p90 of (first publication − discovery) as the pipeline's own delay and, separately,
the p50 of (discovery − the source's stated publication time) as the source's delay — the two the spec asks to keep
apart. No data says `n: 0` with null percentiles rather than a zero. The Overview card compares the p50 against the
spec's 120-minute aim. Still not tracked: per-priority breakdowns, an alert when the aim is missed (NFR-07), and the
processing-split beyond "discovered → first published".
⁴⁷ NFR-05: crash/restart durability, last-good serving and honest stale states are all implemented and tested. The
"backups and restore procedure tested" clause is met by a documented, manually executed restore (`docs/RUNBOOK.md`
"Backups and restore") — no scheduled backup job and no automated restore test.
⁴⁸ NFR-07: structured logging, `/api/health`, admin overview/queue/budget views and the reconcile sweep cover the
named signals, but there is **no metrics endpoint and no alerting** — ingest-to-publish lag, latency percentiles and
review-finding rates are not exported, so "alert on sustained issues" is unmet.
⁴⁹ NFR-08: dedupe-before-paid-processing and the no-re-enrichment-on-unchanged-inputs rule are enforced through
`config_hash` idempotency; usage is reported in tokens and no USD estimate or billed amount is produced (see
PIPE-07).

---

## Acceptance criteria (spec §16)

Server tests live in `server/tests/acceptance/` (`pytest`), web tests in `web/src/**/*.test.tsx` (`vitest`), browser
tests in `e2e/tests/*.spec.ts` (Playwright against the real API with `cain demo seed` content, 87 tests in 6 files —
local only, `ci.yml` does not run them).

| AC | Tests |
| --- | --- |
| AC-01 | `server/tests/acceptance/test_ac_ingest_summary.py::test_ac01_repeated_feed_and_tracking_variant_stay_one_article_with_one_revision`; `::test_ac01_two_sources_same_paragraph_is_one_enrichment`; `server/tests/test_ingest.py::test_ac01_repeated_polls_one_identity_and_idempotent_extract`; `::test_ac01_empty_feed_is_recorded_as_success` |
| AC-02 | `test_ac_ingest_summary.py::test_ac02_rate_limited_and_denied_sources_do_not_stop_the_healthy_one`; `test_ingest.py::test_ac02_rate_limit_backs_off_denial_is_dead_others_continue`; `::test_ac02_repeated_transient_errors_widen_the_backoff` |
| AC-03 | `test_ac_ingest_summary.py::test_ac03_unknown_date_stays_unknown_and_is_never_invented`; `::test_ac03_truncated_page_summary_is_not_claimed_as_full_text`; `::test_ac03_corrected_page_supersedes_the_old_summary_and_reaches_the_public_doc`; `test_ingest.py::test_ac03_unknown_date_stays_unknown`; `::test_ac03_content_change_supersedes_derived_artifacts` |
| AC-04 | `test_ac_ingest_summary.py::test_ac04_interview_keeps_arguments_attributed_and_shows_in_voices`; `server/tests/test_enrich_summary.py::test_summarize_stores_pending_review_with_full_segment_ids` |
| AC-05 | `test_ac_ingest_summary.py::test_ac05_rubric_selects_the_deep_essay_and_keeps_both_viewpoints`; `test_enrich_summary.py::test_screen_archival_essay_scores_without_freshness_signal` |
| AC-06 | `acceptance/test_ac_translation_trends.py::test_ac06_major_omission`; `acceptance/test_ac_reading_trends.py::test_ac06_major_translation_finding_blocks_reading`; `test_translate.py::test_dropped_negation_is_caught_by_the_reviewer` |
| AC-07 | `acceptance/test_ac_translation_trends.py::test_ac07_same_model_disclosed`; `acceptance/test_ac_reading_trends.py::test_ac07_translation_provenance_and_alignment`; `server/tests/test_publish.py::test_ac07_newer_unreviewed_translation_does_not_steal_the_old_approval`; `::test_same_model_review_is_not_reported_as_independent`; `web/src/components/article/article.test.tsx` ('labels a same-model check honestly (VER-03)') |
| AC-08 | `acceptance/test_ac_translation_trends.py::test_ac08_invalid_review`; `test_translate.py::test_invalid_review_is_transient_and_stores_no_review`; `::test_partial_coverage_is_never_a_full_pass`; `test_enrich_summary.py::test_review_invalid_output_raises_transient_and_stores_no_pass`; `::test_review_partial_coverage_is_not_a_full_pass` |
| AC-09 | `acceptance/test_ac_ingest_summary.py::test_ac09_lab_record_claim_stays_a_claim_and_is_only_reviewed_not_fact_checked` |
| AC-10 | `test_ac_ingest_summary.py::test_ac10_summary_without_evidence_never_reaches_the_public_until_it_passes`; `test_enrich_summary.py::test_review_major_finding_blocks_and_retries_until_attempt_cap`; `::test_review_of_unsupported_bullet_blocks_even_when_model_passes` |
| AC-11 | `acceptance/test_ac_translation_trends.py::test_ac11_affiliation_and_rumor`; `server/tests/test_trends.py::test_ac11_syndicated_release_does_not_dominate` |
| AC-12 | `acceptance/test_ac_translation_trends.py::test_ac12_synthesis_failure`; `acceptance/test_ac_reading_trends.py::test_ac12_empty_trends`; `test_trends.py::test_ac12_no_evidence_gives_an_empty_snapshot`; `web/src/components/glossary/glossary.test.tsx` ("is honest about empty, stale and never") |
| AC-13 | `acceptance/test_ac_annotations.py::test_ac13_normal_mode_highlights_useful_terms_and_never_acronyms`; `web/src/components/annotations/annotations.test.tsx` ("context card", "does not leak annotations from another layer or segment") |
| AC-14 | `acceptance/test_ac_annotations.py::test_ac14_anchors_slice_the_shipped_text_exactly_across_an_astral_character`; `web/src/components/annotations/annotations.test.tsx` ("code point spans": astral slice, stale span dropped, overlaps resolved) |
| AC-15 | `acceptance/test_ac_annotations.py::test_ac15_two_approved_people_sharing_one_chinese_name_stay_unresolved`; `web/src/pages/people.test.tsx` |
| AC-16 | `acceptance/test_ac_annotations.py::test_ac16_the_sense_that_fits_the_article_is_the_one_shipped`; `web/src/components/annotations/annotations.test.tsx` ("marks uncertainty and separates contextual use from the alternate sense") |
| AC-17 | `acceptance/test_ac_annotations.py::test_ac17_repeated_term_first_card_plus_learning_only_occurrences`; `web/src/components/annotations/annotations.test.tsx` ("reader toggles": persists, restores position) |
| AC-18 | `e2e/tests/vocab.spec.ts` (save from a card → reload → /saved → review reveal → remove; blocked storage explains the limitation); `web/src/lib/vocab.test.ts`; `web/src/components/glossary/glossary.test.tsx` |
| AC-19 | `acceptance/test_ac_reading_trends.py::test_ac19_redirect_and_featured_word`; `web/src/components/glossary/glossary.test.tsx` ("keeps a saved id working after the entry was merged elsewhere"); `server/tests/test_glossary.py::test_get_entry_redirect_and_retired` |
| AC-20 | `acceptance/test_ac_adr0005.py::test_adr0005_only_complete_full_rights_articles_publish_and_nothing_else_leaks` (live ADR 0005 policy); `acceptance/test_ac_adr0005.py::test_adr0005_incomplete_translation_is_never_public`; `acceptance/test_ac_rights_security.py::test_ac20_rights_public_surfaces`; `acceptance/test_ac_security_gaps.py::test_related_cards_do_not_expose_body_text`; `test_publish.py::test_assert_no_forbidden_catches_a_leaked_segment`; `test_translate.py::test_translate_refuses_a_link_only_revision` (`e2e/tests/rights.spec.ts` covers the `link_only` demo source; the web worker owns that file) |
| AC-21 | `acceptance/test_ac_rights_security.py::test_ac21_revoke_and_withdraw`; `test_publish.py::test_revoking_the_rights_takes_the_whole_source_down`; `::test_disabling_a_link_only_source_withdraws_as_revoked`; `test_admin.py::test_withdraw_hides_public_article` |
| AC-22 | `acceptance/test_ac_rights_security.py::test_ac22_untrusted_page`; `acceptance/test_ac_security_gaps.py::test_private_article_url_is_rejected`; `::test_redirect_to_private_address_is_rejected`; `server/tests/test_fetch_safe.py` |
| AC-23 | `acceptance/test_ac_ingest_summary.py::test_ac23_expired_lease_is_reaped_and_retried_without_duplicate_artifacts`; `test_jobs_queue.py::test_reap_expired_returns_job_and_blocks_late_complete` |
| AC-24 | `acceptance/test_ac_rights_security.py::test_ac24_budget_pause`; `test_runs.py::test_run_model_pauses_when_daily_budget_is_exhausted`; `test_jobs_queue.py::test_budget_pause_does_not_consume_attempt` |
| AC-25 | `acceptance/test_ac_rights_security.py::test_ac25_correction`; `test_admin.py::test_translation_correction`; `web/src/components/article/article.test.tsx` (corrections); `web/src/admin/admin.test.tsx` (reason-gated writes) |
| AC-26 | `acceptance/test_ac_rights_security.py::test_ac26_admin_auth`; `acceptance/test_ac_security_gaps.py::test_admin_requires_session`; `::test_admin_unsafe_methods_require_csrf`; `test_admin.py::test_unauthenticated_admin_401_no_data`; `::test_public_client_cannot_see_admin_data` |
| AC-27 | `acceptance/test_ac_reading_trends.py::test_ac27_search_and_withdrawal`; `test_api_public.py::test_search_chinese_and_english`; `::test_withdrawn_absent_from_feeds_and_search`; `web/src/components/feed/feed.test.tsx` ("/search") |
| AC-28 | `acceptance/test_ac28_deploy_outage_restore.py` (fresh bootstrap ×2, provider outage → throttled jobs + public reads served + recovery, dump → restore into a fresh DB serves the same articles); `acceptance/test_ac_rights_security.py::test_ac28_bootstrap_idempotent` |
| AC-29 | `e2e/tests/a11y.spec.ts` (axe: zero serious/critical violations on home, latest, voices, article, trending, glossary, saved, sources at 1280 and 390; one h1 per page; keyboard reaches nav); `e2e/tests/article.spec.ts` (keyboard open/Escape/focus return, phone sheet fits viewport); `e2e/tests/home.spec.ts` (no sideways scroll at 390) |

---

## D-033 design additions (Claude Design prototype, owner 2026-12-01)

| Feature | Code | Tests |
| --- | --- | --- |
| Five-tab sticky masthead, dark footer, black page bands | `components/Masthead.tsx`, `Footer.tsx`, `PageBand.tsx`, `lib/useScrollReset.ts` | `components/masthead.test.tsx`, `lib/useScrollReset.test.tsx`, `e2e/tests/masthead.spec.ts`, `a11y.spec.ts` |
| Search panel (exact match, stories, terms, people) / phone sheet | `components/search/InlineSearch.tsx`; `api/feeds.py` `search` | `components/search/InlineSearch.test.tsx`, `tests/test_api_d033.py`, `e2e/tests/search.spec.ts` |
| Home trends expanding in place, More top stories | `components/home/*`, `pages/HomePage.tsx` | `components/home/home.test.tsx`, `e2e/tests/home.spec.ts` |
| Article: word-split title, In short, term cards, Original Chinese, author rail | `components/article/*`, `components/annotations/*`; `pipeline/title_gloss.py`, `publish/extras.py`, `pipeline/profile_entities.py` (authors) | `components/article/article.test.tsx`, `annotations.test.tsx`, `tests/acceptance/test_ac_d033_extras.py`, `test_ac_d033_people.py`, `e2e/tests/article.spec.ts` |
| Latest (section toggles, forms, day groups, weekly count), Top tiles | `pages/LatestPage.tsx`, `pages/TopPage.tsx`, `api/counts.ts`; `/api/latest/counts` | `pages/latest.test.tsx`, `top.test.tsx`, `api/counts.test.ts`, `tests/test_api_d033.py` |
| Voices quote cards (verbatim pull quote + stated role) | `pages/VoicesPage.tsx`; `pipeline/voice_quote.py` | `pages/voices.test.tsx`, `tests/acceptance/test_ac_d033_extras.py` |
| Glossary (categories, List/Cards, WOD tile), Entry (characters, related, seen-in) | `pages/Glossary*.tsx`, `components/glossary/*`; `pipeline/glossary_chars.py`, `glossary/recategorise.py`, `glossary/lookup.py` | `components/glossary/glossary.test.tsx`, `tests/test_glossary_d033.py`, `tests/test_api_d033.py` |
| Saved (Cards/List, swipe review deck) | `pages/SavedPage.tsx`, `components/glossary/ReviewDeck.tsx`, `lib/vocab.ts` | `pages/saved.test.tsx`, `e2e/tests/vocab.spec.ts` |
| People (licence-checked Commons photo, intro, roles), Sources | `pages/PeoplePage.tsx`, `pages/SourcesPage.tsx`; `entities/photos.py`, `/api/people/{id}/photo` | `pages/people.test.tsx`, `pages/sources.test.tsx`, `tests/acceptance/test_ac_d033_people.py` |

## D-035 catch-up and polish (2026-12-01)

| Item | Code | Tests |
| --- | --- | --- |
| Trends page to design, nav tab, rail link | `web/src/pages/TrendingPage.tsx`, `components/trends/*`, `components/Masthead.tsx` | `pages/trending.test.tsx`, `e2e/tests/trending.spec.ts` |
| Rail sized to the top pick | `components/home/useFitCount.ts`, `TrendingRail.tsx` | `useFitCount.test.ts`, `home.test.tsx`, `e2e/tests/home.spec.ts` |
| Voices quote jump | `components/article/QuoteHighlight.tsx`, `pages/VoicesPage.tsx` | `quoteHighlight.test.tsx`, `e2e/tests/voices.spec.ts` |
| Backlog alarm | `pipeline/freshness.py`, `/api/health`, `admin/Overview.tsx`, `cain jobs stats` | `tests/test_freshness.py`, `admin.test.tsx` |
| Faithful headlines (summarize v5); age limit `too_old`; cap 20; reviews on qwen3-8-27b | `prompts/summarize.v5.md`, `pipeline/screen.py`, `config/pipeline.toml` | `tests/test_entity_wiki.py`, `tests/test_enrich_summary.py` |

## D-034 owner polish pass (2026-12-01)

| Change | Code | Tests |
| --- | --- | --- |
| Only showable annotations (no uncertain/empty/unprofiled), people at first mention only, `name_pinyin` | `publish/projection.py` `_annotations`, `pipeline/annotate.py`, prompt `annotate.v2` | `tests/test_d034_annotations.py`, `components/annotations/annotations.test.tsx` |
| Profiles for notable names only (pseudonyms, given-name-only, private people skipped) | `pipeline/profile_entities.py`, prompt `entity_profile.v4`, migration `0005_entity_profile_status.sql` | `tests/test_d034_annotations.py` |
| Fewer caveats; TL;DR shows none; meta line is reading time only; no model names to readers | prompt `summarize.v4`, `components/article/*`, `pages/PeoplePage.tsx`, `pages/GlossaryEntryPage.tsx` | `components/article/article.test.tsx`, `pages/people.test.tsx`, `components/glossary/glossary.test.tsx` |
| Pinyin toggle (ruby over all Chinese text, lazy pinyin-pro) | `components/annotations/AnnotatedText.tsx`, `lib/pinyin.ts` | `components/annotations/annotations.test.tsx` |
| AI-development top pick; themed trends (≥2 sources, ≥3 articles, `is_trend`); Voices = personal blogs | `api/feeds.py`, `trends/*`, prompts `trend_synthesis.v2`/`trend_themes.v1`, `trends/themes.py`, migration 0006, `config/pipeline.toml` `[ranking]`/`[trends]`, `config/sources.yaml` | `tests/test_d034_home.py`, `tests/test_trends.py`, `tests/test_trend_themes.py`, `components/home/home.test.tsx` |
| One-row footer, Notices on /sources, whole-row Latest links, WOD pinyin under the hanzi | `components/Footer.tsx`, `pages/SourcesPage.tsx`, `pages/LatestPage.tsx`, `components/home/WordOfDay.tsx`, `components/glossary/Cells.tsx` | `components/footer.test.tsx`, `pages/sources.test.tsx`, `pages/latest.test.tsx`, `components/home/home.test.tsx` |

## Known gaps (P0 MUST)

Closed since the first traceability pass: AC-28 and NFR-05 (nightly backups plus an automated restore test). RNK-03, CLS-01 and SRC-05 now have tests (`server/tests/test_final_gaps.py`).
PIPE-08 now reports stale reviews and spend anomalies, ED-06 adds a content-mix report, and ANN-07 adds annotation
suppression (admin Overview / article detail). NFR-01 and AC-29 now run in CI (the `e2e` job gates image publishing).
RIGHTS-04, PIPE-07, PROV-04, ENT-01, NFR-04 and SEC-02/06 are implemented (see their rows).

Renegotiated in docs/DECISIONS.md (what ships instead, and the follow-up):
UX-03 (D-017), NFR-07 (D-018), NFR-03 (D-019), the publication model (D-022),
reader-facing provenance and corrections (D-023), trend display (D-024), ED-08 (D-025), ING-03 (D-026), ARCH-02 (D-027),
SEC-05 (D-028).

Still open (owner-visible, not blocking):
- **ADM-05** is renegotiated (D-029): annotations are managed by suppress / regenerate / editing the glossary entry or
  entity, with no free-text editor for one note.
- **TREND-02** is met (hourly recompute). The debounced refresh after a batch is marked "optional" in the spec and is not built.
- **NFR-04** (a P0 SHOULD) is measured on admin Overview (p50/p90 lag against the 2 h aim). It is not tracked per source
  priority and has no alerting (D-018).
- **Throughput (ADR 0005)**: every published article needs a chunked translation plus two reviews, at 2 flash + 1 inkling
  calls at a time. `enrich_per_source_daily`, `[publication].max_chars` and the daily token budget decide how much reaches the site.

ENT-01 / ENT-04 / ANN-05 / ANN-07: Wikipedia backgrounds are extracted, identity-checked, cited and projected by `entities/wikipedia.py`, `pipeline/profile_entities.py` and `publish/projection.py`; `tests/test_entity_wiki.py` covers entity name anchors and profile behavior.
