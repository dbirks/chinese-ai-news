# Implementation roadmap

This is an execution guide subordinate to the full product specification. Milestones are dependency-based, not time estimates.

## M0 — Bootstrap and source feasibility

- Inspect repository and select a minimal architecture. Proposed stack: Next.js/TypeScript, Python, PostgreSQL, Docker Compose; select versions based on current support and record rationale.
- Add package manifests, lockfiles, lint/type/test configuration, migrations, .gitignore, example environment configuration, CI and real local startup instructions.
- Validate a small, diverse set of candidate sources using permitted RSS/API access. Record response status, dates, coverage, rights and limitations; do not mark untested sources active.
- Create synthetic or licensed Chinese test fixtures, including simplified/traditional text, code, quotations, ambiguous terms and adversarial input.
- Define schema and stage contracts before processing real content. Configure separate model roles, no hardcoded provider IDs.

## M1 — First end-to-end vertical slice

One approved source -> discovery -> normalized article -> duplicate detection -> rights decision -> screening -> structured TL;DR -> translation of permitted material -> independent fidelity review -> published reader page.

Persist immutable source revisions and processing attempts. Demonstrate restart recovery, repeated discovery without duplicate publication, original link, opinion/source-type label, visible provenance and an honest failure state. Where full translation is not permitted, show the original link and independently generated summary instead. Use fixture providers in CI.

**Gate:** repeat the run twice and restart the worker; no duplicate articles or unjustified model calls, no unverified translation marked verified, no restricted content in public endpoints. Run applicable acceptance tests from the specification.

## M2 — Curation and editorial controls

Implement multiple approved sources, source health, ranked and chronological feeds, Opinions/Voices, classification, author attribution, corrections, operator review and overrides. Expose score explanations. Keep source eligibility separate from editorial ranking.

**Gate:** opinion and company claims remain attributed; independent critiques can rank highly; syndicated duplicates do not crowd out original articles; corrected source revisions invalidate dependent artifacts.

## M3 — Reading and Mandarin

Implement rights-aware article views, contextual term/person annotations, optional dense learning highlights, glossary, saved vocabulary, daily term selection, bilingual search as feasible. Validate annotation anchors against exact content versions. Include keyboard/touch interaction, mobile layout and screen-reader tests.

**Gate:** users can save/remove terms and revisit them after reload; ordinary reading remains uncluttered; ambiguous people and terms do not produce invented background information.

## M4 — Trends and continuous operation

Build event clustering using structured article summaries plus source evidence. Use deduplication, independent source diversity, recency and momentum; allow manual split/merge. Run source polling on due schedules (hourly for high priority) with continuously draining durable jobs; refresh trends hourly by default. Add retries, dead-letter inspection, cost ceilings, stale-data indicators and health metrics.

**Gate:** repeated syndicated release coverage does not falsely dominate; independent analysis is retained; model/provider failure does not break public reads; retries are bounded and unchanged inputs are cached.

## M5 — Self-hosted release

Add admin access control, security regression tests, rights checks across all surfaces, deployment docs, secrets management, backups and a restore exercise, operator runbook, and accessibility review. Integrate the separate design agent's work without removing functional contracts.

**Gate:** reproducible deployment from a clean checkout, successful migration and restore, documented tests and known limitations, verified source health, budget controls, and owner review before public release.

## Later

Broader automated author discovery, curated WeChat/Zhihu/Jike integrations where permitted, user accounts and cross-device synchronization, audio/visual media and transcripts. Do not expand to multimedia until the text pipeline is dependable.

## Initial task checklist

1. Read canonical requirements; create a requirement-to-test traceability matrix.
2. Validate a handful of sources across blogs, communities and laboratory announcements.
3. Record architecture decisions and initialize the project.
4. Build M1 using fixtures plus at least one approved live source.
5. Report checks actually run, blockers and next milestone.

Do not claim milestone completion on documentation alone.
