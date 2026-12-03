// /latest (D-033): black band with the week total, sidebar section toggles (dither + strike, `?hide=`),
// form chips (`?form=`), the list grouped by local day, cursor paging and the honest empty/error states.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { FeedCounts, Page, StoryCard } from '../api/types'
import { ApiError } from '../api/client'
import {
  LatestPage,
  dayLabel,
  groupByDay,
  hiddenSections,
  storyForm,
} from './LatestPage'

// Keep the real useFeed; mock only the network-shaped fetchers.
const api = vi.hoisted(() => ({ getLatest: vi.fn(), getFeedCounts: vi.fn() }))
vi.mock('../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/feeds')>()),
  ...api,
}))
vi.mock('../api/counts', () => ({ getFeedCounts: api.getFeedCounts }))

/** Local timestamp `daysAgo` days back, at HH:MM. */
function at(daysAgo: number, h: number, m = 0): string {
  const d = new Date()
  d.setDate(d.getDate() - daysAgo)
  d.setHours(h, m, 0, 0)
  return d.toISOString()
}

function story(id: string, over: Partial<StoryCard> = {}): StoryCard {
  return {
    id,
    title_en: `Sample story ${id}`,
    title_zh: null,
    source: { id: 'example-lab', name: 'Example Lab Blog', name_zh: null, source_type: 'blog', homepage: 'https://example.org' },
    author: 'Sample Author',
    forms: ['news'],
    section: 'models_research',
    topics: [],
    published_at: at(0, 17, 45),
    discovered_at: at(0, 18),
    is_archival: false,
    teaser: ['First sample bullet.'],
    mode: 'full',
    original_url: 'https://example.org/sample',
    why_selected: null,
    score: null,
    dither_seed: 1,
    ...over,
  }
}

const page = (items: StoryCard[], next_cursor: string | null = null): Page<StoryCard> => ({ items, next_cursor })

const stories = [
  story('a', { forms: ['news'], section: 'models_research', published_at: at(0, 20, 10), teaser: ['Models bullet.'] }),
  story('b', { forms: ['opinion'], section: 'voices', published_at: at(0, 20, 2), title_en: 'Sample column', teaser: ['Column bullet.'] }),
  story('c', { forms: ['news'], section: 'industry_society', published_at: at(1, 14, 2), title_en: 'Sample voucher story' }),
  story('d', { forms: ['release'], section: 'open_source', published_at: null, discovered_at: at(1, 9) }),
]

const counts: FeedCounts = {
  week_total: 16,
  by_section: { models_research: 3, voices: 5, open_source: 3, industry_society: 5 },
  by_form: { news: 7, opinion: 3 },
}

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{`${loc.pathname}${loc.search}`}</div>
}

function renderAt(entry = '/latest') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/latest" element={<>{<LatestPage />}<LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  api.getLatest.mockResolvedValue(page(stories))
  api.getFeedCounts.mockResolvedValue(counts)
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('/latest band', () => {
  it('shows the week total from the counts endpoint', async () => {
    renderAt()
    expect((await screen.findByTestId('week-total')).textContent).toBe('16 stories this week')
  })

  it('omits the week total when the counts endpoint fails (no made-up number)', async () => {
    api.getFeedCounts.mockRejectedValue(new ApiError(500, {}))
    renderAt()
    await screen.findAllByTestId('story-row')
    expect(screen.queryByTestId('week-total')).toBeNull()
  })
})

