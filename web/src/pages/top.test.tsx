// /top (D-033): the ranked view as tiles sized by importance — biggest tile black, no rank numbers —
// with everything past the seven tiles kept in a plain "More this week" list.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { Page, StoryCard } from '../api/types'
import { ApiError } from '../api/client'
import { TopPage, tileForm } from './TopPage'

const api = vi.hoisted(() => ({ getRanked: vi.fn() }))
vi.mock('../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/feeds')>()),
  ...api,
}))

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
    published_at: new Date(Date.now() - 3_600_000).toISOString(),
    discovered_at: new Date(Date.now() - 3_600_000).toISOString(),
    is_archival: false,
    teaser: ['Sample bullet for the teaser.'],
    mode: 'full',
    original_url: 'https://example.org/sample',
    why_selected: null,
    score: null,
    dither_seed: 1,
    ...over,
  }
}

const page = (items: StoryCard[], next_cursor: string | null = null): Page<StoryCard> => ({ items, next_cursor })

const ranked = Array.from({ length: 9 }, (_, i) =>
  story(`s${i + 1}`, {
    forms: i === 0 ? ['opinion'] : ['news'],
    section: i === 1 ? 'voices' : 'models_research',
    title_en: `Sample ranked story ${i + 1}`,
    why_selected: i === 8 ? 'Sample fixture: ranked for its originality.' : null,
  }),
)

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{`${loc.pathname}${loc.search}`}</div>
}

function renderAt(entry = '/top') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/top" element={<>{<TopPage />}<LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  api.getRanked.mockResolvedValue(page(ranked))
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('/top tiles', () => {
  it('opens with the black band and the design sub-line', async () => {
    renderAt()
    await screen.findByTestId('top-tiles')
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Top stories')
    expect(screen.getByTestId('page-band').textContent).toContain('The week’s most worthwhile reading.')
  })

  it('shows at most seven tiles, in rank order, without rank numbers', async () => {
    renderAt()
    await screen.findByTestId('top-tiles')
    const tiles = screen.getAllByTestId(/^top-tile-/)
    expect(tiles.length).toBe(7)
    expect(tiles[0].textContent).toContain('Sample ranked story 1')
    expect(tiles[6].textContent).toContain('Sample ranked story 7')
    // no rank numbers anywhere: nothing pretends this is a popularity chart
    expect(screen.getByTestId('top-tiles').textContent).not.toMatch(/#\d|\brank \d|\bNo\b/i)
  })

  it('labels each tile with its form and source and links the title', async () => {
    renderAt()
    const lead = await screen.findByTestId('top-tile-s1')
    expect(lead.textContent).toContain('Opinion · Example Lab Blog')
    expect(lead.querySelector('a')?.getAttribute('href')).toBe('/a/s1')
    expect(lead.textContent).toMatch(/\d+(m|h|d)$/) // mono age ("59m" or "1h": the fixture sits on the hour boundary)
  })

  it('puts a teaser on tiles 1–3 only', async () => {
    renderAt()
    await screen.findByTestId('top-tiles')
    expect(screen.getByTestId('top-tile-s3').textContent).toContain('Sample bullet for the teaser.')
    expect(screen.getByTestId('top-tile-s4').textContent).not.toContain('Sample bullet for the teaser.')
  })

  it('keeps stories past the seventh tile in a plain list, with the selection reason when there is one', async () => {
    renderAt()
    const more = await screen.findByTestId('more-this-week')
    expect(more.textContent).toContain('More this week')
    expect(within(more).getAllByTestId('story-row').length).toBe(2)
    expect(more.textContent).toContain("Why it's here: Sample fixture: ranked for its originality.")
    // the tiles themselves claim no reason the pipeline didn't record
    expect(screen.queryAllByTestId(/^top-tile-/).some((t) => (t.textContent ?? '').includes('Why it'))).toBe(false)
  })

  it('hides the "More this week" block when the ranked list fits the tiles', async () => {
    api.getRanked.mockResolvedValue(page(ranked.slice(0, 4)))
    renderAt()
    await screen.findByTestId('top-tiles')
    expect(screen.queryByTestId('more-this-week')).toBeNull()
  })

  it('appends the next ranked page on Load more', async () => {
    api.getRanked
      .mockResolvedValueOnce(page(ranked.slice(0, 8), 'Y3Vyc29yLXBhZ2UtMg'))
      .mockResolvedValueOnce(page(ranked.slice(8)))
    renderAt()
    await screen.findByTestId('top-tiles')
    await userEvent.click(screen.getByTestId('load-more'))
    await waitFor(() => expect(within(screen.getByTestId('more-this-week')).getAllByTestId('story-row').length).toBe(2))
    expect(api.getRanked).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: 'Y3Vyc29yLXBhZ2UtMg' }))
  })

  it('honours the filter params in the URL like /latest does', async () => {
    renderAt('/top?form=opinion&section=voices')
    await screen.findByTestId('top-tiles')
    expect(api.getRanked).toHaveBeenLastCalledWith(expect.objectContaining({ form: 'opinion', section: 'voices' }))
  })
})

describe('/top honest states', () => {
  it('says so when nothing is ranked yet', async () => {
    api.getRanked.mockResolvedValue(page([]))
    renderAt()
    expect((await screen.findByTestId('feed-empty')).textContent).toBe(
      'Nothing has been ranked yet. Stories are scored as they are processed.',
    )
  })

  it('says so when the filters match nothing', async () => {
    api.getRanked.mockResolvedValue(page([]))
    renderAt('/top?form=essay')
    expect((await screen.findByTestId('feed-empty')).textContent).toBe('Nothing matches these filters.')
  })

  it('shows an error with Retry', async () => {
    api.getRanked.mockRejectedValueOnce(new ApiError(500, {}))
    renderAt()
    await screen.findByTestId('feed-error')
    api.getRanked.mockResolvedValue(page(ranked))
    await userEvent.click(screen.getByTestId('feed-retry'))
    await screen.findByTestId('top-tiles')
    expect(screen.queryByTestId('feed-error')).toBeNull()
  })
})

describe('tile helpers', () => {
  it('uses the first form as the tile word', () => {
    expect(tileForm(story('a', { forms: ['engineering_blog', 'news'] }))).toBe('Engineering blog')
    expect(tileForm(story('a', { forms: [] }))).toBeNull()
  })
})
