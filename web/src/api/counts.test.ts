// GET /api/latest/counts client + the fixture fallback that computes the same totals from
// the sample feed (no hard-coded numbers anywhere).
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Page, StoryCard } from './types'
import { countsFromStories, getFeedCounts, latestCountsFixture } from './counts'
import latestJson from './fixtures/latest.json'

const DAY = 86_400_000

function story(id: string, over: Partial<StoryCard> = {}): StoryCard {
  return {
    id,
    title_en: `Sample story ${id}`,
    title_zh: null,
    source: { id: 'example-lab', name: 'Example Lab Blog', name_zh: null, source_type: 'blog', homepage: 'https://example.org' },
    author: null,
    forms: ['news'],
    section: 'models_research',
    topics: [],
    published_at: new Date().toISOString(),
    discovered_at: new Date().toISOString(),
    is_archival: false,
    teaser: [],
    mode: 'full',
    original_url: 'https://example.org/sample',
    why_selected: null,
    score: null,
    dither_seed: 1,
    ...over,
  }
}

describe('countsFromStories', () => {
  it('totals the last seven days by section and form', () => {
    const now = Date.now()
    const counts = countsFromStories([
      story('a', { section: 'voices', forms: ['opinion', 'essay'], published_at: new Date(now - DAY).toISOString() }),
      story('b', { section: 'voices', forms: ['news'], published_at: new Date(now - 3 * DAY).toISOString() }),
      story('c', { section: 'open_source', forms: ['release'], published_at: new Date(now - 9 * DAY).toISOString() }),
      story('d', { section: null, published_at: null, discovered_at: new Date(now - 2 * DAY).toISOString() }),
      story('e', { section: 'industry_society', published_at: null, discovered_at: undefined }),
    ], now)
    // d has no section (counted in the total only); e has no time at all (dropped)
    expect(counts).toEqual({
      week_total: 3,
      by_section: { voices: 2 },
      by_form: { opinion: 1, essay: 1, news: 2 },
    })
  })

  it('counts a story without a publish time by when it was found, and drops anything outside the window', () => {
    const now = Date.now()
    const counts = countsFromStories([
      story('found', { published_at: null, discovered_at: new Date(now - 6 * DAY).toISOString() }),
      story('old', { published_at: new Date(now - 7.5 * DAY).toISOString() }),
    ], now)
    expect(counts.week_total).toBe(1)
    expect(counts.by_section).toEqual({ models_research: 1 })
  })
})

describe('latestCountsFixture', () => {
  it('computes the sample totals from the sample feed itself', () => {
    const items = (latestJson as unknown as Page<StoryCard>).items
    const counts = latestCountsFixture(items)
    const expected = items.reduce((n, s) => n + ((s.published_at ?? s.discovered_at) ? 1 : 0), 0)
    expect(counts.week_total).toBe(expected)
    // Voices: the two sample voices stories in the fixture
    expect(counts.by_section.voices).toBe(items.filter((s) => s.section === 'voices').length)
    expect(counts.by_form.opinion).toBeGreaterThanOrEqual(1)
  })
})

describe('getFeedCounts', () => {
  afterEach(() => vi.unstubAllEnvs())

  it('answers from the fixture in fixture mode', async () => {
    vi.stubEnv('VITE_FIXTURES', '1')
    await expect(getFeedCounts()).resolves.toEqual(latestCountsFixture())
  })
})
