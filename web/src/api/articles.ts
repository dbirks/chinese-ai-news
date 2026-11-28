// Article endpoints (contract: docs/ARCHITECTURE.md §8): one published article + reader correction reports.
// Same fixture-fallback policy as client.ts getHome(): with VITE_FIXTURES=1 every call answers from
// src/api/fixtures; in dev a missing/5xx API also answers from the fixture so the frame stays browsable.
// A withdrawn article (410) always surfaces — the page has to say so honestly (UX-04, ADM-04).
import type { ArticleView } from './types'
import { ApiError, fixturesEnabled, getJSON } from './client'
import { parseISO } from '../lib/time'
import articleJson from './fixtures/article.json'

// --- correction contract (server schemas.CorrectionIn / CorrectionReceipt) -----------------

export type CorrectionTarget = 'article' | 'term' | 'trend' | 'source'

export interface CorrectionIn {
  target_type: CorrectionTarget
  target_id: string
  target_version?: string | null
  segment_id?: string | null
  category: CorrectionCategory
  message: string
  contact?: string | null
}

/** Categories the public API accepts (schemas.CorrectionIn.category pattern, ADM-03). */
export const CORRECTION_CATEGORIES = [
  'mistranslation',
  'wrong_name',
  'missing_context',
  'misleading_summary',
  'wrong_trend',
  'rights_concern',
  'source_unavailable',
  'other',
] as const

export type CorrectionCategory = (typeof CORRECTION_CATEGORIES)[number]

export const CORRECTION_CATEGORY_LABELS: Record<CorrectionCategory, string> = {
  mistranslation: 'Mistranslation',
  wrong_name: 'Wrong name or affiliation',
  missing_context: 'Missing context',
  misleading_summary: 'Misleading summary',
  wrong_trend: 'Wrong trend grouping',
  rights_concern: 'Rights concern',
  source_unavailable: 'Source unavailable',
  other: 'Something else',
}

export interface CorrectionReceipt {
  id: string
  status: string
}

// --- fixture fallback (same policy as client.ts) -------------------------------------------

const TIME_KEYS = /(_at|_day)$/

function shiftStamp(value: string, deltaMs: number): string {
  const d = parseISO(value)
  if (!d) return value
  const shifted = new Date(d.getTime() + deltaMs)
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? shifted.toISOString().slice(0, 10) : shifted.toISOString()
}

/** Copy a fixture with every timestamp moved so sample ages still read as "today". */
function shiftTree(value: unknown, deltaMs: number): unknown {
  if (Array.isArray(value)) return value.map((v) => shiftTree(v, deltaMs))
  if (value && typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const [key, v] of Object.entries(value as Record<string, unknown>)) {
      out[key] = typeof v === 'string' && TIME_KEYS.test(key) ? shiftStamp(v, deltaMs) : shiftTree(v, deltaMs)
    }
    return out
  }
  return value
}

let cachedFixture: ArticleView | null = null

/** The sample article from src/api/fixtures/article.json with timestamps rebased to now. */
export function articleFixture(): ArticleView {
  if (!cachedFixture) {
    const base = articleJson as unknown as ArticleView
    const created = parseISO(base.discovered_at)
    const delta = created ? Date.now() - created.getTime() : 0
    cachedFixture = delta ? (shiftTree(base, delta) as ArticleView) : base
  }
  return cachedFixture
}

async function loadWithFixture<T>(path: string, fixture: () => T, surfacing?: (err: unknown) => boolean): Promise<T> {
  if (fixturesEnabled()) return fixture()
  try {
    return await getJSON<T>(path)
  } catch (err) {
    if (surfacing?.(err)) throw err
    const missing = err instanceof ApiError && (err.status === 404 || err.status === 502 || err.status === 504)
    if (import.meta.env.DEV && (!(err instanceof ApiError) || missing)) return fixture()
    throw err
  }
}

// --- endpoints ----------------------------------------------------------------------------

/**
 * `GET /api/articles/{id}`. Rejects with `ApiError` 404 (never published / unknown id) or
 * 410 (withdrawn, body `{withdrawn:true, reason}`) so the page can state those plainly.
 */
export function getArticle(id: string): Promise<ArticleView> {
  const withdrawn = (err: unknown) => err instanceof ApiError && err.status === 410
  return loadWithFixture<ArticleView>(`/api/articles/${encodeURIComponent(id)}`, articleFixture, withdrawn)
}

/**
 * `POST /api/corrections` → 202 receipt. Non-2xx surfaces as `ApiError` (429 = rate limited,
 * 422 = validation) so the form can show the right message.
 */
export function postCorrection(body: CorrectionIn): Promise<CorrectionReceipt> {
  if (fixturesEnabled()) return Promise.resolve({ id: 'cor-sample-received', status: 'received' })
  return getJSON<CorrectionReceipt>('/api/corrections', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })
}

/** Best human-readable message out of an ApiError body (FastAPI shapes vary). */
export function errorText(err: unknown): string | null {
  if (!(err instanceof ApiError)) return err instanceof Error ? err.message : null
  const body = err.body as { detail?: unknown } | unknown
  const detail = body && typeof body === 'object' ? (body as { detail?: unknown }).detail : undefined
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail === 'object' && 'message' in detail) {
    const message = (detail as { message?: unknown }).message
    if (typeof message === 'string' && message) return message
  }
  if (Array.isArray(detail)) {
    const first = detail[0] as { loc?: unknown[]; msg?: unknown } | undefined
    const field = Array.isArray(first?.loc) ? String(first!.loc!.at(-1)) : null
    const msg = typeof first?.msg === 'string' ? first.msg : null
    if (msg) return field ? `${field}: ${msg}` : msg
  }
  return err.message
}
