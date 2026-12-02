# ADR 0004: Rights default — summary and link only for live sources

Date: 2026-11-28 · Status: superseded by ADR 0005 (amended for the public site, D-037)

**Decision.** Every live source starts at `rights_mode: summary_only` (`public_feed_summary` basis): we store text only
to generate our own summary, and publish title, metadata, an independently written English TL;DR and the original link.
Excerpt/full bilingual modes are enabled only per source with an explicit license or permission recorded in
`rights_basis`; until then they are exercised only with synthetic or owned fixtures.

**Why.** RIGHTS-01..03: a public feed is not permission to republish a translation. The site is tailnet-only, but the
policy is enforced in the publish gate regardless of where it runs.

**Consequences.** Live articles show TL;DR + link, not translations. Mandarin highlights on live articles are limited to
terms in the summary and title layers.
