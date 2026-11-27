# Chinese AI News

A self-hostable, English-first window into the Chinese-language technology ecosystem, combining primary-source discovery, AI-assisted translation, independent perspectives, contextual knowledge and Mandarin learning.

**Status: planning / pre-implementation.** This repository currently contains the project requirements and handoff documentation, not a working application.

## Start here

| Document | Purpose |
| --- | --- |
| [Product and engineering specification](chinese-ai-news-product-spec.md) | Canonical requirements baseline, scope, architecture proposals, acceptance tests and unresolved decisions |
| [AGENTS.md](AGENTS.md) | Instructions for coding agents working in this repository |
| [Implementation roadmap](docs/IMPLEMENTATION.md) | Milestones, dependencies, first vertical slice and release gates |
| [Source discovery](docs/SOURCES.md) | Initial source candidates and integration validation procedure |
| [Design handoff](docs/DESIGN.md) | Functional UX contracts; visual design belongs to a separate design agent |
| [Decision log](docs/DECISIONS.md) | Proposed defaults and decisions requiring evidence or owner approval |

## What we are building

- An hourly, continuously curated feed of Chinese-language AI research, software engineering, independent blogs, journalism and substantive opinions.
- Article pages with TL;DR, source attribution, permitted original text/translation, and verifiable model provenance.
- Trending topics grounded in independent coverage, not syndicated article counts.
- Inline explanations of Mandarin terms, cultural references and public figures; optional vocabulary highlighting and a saved glossary.
- A transparent source registry, editorial review and correction workflow, and operational controls.

Our objective is faithful access to diverse arguments, not advocacy for a government, nation or AI company. Translation fidelity is not fact verification. Full republication requires appropriate rights.

## Getting started

Clone the repository:

```sh
git clone https://github.com/dbirks/chinese-ai-news.git
cd chinese-ai-news
```

Read the full specification and AGENTS.md before scaffolding. Begin with the first milestone in docs/IMPLEMENTATION.md. Proposed stack: Next.js/TypeScript, Python worker, PostgreSQL and Docker Compose. Validate this choice before committing to implementation.

No install, build or start command is available yet. The implementing agent must add reproducible local setup instructions, an example environment file with placeholders, migrations, fixtures, and test commands as soon as those components exist. Never commit real credentials.

## Scope

Text-first MVP. Multimedia, broad social scraping, public comments and mandatory accounts are not first-release requirements. A separate design agent owns branding and visual design. Do not treat functional examples as final layouts.

## Project governance

The product specification is the requirements baseline. Supporting documents clarify execution without silently superseding it. Record material deviations and rationale in the decision log. No live source access, licensing permission, model benchmark or deployed application is implied by this documentation.
