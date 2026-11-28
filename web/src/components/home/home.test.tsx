// Home frame + front page behaviour on synthetic fixture data (no pixels tested here).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { HomeResponse } from '../../api/types'
import homeFixtureJson from '../../api/fixtures/home.json'
import { Layout } from '../Layout'
import { HomePage } from '../../pages/HomePage'

const api = vi.hoisted(() => ({ getHome: vi.fn(), getFeaturedWord: vi.fn() }))
vi.mock('../../api/client', () => api)

const fixture = homeFixtureJson as HomeResponse

function renderHome(home: HomeResponse) {
  api.getHome.mockResolvedValue(home)
  api.getFeaturedWord.mockResolvedValue(home.featured_word)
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
  delete document.documentElement.dataset.type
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

  it('renders the four sections in the order the API sent them', async () => {
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    const ids = screen.getAllByTestId(/^section-/).map((el) => el.getAttribute('data-testid'))
    expect(ids).toEqual(['section-models_research', 'section-voices', 'section-open_source', 'section-industry_society'])
  })

  it('marks link-only stories and shows a found-time when there is no publish date', async () => {
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    expect(screen.getAllByText(/· link only$/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/found \d+[mhd]/).length).toBeGreaterThan(0)
  })

  it('says when the trend block is stale', async () => {
    renderHome({
      ...fixture,
      trending: { ...fixture.trending, status: 'stale', stale: true },
    })
    const strip = await screen.findByTestId('trending-strip')
    expect(strip.textContent).toContain('stale · last updated')
  })

  it('says it is quiet when nothing is trending', async () => {
    renderHome({
      ...fixture,
      trending: { ...fixture.trending, status: 'empty', items: [] },
    })
    const strip = await screen.findByTestId('trending-strip')
    expect(strip.textContent).toContain('quiet: nothing is trending in monitored sources')
    expect(screen.queryAllByTestId('trending-item')).toHaveLength(0)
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

  it('switches the font pair from the footer toggle', async () => {
    const user = userEvent.setup()
    renderHome(fixture)
    await screen.findByTestId('top-pick')
    await user.click(screen.getByTestId('type-toggle-b'))
    expect(document.documentElement.dataset.type).toBe('b')
    expect(screen.getByTestId('type-toggle-b').getAttribute('aria-pressed')).toBe('true')
    await user.click(screen.getByTestId('type-toggle-a'))
    expect(document.documentElement.dataset.type).toBe('a')
  })
})
