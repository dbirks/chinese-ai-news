// /trending on synthetic fixture data (TREND-01/06/07, AC-12): the D-036 page — a list of themes beside
// the one it is showing (the selected row is the black block), no window pills (the API serves one
// snapshot), a shareable `?t=` selection, the kicker/coverage-timeline detail and the honest
// empty/stale/error states.
// The saved list, the glossary and the review deck are tested in src/components/glossary/.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { TrendBlock, TrendItem } from '../api/types'
import trendsJson from '../api/fixtures/trends.json'
import { TrendingPage } from './TrendingPage'
import { coverageOf } from '../components/trends/CoverageTimeline'

const api = vi.hoisted(() => ({ getTrends: vi.fn() }))
vi.mock('../api/glossary', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/glossary')>()),
  ...api,
}))

const trends = trendsJson as TrendBlock

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{`${loc.pathname}${loc.search}`}</div>
}

function renderAt(entryPath = '/trending') {
  return render(
    <MemoryRouter initialEntries={[entryPath]}>
      <Routes>
        <Route path="/trending" element={<><TrendingPage /><LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  )
}

/** A trend item turned back into an event cluster (cluster_id set), the only case that prints chips. */
function clusterItem(item: TrendItem): TrendItem {
  return { ...item, cluster_id: 'cl_sample_1' }
}

beforeEach(() => {
  api.getTrends.mockResolvedValue(trends)
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('trends page (TREND-01/07, AC-12)', () => {
  it('is a Trends page with no time-window pills — one snapshot covers every window', async () => {
    renderAt()
    await screen.findByTestId('trending-list')
    const band = screen.getByTestId('page-band')
    expect(within(band).getByRole('heading', { name: 'Trends' })).toBeTruthy()
    expect(band.textContent).toContain('Themes that several independent sources are covering.')
    // no 6h / 24h / 3 days / 7 days selector anywhere on the page
    expect(screen.queryAllByTestId(/^trend-window-/)).toHaveLength(0)
    expect(screen.queryByRole('group', { name: /time window/i })).toBeNull()
    expect(within(band).queryByText('3 days')).toBeNull()
    // the snapshot is requested once, with the window the API documents
    expect(api.getTrends).toHaveBeenCalledTimes(1)
  })

  it('lists every theme collapsed, and a click opens one with its articles', async () => {
    const user = userEvent.setup()
    renderAt()
    const list = await screen.findByTestId('trending-list')
    expect(within(list).getAllByTestId(/^trend-item-/)).toHaveLength(trends.items.length)
    // owner 2026-12-02: nothing is opened for the reader — no black row, no card, the pane says how
    for (const item of trends.items) {
      const button = within(list).getByTestId(`trend-item-${item.id}`).querySelector('button')!
      expect(button.getAttribute('aria-expanded')).toBe('false')
      expect(button.hasAttribute('data-selected')).toBe(false)
    }
    expect(screen.queryByTestId('trend-card')).toBeNull()
    expect(screen.getByTestId('trend-pane-hint').textContent).toContain('Choose a trend')

    const first = trends.items[0]
    const row = within(list).getByTestId(`trend-item-${first.id}`)
    expect(row.textContent).toContain(`${first.independent_sources} sources · Established · `)
    await user.click(within(list).getByRole('button', { name: new RegExp(first.title_en) }))
    expect(row.querySelector('button')?.getAttribute('aria-expanded')).toBe('true')
    // exactly one row is black: the one whose detail is on screen
    expect(row.querySelector('button')?.hasAttribute('data-selected')).toBe(true)
    for (const other of trends.items.slice(1)) {
      expect(
        within(list).getByTestId(`trend-item-${other.id}`).querySelector('button')?.hasAttribute('data-selected'),
      ).toBe(false)
    }

    const card = screen.getByTestId('trend-card')
    expect(card.id).toBe(first.id)
    expect(card.textContent).toContain(first.title_en)
    expect(card.textContent).toContain(first.title_zh)
    // the synthesis is printed in full, never cut
    expect(within(card).getByText(first.synthesis!)).toBeTruthy()
    const links = within(card).getAllByRole('link')
    expect(links.map((l) => l.getAttribute('href'))).toEqual(first.articles.map((a) => `/a/${a.id}`))
    expect(links[0].textContent).toContain(first.articles[0]!.title_en)
    // "Source · Day" beside the headline
    expect(within(card).getByTestId(`trend-articles-${first.id}`).textContent).toContain('Sample Engineer Notes')
  })

  it('says what the snapshot is, on the band', async () => {
    renderAt()
    expect((await screen.findByTestId('trend-status')).textContent).toMatch(/^updated \d{1,2}:\d{2}$/)
  })

  it('carries the selection in the URL so a theme can be linked, and takes it back on load', async () => {
    const user = userEvent.setup()
    renderAt()
    const list = await screen.findByTestId('trending-list')
    const second = trends.items[1]!

    await user.click(within(list).getByRole('button', { name: new RegExp(second.title_en) }))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe(`/trending?t=${second.id}`))
    expect(screen.getByTestId('trend-card').id).toBe(second.id)

    // a fresh page opened on that URL selects it without a click
    cleanup()
    renderAt(`/trending?t=${second.id}`)
    await screen.findByTestId('trending-list')
    expect(screen.getByTestId('trend-card').id).toBe(second.id)
    expect(
      within(screen.getByTestId(`trend-item-${second.id}`)).getByRole('button', { expanded: true }),
    ).toBeTruthy()
  })

  it('opens nothing when the URL points at a theme that is gone', async () => {
    renderAt('/trending?t=tri_removed')
    await screen.findByTestId('trending-list')
    expect(screen.queryByTestId('trend-card')).toBeNull()
    expect(screen.getByTestId('trend-pane-hint')).toBeTruthy()
  })

  it('closes the open theme on a second click, on the split layout too', async () => {
    const user = userEvent.setup()
    renderAt()
    const list = await screen.findByTestId('trending-list')
    const first = trends.items[0]!
    const button = () => within(list).getByRole('button', { name: new RegExp(first.title_en) })
    await user.click(button())
    expect(screen.getByTestId('trend-card').id).toBe(first.id)
    await user.click(button())
    expect(screen.queryByTestId('trend-card')).toBeNull()
    expect(button().getAttribute('aria-expanded')).toBe('false')
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/trending'))
  })

  it('shows the label and the age as one kicker, and hides the kind/confirmation chips', async () => {
    renderAt(`/trending?t=${trends.items[0]!.id}`)
    const card = await screen.findByTestId('trend-card')
    const first = trends.items[0]!
    // "Established · first seen …" — the box and the separate evidence line are gone (handoff §5.2)
    expect(within(card).getByTestId(`trend-kicker-${first.id}`).textContent).toMatch(/^Established · first seen /)
    expect(within(card).queryByTestId(`trend-label-${first.id}`)).toBeNull()
    expect(within(card).queryByTestId(`trend-kind-${first.id}`)).toBeNull()
    expect(within(card).queryByTestId(`trend-confirmation-${first.id}`)).toBeNull()
    expect(card.textContent).not.toMatch(/TOPIC|Confirmation unknown/i)
    // the dots carry the source count, and the article list says what it is
    expect(within(card).getByTestId(`trend-sources-${first.id}`).textContent).toMatch(/^7 independent sources$/)
    expect(within(card).getByText('Articles in this trend')).toBeTruthy()
  })

  it('keeps kind and confirmation words for an event cluster', async () => {
    const clustered = structuredClone(trends)
    clustered.items = clustered.items.map((item, i) => (i === 0 ? clusterItem(item) : item))
    api.getTrends.mockResolvedValue(clustered)
    renderAt(`/trending?t=${clustered.items[0]!.id}`)
    const card = await screen.findByTestId('trend-card')
    const first = clustered.items[0]!
    expect(within(card).getByTestId(`trend-kind-${first.id}`).textContent).toBe('Event')
    expect(within(card).getByTestId(`trend-confirmation-${first.id}`).textContent).toBe('Independently reported')
    expect(within(card).getByTestId(`trend-kicker-${first.id}`).textContent).toMatch(/^Established/)
  })

  it('draws one dot per dated article over the days they came out', async () => {
    renderAt(`/trending?t=${trends.items[0]!.id}`)
    const first = trends.items[0]!
    const card = await screen.findByTestId('trend-card')
    const timeline = within(card).getByTestId(`trend-timeline-${first.id}`)
    expect(timeline.querySelectorAll('[class*="tdot"]')).toHaveLength(first.articles.length)
    // the sample spans two local days: a label for each, a divider where the second one starts
    const labels = within(timeline).queryAllByText(/^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$/)
    expect(labels.length).toBe(2)
    expect(timeline.querySelectorAll('[class*="divider"]')).toHaveLength(1)
    // the drawing is explained to assistive tech
    expect(timeline.textContent).toMatch(/3 articles between .* and /)
  })

  it('never prints two day names on top of each other when the span starts just before midnight', () => {
    const local = (month: number, day: number, hour: number, min = 0) =>
      new Date(2026, month, day, hour, min).toISOString()
    const coverage = coverageOf([
      { id: 'a1', title_en: 'Late sample', source: 'Sample source', published_at: local(10, 30, 23, 30) },
      { id: 'a2', title_en: 'Morning sample', source: 'Sample source', published_at: local(11, 1, 10) },
      { id: 'a3', title_en: 'Evening sample', source: 'Sample source', published_at: local(11, 1, 22) },
    ])!
    const named = coverage.days.filter((d) => d.label !== '')
    expect(named).toHaveLength(1) // only the day nearly all of it happened on
    expect(coverage.days.some((d) => d.divider)).toBe(false)
    for (let i = 1; i < named.length; i += 1) expect(named[i]!.pct - named[i - 1]!.pct).toBeGreaterThanOrEqual(10)
  })

  it('leaves the timeline out rather than inventing a span', () => {
    const coverage = coverageOf([
      { id: 'a1', title_en: 'No date (sample)', source: 'Sample source', published_at: null },
    ])
    expect(coverage).toBeNull()
  })

  it('says a summary is unavailable instead of inventing one (TREND-06)', async () => {
    const bare = structuredClone(trends)
    bare.items[0]!.synthesis = null
    api.getTrends.mockResolvedValue(bare)
    renderAt(`/trending?t=${bare.items[0]!.id}`)
    const card = await screen.findByTestId('trend-card')
    expect(within(card).getByTestId(`trend-no-synthesis-${bare.items[0]!.id}`).textContent).toBe(
      'Summary unavailable — here are the sources.',
    )
  })

  it('is honest about empty, stale and never (AC-12/TREND-07)', async () => {
    api.getTrends.mockResolvedValue({ ...trends, items: [], status: 'empty' })
    const first = renderAt()
    expect((await screen.findByTestId('trending-empty')).textContent ?? '').toContain(
      'Nothing is trending across several sources right now.',
    )
    expect(screen.queryAllByTestId('trend-card')).toHaveLength(0)
    first.unmount()

    api.getTrends.mockResolvedValue({ ...trends, status: 'stale', stale: true })
    const second = renderAt()
    expect((await screen.findByTestId('trend-status')).textContent).toMatch(/^stale · last updated /)
    expect(screen.queryAllByTestId('trend-card')).toHaveLength(0)
    expect(screen.getByTestId('trending-list').querySelectorAll('[data-testid^="trend-item-"]')).toHaveLength(
      trends.items.length,
    )
    second.unmount()

    api.getTrends.mockResolvedValue({ ...trends, items: [], status: 'never', calculated_at: null })
    renderAt()
    expect((await screen.findByTestId('trend-status')).textContent).toBe('no trends yet')
    expect(screen.getByTestId('trending-empty')).toBeTruthy()
  })

  it('offers a retry when the snapshot request fails', async () => {
    const user = userEvent.setup()
    api.getTrends.mockRejectedValue(new Error('boom'))
    renderAt()
    expect(await screen.findByTestId('trending-error')).toBeTruthy()
    api.getTrends.mockResolvedValue(trends)
    await user.click(screen.getByTestId('trending-retry'))
    expect(await screen.findByTestId('trending-list')).toBeTruthy()
  })
})

describe('trends page on a phone (TREND-01)', () => {
  beforeEach(() => stubMatchMedia(false))
  afterEach(() => vi.unstubAllGlobals())

  it('opens the tapped theme in place, one at a time', async () => {
    const user = userEvent.setup()
    renderAt()
    const list = await screen.findByTestId('trending-list')
    const second = trends.items[1]!

    // owner 2026-12-02: every theme starts collapsed — nothing opened under any row
    expect(list.querySelector('[id="trend-detail"]')).toBeNull()
    expect(within(list).queryAllByTestId('trend-card')).toHaveLength(0)

    await user.click(within(list).getByRole('button', { name: new RegExp(second.title_en) }))
    const items = within(list).getAllByTestId(/^trend-item-/)
    expect(within(items[1]!).getByRole('button', { expanded: true })).toBeTruthy()
    expect(within(items[1]!).getByTestId('trend-card')).toBeTruthy()
    // nothing else is open
    expect(within(list).getAllByTestId('trend-card')).toHaveLength(1)

    // tapping the open row again closes it — the accordion, not a permanent selection
    await user.click(within(items[1]!).getByRole('button', { expanded: true }))
    expect(within(list).queryAllByTestId('trend-card')).toHaveLength(0)
    expect(screen.getByTestId('location').textContent).toBe('/trending')
  })
})

/** Pretend matchMedia so the <900px branch is taken. */
function stubMatchMedia(wide: boolean) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === '(min-width: 900px)' ? wide : false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    onchange: null,
    dispatchEvent: () => false,
  }))
}

describe('/trending loading state (D-036 §4)', () => {
  afterEach(() => vi.useRealTimers())

  it('draws nothing for the first 150ms, then the page-shaped skeleton', async () => {
    vi.useFakeTimers()
    api.getTrends.mockReturnValue(new Promise(() => {})) // never resolves: stays loading
    renderAt()
    const loading = screen.getByTestId('trending-loading')
    expect(loading.querySelectorAll('span[aria-hidden="true"]').length).toBe(0)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200)
    })
    expect(screen.getByTestId('trending-loading').querySelectorAll('span[aria-hidden="true"]').length).toBeGreaterThan(10)
  })
})
