// Feed endpoints (contract: docs/ARCHITECTURE.md §8): latest / voices / ranked /
// sources / search / person. Same fixture fallback policy as client.ts: with
// VITE_FIXTURES=1 every call answers from src/api/fixtures; in dev, a 404 or an
// unreachable API also answers from the fixture so the frame stays browsable.
import { useCallback, useEffect, useMemo, useState } from 'react'
import type { PersonHit, PersonPhoto,
  EntityCard,
  GlossaryEntry,
  Mode,
  Page,
  SourceRef,
  StoryCard,
} from './types'
import { ApiError, fixturesEnabled, getJSON } from './client'
import { parseISO } from '../lib/time'
import latestJson from './fixtures/latest.json'
import voicesJson from './fixtures/voices.json'
import sourcesJson from './fixtures/sources.json'
import searchJson from './fixtures/search.json'
import personJson from './fixtures/person.json'

// --- contract types not yet mirrored in types.ts (kept local so types.ts stays generated) ---

export interface FeedFilters {
  cursor?: string | null
  form?: string | null
  topic?: string | null
  source?: string | null
  section?: string | null
}

export interface SourceInfo extends SourceRef {
  topics: string[]
  rights_mode: string
  region: string | null
  affiliation: string | null
  last_success_at: string | null
  status: string // active | paused | error
}

export interface SourcesResponse {
  sources: SourceInfo[]
  methodology_md: string
}

export interface SearchHit extends StoryCard {
  snippet: string
}

export interface SearchResponse extends Page<SearchHit> {
  glossary: GlossaryEntry[]
  /** D-033: the entry the query names exactly (not repeated in `glossary`), people by name, total story hits. */
  exact?: GlossaryEntry | null
  people?: PersonHit[]
  story_count?: number
}

export interface PersonProfile extends EntityCard {
  articles: StoryCard[]
  photo?: PersonPhoto | null
}

// --- fixture fallback ----------------------------------------------------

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

const ANCHOR = '2026-11-28T20:45:00Z' // generated_at of the sample fixtures

function fresh<T>(fixture: unknown): T {
  const created = parseISO(ANCHOR)
  const delta = created ? Date.now() - created.getTime() : 0
  return (delta ? shiftTree(fixture, delta) : fixture) as T
}

function withFixture<T, A extends unknown[] = []>(
  path: string | ((...args: A) => string), fixture: () => T, on404?: (...args: A) => T | null,
): (...args: A) => Promise<T> {
  const loader = async (...args: A): Promise<T> => {
    if (fixturesEnabled()) {
      if (on404) {
        const idAware = on404(...args)
        if (idAware === null) return null as T
      }
      return fixture()
    }
    const url = typeof path === 'string' ? path : path(...args)
    try {
      return await getJSON<T>(url)
    } catch (err) {
      const missing = err instanceof ApiError && err.status === 404
      if (missing && on404) {
        const fallback = on404(...args)
        if (fallback !== null) return fallback as T
        throw err
      }
      if (import.meta.env.DEV && (!(err instanceof ApiError) || missing || err.status === 502 || err.status === 504)) {
        if (missing && on404) {
          const devFallback = on404(...args)
          if (devFallback === null) return null as T
        }
        return fixture()
      }
      throw err
    }
  }
  return loader
}

// --- endpoints ------------------------------------------------------------

export const getLatest = withFixture<Page<StoryCard>, [FeedFilters?]>(
  (args) => `/api/latest${querySuffix(args)}`, () => fresh(latestJson),
)

export const getVoices = withFixture<Page<StoryCard>, [FeedFilters?]>(
  (args) => `/api/voices${querySuffix(args)}`, () => fresh(voicesJson),
)

export const getRanked = withFixture<Page<StoryCard>, [FeedFilters?]>(
  (args) => `/api/ranked${querySuffix(args)}`, () => fresh(latestJson),
)

