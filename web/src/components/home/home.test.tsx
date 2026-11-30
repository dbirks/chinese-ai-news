// Home frame + front page behaviour on synthetic fixture data (no pixels tested here).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { FeaturedWord, HomeResponse } from '../../api/types'
import homeFixtureJson from '../../api/fixtures/home.json'
import { Layout } from '../Layout'
import { HomePage } from '../../pages/HomePage'
import { WordOfDay } from './WordOfDay'
import { localDay, msUntilLocalMidnight } from './useWordOfDay'

const api = vi.hoisted(() => ({
  getHome: vi.fn(),
  getFeaturedWord: vi.fn(),
  // The word-of-day hook fetches the reader's local day through the shared JSON helper.
  fixturesEnabled: vi.fn(() => false),
  getJSON: vi.fn(),
  homeFixture: vi.fn(),
}))
vi.mock('../../api/client', () => api)

const fixture = homeFixtureJson as HomeResponse

function renderHome(home: HomeResponse) {
  api.getHome.mockResolvedValue(home)
  api.getFeaturedWord.mockResolvedValue(home.featured_word)
  api.getJSON.mockResolvedValue(home.featured_word)
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<Layout />}>
          <Route index element={<HomePage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('home page', () => {
  it('shows the top pick headline and its section', async () => {
    renderHome(fixture)
    expect(screen.getByTestId('home-loading')).toBeTruthy()
    const pick = await screen.findByTestId('top-pick')
    expect(pick.textContent).toContain(fixture.top_pick!.title_en)
    expect(pick.textContent).toContain('Models & Research')
    const lead = screen.getByRole('link', { name: fixture.top_pick!.title_en })
    expect(lead.getAttribute('href')).toBe(`/a/${fixture.top_pick!.id}`)
  })

  it('drops the Chinese headline and the dithered stack from the lead block', async () => {
    renderHome(fixture)
    const pick = await screen.findByTestId('top-pick')
    expect(pick.textContent).not.toContain(fixture.top_pick!.title_zh!)
    expect(pick.querySelector('[class*="stack"]')).toBeNull()
    expect(within(pick).queryByTestId('dither-band')).toBeNull()
  })

  it('renders the four sections in the order the API sent them', async () => {
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    const ids = screen.getAllByTestId(/^section-/).map((el) => el.getAttribute('data-testid'))
    expect(ids).toEqual(['section-models_research', 'section-voices', 'section-open_source', 'section-industry_society'])
  })

  it('keeps the dithered band on every section column', async () => {
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    expect(screen.getAllByTestId('dither-band')).toHaveLength(4)
  })

  it('marks link-only stories and shows a found-time when there is no publish date', async () => {
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    expect(screen.getAllByText(/· link only$/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/found \d+[mhd]/).length).toBeGreaterThan(0)
  })

  it('puts the trending rail beside the top pick, capped at five plain items', async () => {
    renderHome(fixture)
    const pick = await screen.findByTestId('top-pick')
    const rail = within(pick).getByTestId('trending-rail')
    expect(within(rail).getByRole('heading', { name: 'Trending' })).toBeTruthy()
    const items = within(rail).getAllByTestId('trending-item')
    expect(items.length).toBeGreaterThan(0)
    expect(items.length).toBeLessThanOrEqual(5)

    const first = fixture.trending.items[0]
    const link = within(items[0]).getByRole('link', { name: first.title_en })
    expect(link.getAttribute('href')).toBe(`/trending#${first.id}`)
    expect(items[0].textContent).toContain(`${first.independent_sources} sources · ${first.kind}`)

    // no status chips in this list any more
    expect(rail.textContent).not.toMatch(/single source|emerging signal/i)
  })

  it('says when the trend block is stale', async () => {
    renderHome({ ...fixture, trending: { ...fixture.trending, status: 'stale', stale: true } })
    const rail = await screen.findByTestId('trending-rail')
    expect(rail.textContent).toContain('stale · last updated')
  })

  it('says it is quiet when nothing is trending', async () => {
    renderHome({ ...fixture, trending: { ...fixture.trending, status: 'empty', items: [] } })
    const rail = await screen.findByTestId('trending-rail')
    expect(rail.textContent).toContain('quiet: nothing is trending in monitored sources')
    expect(screen.queryAllByTestId('trending-item')).toHaveLength(0)
  })

  it('shows the update time when the block is fresh', async () => {
    renderHome(fixture)
    const rail = await screen.findByTestId('trending-rail')
    expect(rail.textContent).toMatch(/updated \d{2}:\d{2}/)
  })

  it('keeps the rail when there is no lead story at all', async () => {
    renderHome({ ...fixture, top_pick: null })
    const rail = await screen.findByTestId('trending-rail')
    expect(screen.queryByTestId('top-pick')).toBeNull()
    expect(within(rail).getAllByTestId('trending-item').length).toBeGreaterThan(0)
  })

  it('warns under the masthead when the pipeline is stale', async () => {
    renderHome({ ...fixture, pipeline: { last_poll_at: fixture.pipeline.last_poll_at, stale: true } })
    const notice = await screen.findByRole('status')
    expect(notice.textContent).toContain("Sources haven't been checked since")
  })

  it('shows an error state with a retry button', async () => {
    api.getHome.mockRejectedValue(new Error('boom'))
    api.getFeaturedWord.mockResolvedValue(null)
    render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<Layout />}>
            <Route index element={<HomePage />} />
          </Route>
        </Routes>
      </MemoryRouter>,
    )
    const box = await screen.findByTestId('home-error')
    expect(box.textContent).toContain("The front page couldn't load.")
    expect(screen.getByRole('button', { name: 'Retry' })).toBeTruthy()
  })

  it('says a section is empty instead of leaving a gap', async () => {
    renderHome({
      ...fixture,
      sections: fixture.sections.map((s) => (s.key === 'voices' ? { ...s, items: [] } : s)),
    })
    const col = await screen.findByTestId('section-voices')
    expect(col.textContent).toContain('Nothing new here yet.')
    expect(col.textContent).not.toContain('Sample column')
  })
})

