# Decision log

Status values: proposed, accepted, superseded, blocked. User-stated requirements take precedence; this file records implementation choices rather than retroactively claiming approval.

| ID | Status | Decision / rationale |
| --- | --- | --- |
| D-001 | accepted | Text-first Chinese-language AI/tech discovery; multimedia deferred. |
| D-002 | accepted | Faithful original arguments and diverse opinions; no ideological agreement criterion. |
| D-003 | accepted | Contextual term/name triggers, optional Mandarin highlights, saved vocabulary. |
| D-004 | accepted | TL;DR for readers and trending inputs; translation and verification model/timestamps visible. |
| D-005 | accepted | Continuous curation with periodic polling; visual design owned by separate agent. |
| D-006 | superseded | Replaced by ADR 0001 (Vite/React SPA + Python uv API/worker + PostgreSQL), owner decision 2026-11-28. |
| D-007 | proposed | Anonymous reading, browser-local saved vocabulary; sync and accounts later. |
| D-008 | proposed | Hourly high-priority polling/trend refresh, daily featured term, 20–30 initial candidates. |
| D-009 | proposed | Independent configurable model roles, evaluate fidelity and costs before selecting providers. |
| D-010 | proposed | Rights-aware summary/link default; full bilingual publication only where appropriately authorized. |
| D-011 | proposed | Automated low-risk curation with human override and quarantine of problematic outputs. |
| D-012 | accepted | Private repo on main; deployed tailnet-only on the owner's home k8s (Flux) — owner decision 2026-11-28. |
| D-013 | accepted | Queue in Postgres with resource buckets (ADR 0002). |
| D-014 | accepted | Models: Collective flash-next + inkling-2-mini only; author/reviewer split (ADR 0003). |
| D-016 | accepted | Typography: Source Serif 4 + IBM Plex Sans/Mono only; font switcher removed (owner, 2026-11-28). |
| D-015 | accepted | Live sources summary/link-only by default (ADR 0004). |

## Open decisions

- Final brand and domain; visual design agent deliverables.
- Actual source integrations, publishing rights, data retention and removal procedure.
- Model provider and exact model versions per role, translation evaluation corpus and acceptable error thresholds.
- Monthly budget, processing volume, deployment host and operational service targets.
- Ranking/trending weights and evaluation process; source mix and review frequency.
- Whether private reader-only translation is offered and what rights/security constraints apply.
- Whether or when to introduce authentication, cross-device vocabulary, public comments or multimedia.

For each new decision record date, owner, status, options, rationale, consequences, affected requirement IDs and evidence. Do not silently reinterpret the requirements. No current source validation, license audit, model evaluation or infrastructure deployment has occurred during documentation initialization.