describe('/latest sidebar', () => {
  it('lists the four sections with their counts from by_section', async () => {
    renderAt()
    const row = await screen.findByTestId('section-toggle-voices')
    expect(row.textContent).toBe('Voices5')
    expect(screen.getByTestId('section-toggle-models_research').textContent).toBe('Models & Research3')
  })

  it('hides a section on click, keeps the row struck through and writes ?hide=', async () => {
    renderAt()
    await screen.findAllByTestId('story-row')
    await userEvent.click(screen.getByTestId('section-toggle-voices'))

    expect(screen.getByTestId('location').textContent).toBe('/latest?hide=voices')
    expect(screen.queryAllByText('Sample column').length).toBe(0)
    expect(screen.getByTestId('section-toggle-voices').getAttribute('aria-pressed')).toBe('false') // hidden
    expect(screen.getAllByTestId('story-row').length).toBe(3) // the rest of the list is still there

    await userEvent.click(screen.getByTestId('section-toggle-voices'))
    expect(screen.getByTestId('location').textContent).toBe('/latest')
    expect(screen.getAllByTestId('story-row').length).toBe(4)
  })

  it('keeps several hidden sections in one URL and restores them from it', async () => {
    renderAt('/latest?hide=voices,open_source')
    await screen.findAllByTestId('story-row')
    expect(screen.getAllByTestId('story-row').length).toBe(2)
    // aria-pressed = the section is shown
    expect(screen.getByTestId('section-toggle-voices').getAttribute('aria-pressed')).toBe('false')
    expect(screen.getByTestId('section-toggle-open_source').getAttribute('aria-pressed')).toBe('false')
    expect(screen.getByTestId('section-toggle-models_research').getAttribute('aria-pressed')).toBe('true')
  })

  it('writes the form chip to the existing ?form= filter and refetches', async () => {
    renderAt()
    await screen.findAllByTestId('story-row')
    await userEvent.click(screen.getByTestId('form-chip-opinion'))

    expect(screen.getByTestId('location').textContent).toBe('/latest?form=opinion')
    expect(api.getLatest).toHaveBeenLastCalledWith(expect.objectContaining({ form: 'opinion' }))
    expect(screen.getByTestId('form-chip-opinion').getAttribute('aria-pressed')).toBe('true')

    await userEvent.click(screen.getByTestId('form-chip-all'))
    expect(screen.getByTestId('location').textContent).toBe('/latest')
    expect(api.getLatest).toHaveBeenLastCalledWith(expect.objectContaining({ form: null }))
  })

  it('leaves a server-side filter in the URL working while the sidebar only hides sections', async () => {
    renderAt('/latest?topic=open_weights')
    await screen.findAllByTestId('story-row')
    expect(api.getLatest).toHaveBeenLastCalledWith(expect.objectContaining({ topic: 'open_weights' }))
    await userEvent.click(screen.getByTestId('section-toggle-voices'))
    expect(screen.getByTestId('location').textContent).toBe('/latest?topic=open_weights&hide=voices')
  })
})