describe('word of the day (masthead)', () => {
  /** The slot on its own, so a test can control the local-day fetch timing. */
  function renderWord(word: FeaturedWord | null) {
    return render(
      <MemoryRouter initialEntries={['/']}>
        <WordOfDay word={word} />
      </MemoryRouter>,
    )
  }

  it('renders the label, headword line, full sense and chevron', async () => {
    renderHome(fixture)
    const word = await screen.findByTestId('word-of-day')
    const entry = fixture.featured_word!.entry
    expect(word.getAttribute('href')).toBe(`/glossary/${entry.id}`)
    expect(word.getAttribute('title')).toBe(fixture.featured_word!.reason)
    expect(word.querySelector('[class*="label"]')?.textContent).toBe('Word of the day')
    // Headword and pinyin share one baseline-aligned line (a .head wrapper).
    expect(word.querySelector('[class*="head"]')?.textContent).toBe(
      `${entry.simplified}${entry.pinyin}`,
    )
    expect(word.querySelector('[class*="sense"]')?.textContent).toBe('Compute')
    const chevron = word.querySelector('[class*="chevron"]')
    expect(chevron?.textContent).toBe('›')
    expect(chevron?.getAttribute('aria-hidden')).toBe('true')
  })

  it('leaves a long English sense whole for CSS to clip', async () => {
    const long = structuredClone(fixture)
    long.featured_word!.entry.senses[0].english =
      'computing power; the hardware capacity a model needs in order to run at all'
    renderHome(long)
    const word = await screen.findByTestId('word-of-day')
    const sense = word.querySelector('[class*="sense"]')
    expect(sense?.textContent).toBe(
      'Computing power; the hardware capacity a model needs in order to run at all',
    )
    expect(sense?.textContent).not.toMatch(/…$/)
  })

  it('asks the API for the reader\u2019s local calendar day', async () => {
    renderHome(fixture)
    await screen.findByTestId('word-of-day')
    expect(api.getJSON).toHaveBeenCalledWith(`/api/featured-word?day=${localDay()}`)
  })

  it('keeps the word it already has while the local-day fetch is in flight', async () => {
    api.getJSON.mockReturnValue(new Promise<FeaturedWord | null>(() => {})) // never settles
    renderWord(fixture.featured_word)
    const word = await screen.findByTestId('word-of-day')
    expect(word.textContent).toContain(fixture.featured_word!.entry.simplified)
  })

  it('keeps the word it already has when the local-day fetch fails', async () => {
    api.getJSON.mockRejectedValue(new Error('offline'))
    renderWord(fixture.featured_word)
    const word = await screen.findByTestId('word-of-day')
    expect(word.textContent).toContain(fixture.featured_word!.entry.pinyin)
  })

  it('stays out of the masthead when there is no featured word', async () => {
    renderHome({ ...fixture, featured_word: null })
    await screen.findByTestId('top-pick')
    expect(screen.queryByTestId('word-of-day')).toBeNull()
  })
})

describe('word of the day clock', () => {
  it('formats the reader\u2019s local date, not the UTC one', () => {
    // A Date whose UTC form is 1970-01-01 but whose local fields say 2026-12-31: proves the
    // formatter reads local getFullYear/getMonth/getDate rather than toISOString().
    const fake = { getFullYear: () => 2026, getMonth: () => 11, getDate: () => 31 } as unknown as Date
    expect(localDay(fake)).toBe('2026-12-31')
    expect(localDay(new Date(2026, 4, 9))).toBe('2026-05-09')
    expect(localDay(new Date(2026, 0, 5, 23, 59, 59))).toBe('2026-01-05')
  })

  it('measures the wait to the next local midnight', () => {
    expect(msUntilLocalMidnight(new Date(2026, 4, 9, 23, 59, 0))).toBe(60_000)
    expect(msUntilLocalMidnight(new Date(2026, 4, 9, 0, 0, 0))).toBe(24 * 60 * 60 * 1000)
  })
})
