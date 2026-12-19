// Home frame + front page behaviour on synthetic fixture data (no pixels tested here).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { FeaturedWord, HomeResponse, TrendItem } from '../../api/types'
import { formLabel } from '../../api/feeds'
import homeFixtureJson from '../../api/fixtures/home.json'
import { Layout } from '../Layout'
import { HomePage } from '../../pages/HomePage'
import { WordOfDay } from './WordOfDay'
import { localDay, msUntilLocalMidnight, useWordOfDay } from './useWordOfDay'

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

/** The word slot on its own, so a test can drive the local-day fetch without the whole page. */
function WordSlot({ word }: { word: FeaturedWord | null }) {
  const current = useWordOfDay(word)
  return (
    <MemoryRouter initialEntries={['/']}>
      <WordOfDay word={current} variant="compact" />
    </MemoryRouter>
  )
}

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('home page', () => {
  it('hides the skeleton for the first 150ms and shows home-loading after 150ms', () => {
    vi.useFakeTimers()
    api.getHome.mockImplementation(() => new Promise(() => {}))
    api.getJSON.mockImplementation(() => new Promise(() => {}))
    render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<Layout />}>
            <Route index element={<HomePage />} />
          </Route>
        </Routes>
      </MemoryRouter>,
    )
    expect(screen.queryByTestId('home-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(149)
    })
    expect(screen.queryByTestId('home-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(1)
    })
    const loading = screen.getByTestId('home-loading')
    expect(loading).toBeTruthy()
    expect(loading.querySelectorAll('[class*="skSecCol"]')).toHaveLength(4)
  })

  it('shows the top pick headline and its section', async () => {
    renderHome(fixture)
    const pick = await screen.findByTestId('top-pick')
    expect(pick.textContent).toContain(fixture.top_pick!.title_en)
    expect(pick.textContent).toContain('Models & Research')
    const lead = screen.getByRole('link', { name: fixture.top_pick!.title_en })
    expect(lead.getAttribute('href')).toBe(`/a/${fixture.top_pick!.id}`)
  })

  it('shows the source, age and form as the lead meta line', async () => {
    // relativeAge() switches to a date after a week, so pin "now" to just after the fixture's top pick.
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(new Date(fixture.top_pick!.published_at!).getTime() + 2 * 3600_000))
    renderHome(fixture)
    const pick = await screen.findByTestId('top-pick')
    const meta = pick.querySelector('[class*="meta"]')
    expect(meta?.textContent).toContain(fixture.top_pick!.source.name)
    expect(meta?.textContent).toMatch(/\d+[mhdw]/)
    expect(meta?.textContent).toContain(formLabel(fixture.top_pick!.forms[0]))
  })

  it('names an interview top pick in its meta line (OPN-02)', async () => {
    const voiced = structuredClone(fixture)
    voiced.top_pick!.forms = ['interview', 'opinion']
    renderHome(voiced)
    const pick = await screen.findByTestId('top-pick')
    expect(pick.querySelector('[class*="meta"]')?.textContent).toContain('· Interview')
  })

  it('drops the Chinese headline and the dithered stack from the lead block', async () => {
    renderHome(fixture)
    const pick = await screen.findByTestId('top-pick')
    expect(pick.textContent).not.toContain(fixture.top_pick!.title_zh!)
    expect(pick.querySelector('[class*="stack"]')).toBeNull()
    expect(within(pick).queryByTestId('dither-band')).toBeNull()
  })

  it('lists every summary point in full, with no "Summary" label', async () => {
    const long = structuredClone(fixture)
    long.top_pick!.teaser = [
      'The sample team argues long-context serving is now bound by memory bandwidth, not FLOPs, and that the effect grows with context length.',
      'Their rewrite keeps two percent of the key/value cache resident and streams the rest from host memory.',
      'Reported cost per million tokens drops by roughly a third on the demo cluster, though the sample cluster is not public.',
    ]
    renderHome(long)
    const pick = await screen.findByTestId('top-pick')
    for (const bullet of long.top_pick!.teaser) {
      expect(pick.textContent).toContain(bullet)
    }
    expect(within(pick).getAllByRole('listitem')).toHaveLength(3)
    expect(pick.textContent).not.toContain('Summary')
    // the honest line only appears when there really is no summary
    expect(pick.textContent).not.toContain('linked only, so there is no summary')
  })

  it('says so when the link-only top pick has no summary', async () => {
    const linked = structuredClone(fixture)
    linked.top_pick!.teaser = []
    linked.top_pick!.mode = 'link_only'
    renderHome(linked)
    const pick = await screen.findByTestId('top-pick')
    expect(pick.textContent).toContain('This story is linked only, so there is no summary.')
  })

  it('does not call a full story without a TL;DR “linked only” (D-038)', async () => {
    const quiet = structuredClone(fixture)
    quiet.top_pick!.teaser = []
    quiet.top_pick!.mode = 'full'
    renderHome(quiet)
    const pick = await screen.findByTestId('top-pick')
    expect(pick.textContent).toContain('No summary yet')
    expect(pick.textContent).not.toContain('linked only')
  })

  it('links to the weekly top list under the lead story', async () => {
    renderHome(fixture)
    const pick = await screen.findByTestId('top-pick')
    const more = within(pick).getByRole('link', { name: /More top stories this week/ })
    expect(more.getAttribute('href')).toBe('/top')
  })

  it('renders the four sections in the order the API sent them', async () => {
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    const ids = screen.getAllByTestId(/^section-/).map((el) => el.getAttribute('data-testid'))
    expect(ids).toEqual(['section-models_research', 'section-voices', 'section-open_source', 'section-industry_society'])
  })

  it('gives the section columns titles only — no teaser on any item (D-034)', async () => {
    renderHome(fixture)
    const col = await screen.findByTestId('section-models_research')
    const items = within(col).getAllByTestId('story-item')
    expect(items.length).toBeGreaterThan(1)
    const first = fixture.sections.find((s) => s.key === 'models_research')!.items[0]
    expect(first.teaser.length, 'the fixture does carry teaser text').toBeGreaterThan(0)
    for (const item of items) {
      expect(within(item).queryByTestId('story-teaser')).toBeNull()
    }
    // the headline and the source/meta line stay
    expect(items[0].textContent).toContain(first.title_en)
    expect(items[0].textContent).toContain(first.source.name)
  })

  it('keeps the dithered band on every section column', async () => {
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    expect(screen.getAllByTestId('dither-band')).toHaveLength(4)
  })

  it('marks link-only stories and shows a found-time when there is no publish date', async () => {
    // The fixture dates are fixed, so an "N hours ago" assertion would age out (it did on 2026-12-01).
    // Re-stamp the undated sample relative to now; the point of the test is the shape of the line.
    const timed = structuredClone(fixture)
    for (const section of timed.sections) {
      for (const item of section.items) {
        if (item.published_at === null) {
          item.discovered_at = new Date(Date.now() - 5 * 3_600_000).toISOString()
        }
      }
    }
    renderHome(timed)
    await screen.findByTestId('top-pick')
    expect(screen.getAllByText(/· link only$/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/found \d+[mhd]/).length).toBeGreaterThan(0)
  })

  it('puts the trends in the home top beside the top pick, four rows on the first paint', async () => {
    const many = structuredClone(fixture)
    many.trending.items = Array.from({ length: 6 }, (_, i): TrendItem => ({
      ...many.trending.items[0],
      id: `sample-trend-${i + 1}`,
      title_en: `Sample trending item ${i + 1}`,
    }))
    renderHome(many)
    const top = await screen.findByTestId('home-top')
    const pick = within(top).getByTestId('top-pick')
    const rail = within(top).getByTestId('trending-rail')
    // the trends stayed out of the lead block, in the side column
    expect(within(pick).queryByTestId('trending-rail')).toBeNull()
    expect(within(rail).getByRole('heading', { name: 'Trends' })).toBeTruthy()
    // jsdom has no ResizeObserver, so nothing is measured: the rail keeps its first-paint four rows
    // (fitCount decides the rest in the browser; the arithmetic is tested in useFitCount.test.ts).
    expect(within(rail).getAllByTestId('trending-item')).toHaveLength(4)
    // D-034: the page is linked — the rows still expand in place, the list ends with "All trends"
    const more = within(rail).getByRole('link', { name: /All trends/i })
    expect(more.getAttribute('href')).toBe('/trending')
    expect(more.querySelector('svg')).toBeTruthy()
    expect(within(rail).getAllByRole('link')).toHaveLength(1)
    // no invented badges: the label word comes from the API field
    expect(rail.textContent).not.toMatch(/emerging signal/i)
  })

  it('names each trend with its source count, label word and age', async () => {
    renderHome(fixture)
    const rail = await screen.findByTestId('trending-rail')
    const closed = within(rail).getAllByTestId('trending-item')[1]
    const item = fixture.trending.items[1]
    expect(within(closed).getByRole('button', { name: new RegExp(item.title_en) })).toBeTruthy()
    expect(closed.textContent).toMatch(new RegExp(`^${item.title_en}`))
    expect(closed.textContent).toContain(`${item.independent_sources} sources · Emerging · `)
  })

  it('says "1 source" for a single-source trend', async () => {
    const single = structuredClone(fixture)
    single.trending.items[1].independent_sources = 1
    single.trending.items[1].label = 'single_source'
    renderHome(single)
    const rail = await screen.findByTestId('trending-rail')
    expect(rail.textContent).toContain('1 source · Single source · ')
  })

  it('starts with every trend collapsed and opens the one the reader clicks', async () => {
    renderHome(fixture)
    const rail = await screen.findByTestId('trending-rail')
    const closed = within(rail).getAllByTestId('trending-item')
    // D-034: nothing is open on load
    expect(within(rail).queryAllByTestId('trending-open')).toHaveLength(0)
    expect(within(rail).getAllByRole('button', { expanded: false })).toHaveLength(closed.length)

    const item = fixture.trending.items[0]
    await userEvent.click(within(rail).getByRole('button', { name: new RegExp(item.title_en) }))

    const open = within(rail).getAllByTestId('trending-item')[0]
    expect(within(open).getByRole('button', { expanded: true })).toBeTruthy()
    expect(within(open).getAllByTestId('trend-dot')).toHaveLength(6)
    expect(within(open).queryAllByTestId('trend-dot').every((d) => d.getAttribute('data-on'))).toBe(true)
    expect(open.textContent).toContain(item.synthesis!)
    const links = within(open).getAllByRole('link')
    expect(links).toHaveLength(Math.min(3, item.articles.length))
    expect(links[0].getAttribute('href')).toBe(`/a/${item.articles[0].id}`)
    expect(links[0].textContent).toContain(item.articles[0].title_en)
    expect(links[0].textContent).toContain(item.articles[0].source)
  })

  it('caps the open trend at three articles and six source dots', async () => {
    const big = structuredClone(fixture)
    big.trending.items[0].independent_sources = 12
    big.trending.items[0].articles = Array.from({ length: 5 }, (_, i) => ({
      ...big.trending.items[0].articles[0],
      id: `sample-art-${i + 1}`,
      title_en: `Sample article ${i + 1}`,
    }))
    renderHome(big)
    const rail = await screen.findByTestId('trending-rail')
    await userEvent.click(
      within(rail).getByRole('button', { name: new RegExp(big.trending.items[0].title_en) }),
    )
    const open = within(rail).getAllByTestId('trending-item')[0]
    const dots = within(open).getAllByTestId('trend-dot')
    expect(dots).toHaveLength(6)
    expect(dots.every((d) => d.getAttribute('data-on'))).toBe(true)
    expect(within(open).getAllByRole('link')).toHaveLength(3)
  })

  it('says nothing it has not been given: no synthesis, no synthesis line', async () => {
    const bare = structuredClone(fixture)
    bare.trending.items[0].synthesis = null
    renderHome(bare)
    const rail = await screen.findByTestId('trending-rail')
    await userEvent.click(
      within(rail).getByRole('button', { name: new RegExp(bare.trending.items[0].title_en) }),
    )
    const open = within(rail).getAllByTestId('trending-item')[0]
    expect(open.querySelector('[class*="synthesis"]')).toBeNull()
    expect(open.textContent).toContain(bare.trending.items[0].title_en)
  })

  it('opens the clicked trend and closes the other one', async () => {
    renderHome(fixture)
    const rail = await screen.findByTestId('trending-rail')
    const items = within(rail).getAllByTestId('trending-item')
    const second = fixture.trending.items[1]

    await userEvent.click(within(items[1]).getByRole('button', { name: new RegExp(second.title_en) }))

    const after = within(rail).getAllByTestId('trending-item')
    expect(within(after[0]).getByRole('button', { expanded: false })).toBeTruthy()
    expect(within(after[1]).getByRole('button', { expanded: true })).toBeTruthy()
    // exactly one open box
    expect(within(rail).getAllByTestId('trending-open')).toHaveLength(1)
    expect(within(after[0]).queryAllByRole('link')).toHaveLength(0)
    expect(within(after[1]).getAllByRole('link').length).toBeGreaterThan(0)
    // six slots, filled only per independent source (this sample has three)
    const dots = within(after[1]).getAllByTestId('trend-dot')
    expect(dots).toHaveLength(6)
    expect(dots.filter((d) => d.getAttribute('data-on'))).toHaveLength(second.independent_sources)
  })

  it('closes the open trend when its own row is clicked again', async () => {
    renderHome(fixture)
    const rail = await screen.findByTestId('trending-rail')
    const first = fixture.trending.items[0]
    await userEvent.click(within(rail).getByRole('button', { name: new RegExp(first.title_en) }))
    expect(within(rail).getAllByTestId('trending-open')).toHaveLength(1)

    await userEvent.click(
      within(rail).getByRole('button', { name: new RegExp(first.title_en), expanded: true }),
    )
    expect(within(rail).queryAllByTestId('trending-open')).toHaveLength(0)
    expect(within(rail).getAllByRole('button', { expanded: false }).length).toBeGreaterThan(0)
  })

  it('says when the trend block is stale', async () => {
    renderHome({ ...fixture, trending: { ...fixture.trending, status: 'stale', stale: true } })
    const rail = await screen.findByTestId('trending-rail')
    expect(rail.textContent).toContain('stale · last updated')
  })

  it('hides the whole rail when the API has no trends (D-034)', async () => {
    renderHome({ ...fixture, trending: { ...fixture.trending, status: 'empty', items: [] } })
    await screen.findByTestId('top-pick')
    // no heading, no status line, no empty black box
    expect(screen.queryByTestId('trending-rail')).toBeNull()
    expect(screen.queryAllByTestId('trending-item')).toHaveLength(0)
    // a null trend block stays hidden too
    cleanup()
    renderHome({ ...fixture, trending: null as unknown as typeof fixture.trending })
    await screen.findByTestId('top-pick')
    expect(screen.queryByTestId('trending-rail')).toBeNull()
  })

  it('shows the update time when the block is fresh', async () => {
    renderHome(fixture)
    const rail = await screen.findByTestId('trending-rail')
    expect(rail.textContent).toMatch(/updated \d{2}:\d{2}/)
  })

  it('keeps the side column when there is no lead story at all', async () => {
    renderHome({ ...fixture, top_pick: null })
    const rail = await screen.findByTestId('trending-rail')
    const top = await screen.findByTestId('home-top')
    expect(screen.queryByTestId('top-pick')).toBeNull()
    expect(within(top).getByTestId('word-of-day-compact')).toBeTruthy()
    expect(within(rail).getAllByTestId('trending-item').length).toBeGreaterThan(0)
    // D-034: the collapsed rail is all rows, no open panel until the reader clicks one
    expect(within(rail).queryAllByTestId('trending-open')).toHaveLength(0)
    // the replacement for the missing lead is the link to the weekly top list, not a fake pick
    expect(screen.queryByTestId('top-pick')).toBeNull()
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

describe('word of the day (home)', () => {
  it('renders the compact box above trending and the tall one below it', async () => {
    renderHome(fixture)
    const top = await screen.findByTestId('home-top')
    const entry = fixture.featured_word!.entry
    for (const variant of ['compact', 'tall'] as const) {
      const box = within(top).getByTestId(`word-of-day-${variant}`)
      expect(box.getAttribute('href')).toBe(`/glossary/${entry.id}`)
      expect(box.getAttribute('title')).toBe(fixture.featured_word!.reason)
      expect(box.textContent).toContain(entry.simplified)
      expect(box.textContent).toContain(entry.pinyin)
      expect(box.textContent).toContain('Word of the day')
      expect(box.querySelector('[class*="sense"]')?.textContent).toBe('Compute')
    }
    const side = within(top).getByRole('complementary')
    expect(within(side).getAllByTestId(/^word-of-day-/)).toHaveLength(2)
    // order inside the side column: compact box, trending rail, tall box
    expect(
      Array.from(side.children)
        .map((el) => el.getAttribute('data-testid') ?? el.querySelector('[data-testid]')?.getAttribute('data-testid'))
        .filter((id): id is string => typeof id === 'string'),
    ).toEqual(['word-of-day-compact', 'trending-rail', 'word-of-day-tall'])
  })

  it('brings the Glossary entry row back on the tall phone box (D-033)', async () => {
    renderHome(fixture)
    const tall = await screen.findByTestId('word-of-day-tall')
    expect(within(tall).getByText('Glossary entry')).toBeTruthy()
    // the whole box is one link: the row is an affordance inside it, never a nested anchor
    expect(tall.tagName).toBe('A')
    expect(tall.querySelector('a')).toBeNull()
    expect(tall.getAttribute('href')).toBe(`/glossary/${fixture.featured_word!.entry.id}`)
    const compact = screen.getByTestId('word-of-day-compact')
    expect(within(compact).queryByText('Glossary entry')).toBeNull()
  })

  it('labels the tall box with the tab and leaves its meaning unclipped in the text', async () => {
    const long = structuredClone(fixture)
    long.featured_word!.entry.senses[0].english =
      'computing power; the hardware capacity a model needs in order to run at all'
    renderHome(long)
    const tall = await screen.findByTestId('word-of-day-tall')
    expect(tall.querySelector('[class*="tab"]')?.textContent).toBe('Word of the day')
    const sense = tall.querySelector('[class*="sense"]')
    expect(sense?.textContent).toBe(
      'Computing power; the hardware capacity a model needs in order to run at all',
    )
    expect(sense?.textContent).not.toMatch(/…$/)
  })

  it('asks the API for the reader\u2019s local calendar day', async () => {
    renderHome(fixture)
    await screen.findByTestId('word-of-day-compact')
    expect(api.getJSON).toHaveBeenCalledWith(`/api/featured-word?day=${localDay()}`)
  })

  it('renders neither box when there is no featured word', async () => {
    renderHome({ ...fixture, featured_word: null })
    await screen.findByTestId('top-pick')
    expect(screen.queryByTestId('word-of-day-compact')).toBeNull()
    expect(screen.queryByTestId('word-of-day-tall')).toBeNull()
  })

  it('keeps the word it already has while the local-day fetch is in flight', async () => {
    api.getJSON.mockReturnValue(new Promise<FeaturedWord | null>(() => {})) // never settles
    render(<WordSlot word={fixture.featured_word} />)
    const word = await screen.findByTestId('word-of-day-compact')
    expect(word.textContent).toContain(fixture.featured_word!.entry.simplified)
  })

  it('keeps the word it already has when the local-day fetch fails', async () => {
    api.getJSON.mockRejectedValue(new Error('offline'))
    render(<WordSlot word={fixture.featured_word} />)
    const word = await screen.findByTestId('word-of-day-compact')
    expect(word.textContent).toContain(fixture.featured_word!.entry.pinyin)
  })

  it('switches to the next day\u2019s word at the reader\u2019s local midnight', async () => {
    const yesterday: FeaturedWord = {
      ...fixture.featured_word!,
      day: '2026-05-09',
      entry: { ...fixture.featured_word!.entry, simplified: '昨日', pinyin: 'zuórì' },
    }
    const today: FeaturedWord = {
      ...fixture.featured_word!,
      day: '2026-05-10',
      entry: { ...fixture.featured_word!.entry, simplified: '今日', pinyin: 'jīnrì' },
    }
    api.getJSON.mockImplementation((url: string) =>
      Promise.resolve(url.endsWith('2026-05-10') ? today : yesterday),
    )
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 4, 9, 23, 59, 0))
    render(<WordSlot word={yesterday} />)
    expect(screen.getByTestId('word-of-day-compact').textContent).toContain('昨日')

    // the slot refetches a couple of seconds after midnight (here: 62s later)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(62_000 + 5_000)
    })
    expect(screen.getByTestId('word-of-day-compact').textContent).toContain('今日')
    expect(api.getJSON).toHaveBeenCalledWith('/api/featured-word?day=2026-05-10')
  })
})

describe('word of the day clock', () => {
  it('formats the reader\u2019s local date, not the UTC one', () => {
    // A Date whose UTC form is 1970-0-01 but whose local fields say 2026-12-31: proves the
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
