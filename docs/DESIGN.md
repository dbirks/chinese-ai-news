# Design-agent handoff

The design agent owns visual identity, typography, colors, layout, component aesthetics, responsive composition and branding. These are functional contracts, not mockups. Read the canonical specification before designing.

## Reader surfaces

Home: ranked articles, trending topics, fresh items, daily Mandarin term, entry to Opinions/Voices and other topic sections. Latest: chronology without hiding worthwhile posts behind ranking. Article: title in English and Chinese where appropriate, original source link, author/date/source type, TL;DR, rights-aware reading modes, annotation interactions, translation and review provenance, corrections and related articles. Other surfaces: opinions, trends, authors, sources, glossary, saved vocabulary, bilingual search and administrative tools.

## Interaction contracts

- In normal reading mode, use sparse, recognizable dotted-underlined triggers for meaningful Chinese terms, cultural references and names of relevant public people/organizations. Do not highlight familiar acronyms such as VRAM simply because they are technical.
- Desktop click and keyboard activation, mobile tap. Hover may preview but cannot be the only interaction. Use appropriate accessible popover/dialog behavior, focus restoration, Escape and outside dismissal; avoid nested interactive controls in text.
- Term context includes Chinese form, pinyin, English meaning, contextual sense, cultural notes when useful, source/example when allowed, and save/remove. Separate author opinion, factual context and generated interpretation.
- People context contains supported public role/affiliation, why relevant, citations and last-checked date. Do not infer identity from a name alone or fabricate biographies.
- Optional Mandarin learning mode increases meaningful vocabulary highlights and can offer an article word list; ordinary mode remains uncluttered. Persist preference and saved words locally for MVP. Provide searchable review with remove and empty states; cross-device syncing later.
- TL;DR above article body, labeled generated summary; distinguish claims and author's opinions from independent findings. Never imply a summary is a full translation.
- Provenance shows exact translator and verifier model identifiers and timestamps, translation version, review status and explicit distinction from fact checking. Handle pending, passed, issues found, failed, human-corrected and superseded states.
- Trend entries link to supporting articles and distinguish emerging versus established topics. Explain freshness and source diversity in plain language.
- Preserve original link and attribution across views. If full republication is not permitted, show permitted summary/link only, with no hidden original/translation payload.

## States and accessibility

Design loading, empty, unavailable, stale, error, rights-limited, unknown affiliation, ambiguous term, annotation failure, correction and review-pending states. Support touch, keyboard, screen readers, visible focus, zoom, readable mixed-script text, reduced motion and narrow screens. Do not rely on color alone for review status.

Use synthetic or licensed content in prototypes. Do not misrepresent mock trend data or verification records as real. Coordinate data contracts with the engineering agent; keep aesthetic decisions separate from editorial and publication safeguards.
