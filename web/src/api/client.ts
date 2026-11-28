// Typed API client (contract: docs/ARCHITECTURE.md §8/§9).
// Dev fallback: with VITE_FIXTURES=1 every call answers from src/api/fixtures; otherwise a
// 404 / unreachable API in dev also answers from the fixture so the frame stays browsable.
import type { FeaturedWord, HomeResponse } from './types'
import homeFixtureJson from './fixtures/home.json'
import { parseISO } from '../lib/time'

export class ApiError extends Error {
  readonly status: number
  readonly body: unknown

  constructor(status: number, body: unknown, message?: string) {
    super(message ?? `Request failed with status ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

export function fixturesEnabled(): boolean {
  return import.meta.env.VITE_FIXTURES === '1'
}

/** GET `path` and parse JSON; non-2xx becomes an ApiError carrying status + parsed body. */
export async function getJSON<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { ...init, headers: { accept: 'application/json', ...init?.headers } })
  const text = await res.text()
  if (!res.ok) {
    let body: unknown = text
    try {
      body = JSON.parse(text)
    } catch {
      /* keep the raw text when the body isn't JSON */
    }
    throw new ApiError(res.status, body)
  }
  return JSON.parse(text) as T
}

// --- fixtures -------------------------------------------------------------

const TIME_KEYS = /(_at|_day)$/

function shiftStamp(value: string, deltaMs: number): string {
  const d = parseISO(value)
  if (!d) return value
  const shifted = new Date(d.getTime() + deltaMs)
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? shifted.toISOString().slice(0, 10) : shifted.toISOString()
}

/** Copy the fixture with every timestamp moved so the sample ages still read as "today". */
function shiftTree(value: unknown, deltaMs: number): unknown {
  if (Array.isArray(value)) return value.map((v) => shiftTree(v, deltaMs))
  if (value && typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const [key, v] of Object.entries(value as Record<string, unknown>)) {
      out[key] = typeof v === 'string' && (TIME_KEYS.test(key) || key === 'day')
        ? shiftStamp(v, deltaMs)
        : shiftTree(v, deltaMs)
    }
    return out
  }
  return value
}

let cachedFixture: HomeResponse | null = null

export function homeFixture(): HomeResponse {
  if (!cachedFixture) {
    const base = homeFixtureJson as HomeResponse
    const created = parseISO(base.generated_at)
    const delta = created ? Date.now() - created.getTime() : 0
    cachedFixture = delta ? (shiftTree(base, delta) as HomeResponse) : base
  }
  return cachedFixture
}

async function loadWithFixture<T>(path: string, fixture: () => T): Promise<T> {
  if (fixturesEnabled()) return fixture()
  try {
    return await getJSON<T>(path)
  } catch (err) {
    const missing = err instanceof ApiError && (err.status === 404 || err.status === 502 || err.status === 504)
    if (import.meta.env.DEV && (!(err instanceof ApiError) || missing)) return fixture()
    throw err
  }
}

// --- endpoints ------------------------------------------------------------

export function getHome(): Promise<HomeResponse> {
  return loadWithFixture('/api/home', homeFixture)
}

/** Word of the day; null when the API has none (404) and we're not in fixture mode. */
export async function getFeaturedWord(): Promise<FeaturedWord | null> {
  if (fixturesEnabled()) return homeFixture().featured_word
  try {
    return await getJSON<FeaturedWord>('/api/featured-word')
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null
    if (import.meta.env.DEV) return homeFixture().featured_word
    throw err
  }
}
