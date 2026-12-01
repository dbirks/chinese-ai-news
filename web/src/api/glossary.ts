// Glossary + trends endpoints (contract: docs/ARCHITECTURE.md §8): standalone glossary search,
// one entry with its related articles, the featured word and the trend block.
// Fixture-fallback policy is identical to client.ts / articles.ts / feeds.ts: with VITE_FIXTURES=1
// every call answers from src/api/fixtures; in dev a missing/5xx API also answers from the fixture
// so the frame stays browsable. A 404 for one glossary id is NOT swallowed: the saved list has to
// be able to say "no longer in the glossary" honestly (SAVE-05).
import type { GlossaryCharacters, GlossaryEntry, Page, StoryCard, TrendBlock } from './types'
import { ApiError, fixturesEnabled, getJSON } from './client'
import { parseISO } from '../lib/time'
import glossaryJson from './fixtures/glossary.json'
import entryJson from './fixtures/entry.json'
import trendsJson from './fixtures/trends.json'

// The featured-word endpoint already lives in client.ts (the masthead uses it); re-exported here so
// pages can import everything vocabulary-related from one module.
export { getFeaturedWord } from './client'

/** §8 GlossaryEntry + the `related_articles` the `/api/glossary/{id}` projection adds. */
export interface GlossaryEntryDetail extends GlossaryEntry {
  related_articles: StoryCard[]
  /** D-033 */
  related_terms?: GlossaryEntry[]
  characters?: GlossaryCharacters | null
}

export interface GlossaryParams {
  q?: string | null
  category?: string | null
  cursor?: string | null
}

/** `GET /api/glossary` page; D-033 adds an optional `total` for the "{n} terms" band count. */
export interface GlossaryPageResult extends Page<GlossaryEntry> {
  /** Entries in this view, when the API reports one (never invented on the client). */
  total?: number | null
}

/**
 * D-033 reader-facing categories (one-off recategorisation; entries keep working with a legacy
 * value until it lands). Chips offer All + these four; any other stored value stays browsable
 * through the `category` param but is not offered as a chip.
 */
export const GLOSSARY_CATEGORIES: { value: string; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'technical', label: 'Technical' },
  { value: 'industry', label: 'Industry' },
  { value: 'policy', label: 'Policy' },
  { value: 'culture', label: 'Culture' },
]

const CATEGORY_LABELS: Record<string, string> = {
  technical: 'Technical',
  industry: 'Industry',
  policy: 'Policy',
  culture: 'Culture',
  // legacy values (kept until the one-off recategorisation reaches every entry)
  vocab: 'Vocabulary',
  cultural: 'Cultural',
  idiom: 'Idioms',
  technology: 'Technology',
  infrastructure: 'Infrastructure',
  business: 'Business',
  language: 'Language',
  industry_slang: 'Industry slang',
}

export function categoryLabel(category: string): string {
  if (!category) return 'Uncategorised'
  const known = CATEGORY_LABELS[category]
  if (known) return known
  const words = category.replace(/[_-]+/g, ' ').trim()
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : 'Uncategorised'
}

/**
 * D-033 swatch per category: the four section colours; a legacy value shows a neutral muted dot
 * (it is humanised in the label but has no colour of its own).
 */
const CATEGORY_SWATCHES: Record<string, string> = {
  technical: 'var(--sec-models_research)',
  industry: 'var(--sec-industry_society)',
  policy: 'var(--accent)',
  culture: 'var(--sec-open_source)',
}

export function categorySwatch(category: string): string {
  return CATEGORY_SWATCHES[category] ?? 'var(--muted)'
}

/** Why an example is not an article quote (VOC-02). Unknown kinds stay plain rather than guessing. */
const EXAMPLE_KIND_LABELS: Record<string, string> = {
  generated_example: 'Example (generated)',
  constructed: 'Example (generated)',
  sourced_quote: 'Quoted from source',
  quotation: 'Quoted from source',
  dictionary: 'Dictionary gloss',
}

export function exampleKindLabel(kind: string | null): string {
  if (!kind) return 'Example (generated)'
  return EXAMPLE_KIND_LABELS[kind] ?? kind.replace(/[_-]+/g, ' ')
}

/**
 * Tone-insensitive key for pinyin search (VOC-03): `nǚ`, `nu:3` and `nv` all collapse to `nu`.
 * The server does the same thing with `cain.glossary.pinyin.plain`; this copy only filters fixtures.
 */
export function plainPinyin(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '') // combining tone/diacritic marks
    .toLowerCase()
    .replace(/[^a-z0-9\u4e00-\u9fff]/g, '') // keep latin letters, digits and hanzi
    .replace(/v/g, 'u') // "nv" is the ASCII spelling of nǚ
}

