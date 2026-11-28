# ADR 0001: Stack — Vite/React SPA + Python (uv) API and worker + PostgreSQL

Date: 2026-11-28 · Status: accepted (owner) · Supersedes D-006 (Next.js proposal)

**Decision.** Frontend: Vite + React 19 + TypeScript SPA (pnpm), plain CSS with tokens. Backend: one Python 3.14 uv
package `cain` with two processes (FastAPI `cain api`, pipeline `cain worker`). PostgreSQL 18. Docker Compose locally,
Flux on the home k8s cluster in production. The API serves the built SPA, so one image runs everything.

**Why.** Owner asked for a Vite TypeScript frontend with a Go or Python backend and chose Python. Chinese text tooling
the spec needs (feedparser, trafilatura, jieba, pypinyin) is native to Python. An SPA is fine for a personal,
tailnet-only site; public responses are allowlisted projections, so client-side rendering exposes nothing extra (API-01).

**Consequences.** No server-side rendering (SEO not a goal). Types are mirrored in `web/src/api/types.ts` and checked
against the OpenAPI schema.