function querySuffix(f: FeedFilters | undefined): string {
  if (!f) return ''
  const p = new URLSearchParams()
  for (const k of ['cursor', 'form', 'topic', 'source', 'section'] as const) {
    const v = f[k]
    if (v) p.set(k, v)
  }
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const getSources = withFixture<SourcesResponse>(
  '/api/sources', () => fresh(sourcesJson),
)

const searchFixture = (): SearchResponse => fresh<SearchResponse>(searchJson)

/** Search hits over titles/summaries/names/terms; empty q short-circuits like the API. */
export function search(q: string, cursor?: string | null): Promise<SearchResponse> {
  const query = q.trim()
  if (!query) return Promise.resolve({ items: [], next_cursor: null, glossary: [] })
  const run = withFixture<SearchResponse>(
    `/api/search?q=${encodeURIComponent(query)}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`,
    searchFixture,
  )
  // The fixture answers every query with the same sample hits; filter locally so
  // fixture mode behaves like a search instead of a fixed list.
  return fixturesEnabled()
    ? Promise.resolve(matchFixtureQuery(searchFixture(), query))
    : run().then(matchFixtureQuery)
}

function matchFixtureQuery(res: SearchResponse, query = ''): SearchResponse {
  if (!fixturesEnabled()) return res
  const q = query.toLowerCase()
  if (!q) return res
  const match = (s: SearchHit) =>
    [s.title_en, s.title_zh ?? '', s.teaser.join(' '), s.snippet].join(' ').toLowerCase().includes(q)
  return { ...res, items: res.items.filter(match) }
}

/** Person profile; resolves null for a 404 (no profile exists), throws on other failures. */
export const getPerson = withFixture<PersonProfile | null, [string]>(
  (entityId) => `/api/people/${encodeURIComponent(entityId)}`,
  () => fresh<PersonProfile>(personJson),
  (entityId) => (entityId === 'sample-person-1' ? fresh<PersonProfile>(personJson) : null),
)

// --- cursor-paged feed state ---------------------------------------------

export type FeedStatus = 'loading' | 'ready' | 'error'

/**
 * Cursor pagination keyed on the filter query string (`fetchPage(cursor)` must
 * close over it). Changing `key` resets to the first page and skeleton;
 * `loadMore()` appends the next cursor page. Retry re-runs the current key.
 */
export function useFeed<P extends { items: StoryCard[]; next_cursor: string | null } = Page<StoryCard>>(
  fetchPage: (cursor: string | null) => Promise<P>,
  key: string,
) {
  const [feed, setFeed] = useState<{ key: string; pages: P[]; status: FeedStatus } | null>(null)
  const [nonce, setNonce] = useState(0)

  // First page for this filter key (retry re-runs it via `nonce`). `fetchPage`
  // closes over the current params and `key` changes whenever they do.
  useEffect(() => {
    let alive = true
    fetchPage(null)
      .then((page) => { if (alive) setFeed({ key, pages: [page], status: 'ready' }) })
      .catch(() => {
        if (alive) setFeed((f) => ({ key, pages: f?.key === key ? f.pages : [], status: 'error' }))
      })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, nonce])

  const loadMore = useCallback(() => {
    if (!feed || feed.key !== key || feed.status !== 'ready') return
    const cursor = feed.pages[feed.pages.length - 1]?.next_cursor
    if (!cursor) return
    const base = feed
    setFeed({ key, pages: [...base.pages], status: 'loading' })
    fetchPage(cursor)
      .then((page) => {
        // Drop the response if a filter change or retry replaced this fetch.
        setFeed((f) => (f && f.key === key && f.status === 'loading'
          ? { key, pages: [...base.pages, page], status: 'ready' } : f))
      })
      .catch(() => {
        setFeed((f) => (f && f.key === key && f.status === 'loading'
          ? { key, pages: base.pages, status: 'error' } : f))
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [feed, key])

  const retry = useCallback(() => setNonce((n) => n + 1), [])

  // A feed left from another key is stale: show the skeleton, not its pages.
  const settled = feed !== null && feed.key === key && feed.status !== 'error' ? feed : null
  const errored = feed !== null && feed.key === key && feed.status === 'error'
  const items = useMemo(() => settled?.pages.flatMap((pg) => pg.items) ?? [], [settled])
  const cursor = settled?.pages[settled.pages.length - 1]?.next_cursor ?? null
  const loading = settled === null && !errored

  return { items, cursor, settled, loading, error: errored, loadMore, retry }
}

/** Build a feed fetcher from the URL params (contract §8 filter names). */
export function feedParams(searchParams: URLSearchParams): Pick<FeedFilters, 'form' | 'topic' | 'source' | 'section'> {
  return {
    form: searchParams.get('form'),
    topic: searchParams.get('topic'),
    source: searchParams.get('source'),
    section: searchParams.get('section'),
  }
}

export function filterQuery(searchParams: URLSearchParams): string {
  const p = feedParams(searchParams)
  return ['form', 'topic', 'source', 'section'].map((k) => `${k}=${p[k as keyof typeof p] ?? ''}`).join('&')
}

/** True when any feed filter is set in the URL. */
export function hasActiveFilters(searchParams: URLSearchParams): boolean {
  return Object.values(feedParams(searchParams)).some((v) => v !== null && v !== undefined && v !== '')
}

// --- shared display vocabularies ------------------------------------------

export const SECTION_ORDER = ['models_research', 'voices', 'open_source', 'industry_society'] as const
export const SECTION_NAMES: Record<string, string> = {
  models_research: 'Models & Research',
  voices: 'Voices',
  open_source: 'Open Source & Engineering',
  industry_society: 'Industry & Society',
}

export const FORM_OPTIONS: { value: string; label: string }[] = [
  { value: 'opinion', label: 'Opinion' },
  { value: 'interview', label: 'Interview' },
  { value: 'news', label: 'News' },
  { value: 'research', label: 'Research' },
  { value: 'engineering_blog', label: 'Engineering blog' },
  { value: 'tutorial', label: 'Tutorial' },
  { value: 'announcement', label: 'Announcement' },
  { value: 'community', label: 'Community' },
]

export function formLabel(form: string): string {
  return FORM_OPTIONS.find((f) => f.value === form)?.label ?? form.replace(/_/g, ' ')
}

export const MODE_LABELS: Record<Mode, string> = {
  link_only: 'link only',
  summary_only: 'summary',
  excerpt: 'excerpt',
  full: 'full translation',
}

export const RIGHTS_MODE_WORDS: Record<string, string> = {
  link_only: 'links only',
  summary_only: 'summaries and links',
  excerpt: 'excerpts',
  full: 'full translations',
}

export function rightsModeWords(mode: string): string {
  return RIGHTS_MODE_WORDS[mode] ?? mode.replace(/_/g, ' ')
}