function matchesQuery(entry: GlossaryEntry, query: string): boolean {
  const needle = query.trim()
  if (!needle) return true
  const lower = needle.toLowerCase()
  const forms = [entry.simplified, entry.traditional ?? '', entry.id].filter((s) => s !== '')
  if (forms.some((form) => form.toLowerCase().includes(lower))) return true
  if (entry.senses.some((sense) => sense.english.toLowerCase().includes(lower))) return true
  const plainNeedle = plainPinyin(needle)
  if (plainNeedle && plainPinyin(entry.pinyin).startsWith(plainNeedle)) return true
  return plainNeedle.length > 1 && entry.senses.some((s) => plainPinyin(s.english).includes(plainNeedle))
}

// --- fixture fallback (same policy as client.ts) ----------------------------------------------

const TIME_KEYS = /(_at|_day)$/
const ANCHOR = '2026-11-28T20:45:00Z' // generated_at of the shared sample fixtures
const FIXTURE_PAGE_SIZE = 6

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

function fresh<T>(fixture: unknown): T {
  const created = parseISO(ANCHOR)
  const delta = created ? Date.now() - created.getTime() : 0
  return (delta ? shiftTree(fixture, delta) : fixture) as T
}

function devFallback(err: unknown): boolean {
  if (!import.meta.env.DEV) return false
  if (!(err instanceof ApiError)) return true
  return err.status === 404 || err.status === 502 || err.status === 504
}

/** The raw fixture list (no filtering); fixture paging walks it in order with numeric cursors. */
function fixtureEntries(): GlossaryEntry[] {
  return fresh<GlossaryEntry[]>((glossaryJson as { items: GlossaryEntry[] }).items)
}

/** The one fully featured sample entry (with related articles) from entry.json. */
function fixtureEntry(id: string): GlossaryEntryDetail {
  const detail = fresh<GlossaryEntryDetail>(entryJson)
  if (detail.id === id) return detail
  const found = fixtureEntries().find((entry) => entry.id === id)
  if (found) return { ...found, related_articles: [] }
  throw new ApiError(404, { code: 'not_found', message: `No glossary entry "${id}" in the sample data.` })
}

function fixtureGlossary(params: GlossaryParams): GlossaryPageResult {
  const q = (params.q ?? '').trim()
  const category = (params.category ?? '').trim()
  const all = fixtureEntries().filter(
    (entry) => matchesQuery(entry, q) && (!category || entry.category === category),
  )
  const offset = Number(params.cursor)
  const from = Number.isFinite(offset) && offset > 0 ? Math.floor(offset) : 0
  const items = all.slice(from, from + FIXTURE_PAGE_SIZE)
  const next = from + items.length < all.length ? String(from + items.length) : null
  return { items, next_cursor: next, total: all.length }
}

// --- endpoints -------------------------------------------------------------------------------

function querySuffix(params: GlossaryParams): string {
  const p = new URLSearchParams()
  const q = (params.q ?? '').trim()
  const category = (params.category ?? '').trim()
  if (q) p.set('q', q)
  if (category) p.set('category', category)
  if (params.cursor) p.set('cursor', params.cursor)
  const s = p.toString()
  return s ? `?${s}` : ''
}

/** `GET /api/glossary?q&category&cursor` → Page<GlossaryEntry> (VOC-03). */
export async function getGlossary(params: GlossaryParams = {}): Promise<GlossaryPageResult> {
  if (fixturesEnabled()) return Promise.resolve(fixtureGlossary(params))
  try {
    return await getJSON<GlossaryPageResult>(`/api/glossary${querySuffix(params)}`)
  } catch (err) {
    if (devFallback(err)) return fixtureGlossary(params)
    throw err
  }
}

/**
 * `GET /api/glossary/{id}`: one entry plus `related_articles`. The server follows `redirect_to`,
 * so a merged/retired id answers with the entry it points at; an unknown id rejects with ApiError 404.
 */
export async function getEntry(id: string): Promise<GlossaryEntryDetail> {
  if (!id) throw new ApiError(404, { code: 'not_found', message: 'No glossary entry requested.' })
  if (fixturesEnabled()) return Promise.resolve(fixtureEntry(id))
  try {
    const detail = await getJSON<GlossaryEntryDetail>(`/api/glossary/${encodeURIComponent(id)}`)
    return detail
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) throw err
    if (devFallback(err)) return fixtureEntry(id)
    throw err
  }
}

/** `GET /api/trends?window=<hours>` → TrendBlock (TREND-01/07). Window is clamped like the API (1..720h). */
export async function getTrends(windowHours: number): Promise<TrendBlock> {
  const hours = Math.min(720, Math.max(1, Math.round(Number.isFinite(windowHours) ? windowHours : 72)))
  if (fixturesEnabled()) {
    const block = fresh<TrendBlock>(trendsJson)
    return Promise.resolve({ ...block, window_hours: hours })
  }
  try {
    return await getJSON<TrendBlock>(`/api/trends?window=${hours}`)
  } catch (err) {
    if (devFallback(err)) {
      const block = fresh<TrendBlock>(trendsJson)
      return Promise.resolve({ ...block, window_hours: hours })
    }
    throw err
  }
}
