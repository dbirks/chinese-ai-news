# ADR 0005: Publish only complete, fully translated and reviewed articles (owner decision)

Date: 2026-11-28 · Status: accepted (owner) · Supersedes ADR 0004 · Amended 2026-12-02 (public site)

**Decision.** An article appears on the site only after all of these are true for its current revision:
- the full text is translated, segment by segment;
- the translation is reviewed by the independent second model and passes (minor findings allowed per config);
- the summary is generated and passes its own independent review.

Link-only and summary-only cards are no longer published. Live sources move to `rights_mode: full` with
`rights_basis: owner_accepted` (renamed from `owner_private_tailnet` on 2026-12-02).

**Why.** The owner wants every item readable in full English, with a summary, and nothing half-processed on the page.

**Rights note.** The site was first private; it is now public at chinese-ai.news. On 2026-12-02 the owner reviewed
each source's terms for the public site and decided: full translations only, no summary/link fallback. A source whose
terms forbid republication or derivative works (all-rights-reserved "no reprint" notices, CC BY-NC-ND) is not used —
kexuefm, qbitai, ruanyifeng, sspai, diygod, ithome_tw and techorange_tw were lowered to `link_only`, disabled, and their
published stories withdrawn. Every article links back prominently to its original source. A source that asks for
removal is taken down the same way (RUNBOOK "Takedown").

**Consequences.** Throughput drops a lot. Each article now needs translation (chunked) plus a review on top of
screening and the summary, at 1 flash + 1 inkling call at a time. Items in progress are not visible (held, not published).
Public model names are shown as friendly names ("Qwen 3.8 Flash Next", "Inkling 2 Mini"); exact model ids remain stored
and visible in admin (PROV-01 data is unchanged; PROV-02 display is simplified by owner decision). The reader correction
form is removed from article pages by owner decision; the API endpoint and admin queue remain (ADM-03 renegotiated).