describe('/latest list', () => {
  it('groups rows by local day with TODAY / YESTERDAY headings', async () => {
    renderAt()
    await screen.findAllByTestId('story-row')
    const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    const now = new Date()
    expect(headings[0]).toBe(dayLabel(new Date(at(0, 12)), now))
    expect(headings[0]).toMatch(/^TODAY · [A-Z]+ \d+ [A-Z]+$/)
    expect(headings[1]).toMatch(/^YESTERDAY · [A-Z]+ \d+ [A-Z]+$/)
  })

  it('renders each row: section · form label, title link, first teaser bullet, mono source and HH:MM', async () => {
    renderAt()
    await screen.findAllByTestId('story-row')
    const row = screen.getByTestId('row-src-a').closest('article')!
    expect(row.textContent).toContain('Models · News')
    expect(row.querySelector('a')?.getAttribute('href')).toBe('/a/a')
    expect(row.textContent).toContain('Models bullet.')
    expect(row.textContent).toContain('Example Lab Blog')
    expect(row.querySelector('[title]')?.textContent).toMatch(/^\d{2}:10$/)
  })

  it('makes the whole row the link: one control per row, no nesting (D-034 stretched link)', async () => {
    renderAt()
    const rows = await screen.findAllByTestId('story-row')
    expect(rows.length).toBeGreaterThan(1)
    for (const row of rows) {
      // exactly one interactive element: the title link, whose ::after covers the row
      expect(row.querySelectorAll('a, button, input, select, textarea')).toHaveLength(1)
      const link = row.querySelector('a')!
      expect(link.getAttribute('href')).toMatch(/^\/a\//)
      expect(link.className).toContain('titleLink')
    }
    // the source line is plain text, so a click on it lands on the link's overlay, not a second control
    expect(screen.getByTestId('row-src-a').tagName).toBe('P')
  })

  it('marks a story we cannot publish in full (UX-01, D-038)', async () => {
    api.getLatest.mockResolvedValue(page([story('s', { mode: 'link_only' })]))
    renderAt()
    expect((await screen.findByTestId('row-src-s')).textContent).toContain('· link only')
  })

  it('appends the next cursor page on Load more, then says the feed ended', async () => {
    api.getLatest
      .mockResolvedValueOnce(page(stories, 'Y3Vyc29yLXBhZ2UtMg'))
      .mockResolvedValueOnce(page([story('e')]))
    renderAt()
    await screen.findAllByTestId('story-row')
    expect(screen.getByTestId('load-more')).toBeTruthy()

    await userEvent.click(screen.getByTestId('load-more'))
    await waitFor(() => expect(screen.getAllByTestId('story-row').length).toBe(5))
    expect(api.getLatest).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: 'Y3Vyc29yLXBhZ2UtMg' }))
    expect(screen.queryByTestId('load-more')).toBeNull()
    expect(screen.getByTestId('feed-end').textContent).toBe("That's everything.")
  })

  it('shows the quiet-day message when there are no stories and no filters', async () => {
    api.getLatest.mockResolvedValue(page([]))
    renderAt()
    expect((await screen.findByTestId('feed-empty')).textContent).toBe(
      'No new stories yet. Sources are checked about every hour.',
    )
  })

  it('says "Nothing matches these filters." for a URL filter and for hidden sections', async () => {
    api.getLatest.mockResolvedValue(page([]))
    renderAt('/latest?form=essay')
    expect((await screen.findByTestId('feed-empty')).textContent).toBe('Nothing matches these filters.')
    cleanup()

    api.getLatest.mockResolvedValue(page([story('b', { section: 'voices' })]))
    renderAt('/latest?hide=voices')
    expect((await screen.findByTestId('feed-empty')).textContent).toBe('Nothing matches these filters.')
  })

  it('shows an error with Retry and refetches', async () => {
    api.getLatest.mockRejectedValueOnce(new ApiError(500, {}))
    renderAt()
    await screen.findByTestId('feed-error')
    api.getLatest.mockResolvedValue(page(stories))
    await userEvent.click(screen.getByTestId('feed-retry'))
    await screen.findAllByTestId('story-row')
    expect(screen.queryByTestId('feed-error')).toBeNull()
  })
})

describe('latest helpers', () => {
  it('reads hidden sections from ?hide=', () => {
    expect(hiddenSections(new URLSearchParams('hide=voices,open_source'))).toEqual(['voices', 'open_source'])
    expect(hiddenSections(new URLSearchParams(''))).toEqual([])
  })

  it('labels the day heading', () => {
    const now = new Date(2026, 10, 30, 21, 0) // Monday 30 November 2026, local
    expect(dayLabel(new Date(2026, 10, 30, 6), now)).toBe('TODAY · MONDAY 30 NOVEMBER')
    expect(dayLabel(new Date(2026, 10, 29, 6), now)).toBe('YESTERDAY · SUNDAY 29 NOVEMBER')
    expect(dayLabel(new Date(2026, 10, 28, 6), now)).toBe('SATURDAY 28 NOVEMBER')
    expect(dayLabel(new Date(2025, 10, 28, 6), now)).toBe('FRIDAY 28 NOVEMBER 2025')
  })

  it('groups stories by day, newest first, undated ones with the day they were found', () => {
    const now = new Date(2026, 10, 30, 21, 0)
    const iso = (y: number, mo: number, d: number, h: number) => new Date(y, mo, d, h).toISOString()
    const groups = groupByDay([
      story('a', { published_at: iso(2026, 10, 30, 20) }),
      story('b', { published_at: iso(2026, 10, 29, 14) }),
      story('c', { published_at: null, discovered_at: iso(2026, 10, 30, 9) }),
    ], now)
    expect(groups.map((g) => g.items.map((i) => i.id))).toEqual([['a', 'c'], ['b']])
    expect(groups[0].label).toBe('TODAY · MONDAY 30 NOVEMBER')
  })

  it('uses the first form as the row form word', () => {
    expect(storyForm(story('a', { forms: ['engineering_blog', 'news'] }))).toBe('Engineering blog')
    expect(storyForm(story('a', { forms: [] }))).toBeNull()
  })
})
