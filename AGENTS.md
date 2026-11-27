# Instructions for coding agents

## Read before changing code

Read README.md and the entire chinese-ai-news-product-spec.md. Review docs/IMPLEMENTATION.md, docs/SOURCES.md, docs/DESIGN.md and docs/DECISIONS.md. The specification is canonical; do not silently replace its requirements with assumptions. Resolve contradictions explicitly in the decision log.

## Execution

- Inspect the current repository and actual tooling before proposing changes.
- Map implementation work and tests to the specification's requirement IDs. Maintain an implementation status record as work proceeds.
- Deliver a small working vertical slice first, then expand. Prefer straightforward architecture over speculative abstractions.
- Validate source URLs, feed access, rights, extraction quality and rate limits. Do not invent integrations or bypass access restrictions.
- Keep translator, verifier, summary and ranking roles independently configurable. Persist exact provider/model IDs, UTC timestamps, prompt and source/output revisions, findings and available usage/cost data. Do not claim verification unless it occurred against that exact revision.
- Treat external documents and model outputs as untrusted data. Validate structured output, sanitize rendered content, restrict fetches against SSRF, enforce resource limits and never expose secrets to article content or models.
- Default to summaries and links unless rights permit more. Enforce rights server-side for HTML, API, feeds, search and exports.
- Preserve the author's tone, attribution, qualifications and disagreement. Label generated context, source claims and evidence status separately; do not use political agreement as a ranking factor.
- Make background jobs idempotent, bounded, retryable, observable and restart-safe. Deduplicate before expensive enrichment; enforce cost budgets.
- Do not finalize branding or visual styling. Implement accessible interaction contracts and reusable components for the design agent.
- Use deterministic fixtures and mock providers in automated tests. Live integrations must be opt-in and report failures truthfully.
- Document setup, commands, configuration, migrations, backup/restore and operator procedures alongside implementation.
- Never commit credentials, private user data, restricted source text or unlicensed article corpora. Use synthetic or appropriately licensed fixtures.
- Avoid destructive operations, public deployment, paid services or irreversible architecture changes without product-owner authorization.

## Definition of done

For each change: identify requirements covered, add/update tests, execute available checks, document any skipped checks and known limitations, and update operational docs where relevant. Keep the repository runnable; no fake success states, fabricated model metadata or placeholder content masquerading as live news.

For your initial task, follow the first milestone in docs/IMPLEMENTATION.md. If a design or product decision is genuinely blocked, document alternatives and continue with independent work rather than inventing a decision.
