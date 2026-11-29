# ADR 0005: Publish only complete, fully translated and reviewed articles (owner decision)

Date: 2026-11-28 · Status: accepted (owner) · Supersedes ADR 0004 for the tailnet deployment

**Decision.** An article appears on the site only after all of these are true for its current revision:
- the full text is translated, segment by segment;
- the translation is reviewed by the independent second model and passes (minor findings allowed per config);
- the summary is generated and passes its own independent review.

Link-only and summary-only cards are no longer published. Live sources move to `rights_mode: full` with
`rights_basis: owner_private_tailnet`.

**Why.** The owner wants every item readable in full English, with a summary, and nothing half-processed on the page.

**Risk.** Full translations of third-party articles are derivative works. The site is private (reachable only on the
owner's tailnet) and not published publicly. Before any public deployment, revisit this per source: ask for permission,
use an explicit license, or fall back to ADR 0004 summary/link mode. The rights machinery (per-source `rights_mode`,
the gate, withdrawal) is unchanged, so reverting is a config change: set sources back to `summary_only` and
`[publication] require_full_translation = false`.

**Consequences.** Throughput drops a lot. Each article now needs translation (chunked) plus a review on top of
screening and the summary, at 1 flash + 1 inkling call at a time. Items in progress are not visible (held, not published).
Public model names are shown as friendly names ("Qwen 3.8 Flash Next", "Inkling 2 Mini"); exact model ids remain stored
and visible in admin (PROV-01 data is unchanged; PROV-02 display is simplified by owner decision). The reader correction
form is removed from article pages by owner decision; the API endpoint and admin queue remain (ADM-03 renegotiated).
