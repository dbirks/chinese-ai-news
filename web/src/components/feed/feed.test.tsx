// The shared feed parts on synthetic fixture data: the filter bar (URL round-trips, topic
// options, clear), plus the sources and search pages that read the same rows.
// (Latest, Top, Voices and People have their own page tests in src/pages/.)
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { Page, StoryCard } from '../../api/types'
import latestJson from '../../api/fixtures/latest.json'
import sourcesJson from '../../api/fixtures/sources.json'
import searchJson from '../../api/fixtures/search.json'
import type { SourceInfo } from '../../api/feeds'
import { FeedFilters, observeTopics } from './FeedFilters'
import { SourcesPage } from '../../pages/SourcesPage'
import { SearchPage } from '../../pages/SearchPage'

// Keep the real useFeed / vocabularies; mock only the network-shaped fetchers.
const api = vi.hoisted(() => ({
  getLatest: vi.fn(),
  getRanked: vi.fn(),
  getVoices: vi.fn(),
  getSources: vi.fn(),
  search: vi.fn(),
  getPerson: vi.fn(),
}))
vi.mock('../../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/feeds')>()),
  ...api,
}))

const latestPage1 = latestJson as Page<StoryCard>
const sources = sourcesJson as { sources: unknown[]; methodology_md: string }
const searchRes = searchJson as { items: StoryCard[] & { snippet: string }[]; next_cursor: null; glossary: unknown[] }

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{`${loc.pathname}${loc.search}`}</div>
}

function renderAt(entry: string, path: string, element: React.ReactElement) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path={path} element={<>{element}<LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  // Shared defaults: the filter select's source list, and an empty search.
  api.getSources.mockResolvedValue(sources)
  api.search.mockResolvedValue({ items: [], next_cursor: null, glossary: [] })
  // The ranked view serves the same sample rows as latest (one carries why_selected).
  api.getRanked.mockResolvedValue(latestPage1)
})

afterEach(() => {
  cleanup()
  observeTopics([]) // the topic options are module state, not component state
  vi.clearAllMocks()
})

describe('FeedFilters (the shared bar, UX-02/UX-05)', () => {
  function renderBar(entry: string) {
    return render(
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route
            path="/f"
            element={<><FeedFilters sources={sources.sources as SourceInfo[]} /><LocationProbe /></>}
          />
        </Routes>
      </MemoryRouter>,
    )
  }

  it('writes the section, form and topic filters to the URL', async () => {
    observeTopics(['open_weights', 'inference'])
    renderBar('/f')
    await userEvent.click(screen.getByTestId('filter-section-voices'))
    expect(screen.getByTestId('location').textContent).toBe('/f?section=voices')

    await userEvent.selectOptions(screen.getByTestId('filter-form'), 'opinion')
    expect(screen.getByTestId('location').textContent).toBe('/f?section=voices&form=opinion')

    // topic options come from the tags of the stories actually on the page (snake_case in the URL)
    const select = screen.getByTestId('filter-topic')
    await within(select).findByRole('option', { name: 'Open weights' })
    await userEvent.selectOptions(select, 'open_weights')
    expect(screen.getByTestId('location').textContent).toBe('/f?section=voices&form=opinion&topic=open_weights')
  })

  it('keeps the active topic as an option while the filtered list is empty', async () => {
    renderBar('/f?topic=open_weights')
    const select = screen.getByTestId('filter-topic') as HTMLSelectElement
    expect(select.value).toBe('open_weights')
    expect(within(select).getByRole('option', { name: 'Open weights' })).toBeTruthy()
  })

  it('clears every filter back to a bare URL', async () => {
    renderBar('/f?section=voices&form=opinion')
    await userEvent.click(screen.getByTestId('clear-filters'))
    expect(screen.getByTestId('location').textContent).toBe('/f')
  })

  it('lists the sources it was given', async () => {
    renderBar('/f')
    const select = screen.getByTestId('filter-source') as HTMLSelectElement
    await within(select).findByRole('option', { name: 'Example Lab Blog' })
    await userEvent.selectOptions(select, 'example-lab-blog')
    expect(screen.getByTestId('location').textContent).toBe('/f?source=example-lab-blog')
  })
})

describe('/sources', () => {
  it('shows the method blocks, rights chips and methodology from the source list', async () => {
    api.getSources.mockResolvedValue(sources)
    renderAt('/sources', '/sources', <SourcesPage />)
    const table = await screen.findByTestId('sources-table')
    // D-036 §7: the four method blocks moved above the table, and the sampling caveat moved into them
    const methods = screen.getByTestId('methodology')
    expect(methods.textContent).toContain('What we monitor')
    expect(methods.textContent).toContain('not a representative sample')
    expect(screen.queryByTestId('sources-note')).toBeNull()
    // rights_mode → the chip label (D-038: a source is either published in full or not at all)
    expect(within(table).getByTestId('source-row-example-lab-blog').textContent).toContain('Full translation')
    expect(within(table).getByTestId('source-row-demo-community').textContent).toContain('Not published')
    expect(within(table).getByTestId('source-row-prototype-weekly').textContent).toContain('Full translation')
    expect(within(table).getByTestId('source-status-demo-community').textContent).toContain('Having trouble')
    // methodology rendered as plain text: heading from '## ' line, no raw markdown
    expect(screen.getByTestId('methodology').textContent).toContain('How items are selected')
    expect(screen.getByTestId('methodology').textContent).not.toContain('##')
  })
})

describe('/search', () => {
  it('submits the query to the URL and renders glossary hits and snippets', async () => {
    api.search.mockResolvedValue(searchRes)
    renderAt('/search', '/search', <SearchPage />)
    await screen.findByTestId('search-tips') // empty query → tips

    await userEvent.type(screen.getByTestId('search-input'), '推理')
    await userEvent.click(screen.getByTestId('search-go'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/search?q=%E6%8E%A8%E7%90%86'))
    expect(api.search).toHaveBeenCalledWith('推理', null)

    const hit = await screen.findByTestId('glossary-hit-tui-li')
    expect(hit.textContent).toContain('推理')
    expect(hit.textContent).toContain('tuīlǐ')
    expect(hit.textContent).toContain('inference')
    expect(hit.querySelector('a')?.getAttribute('href')).toBe('/glossary/tui-li')
    expect(screen.getAllByTestId('story-row').length).toBe(2)
    expect(screen.getByText(/memory, not FLOPs/)).toBeTruthy() // snippet rendered as plain text
    expect(screen.getByTestId('search-note').textContent).toContain(
      'Full text is searched only where we publish it.',
    )
  })

  it('says there are no results', async () => {
    api.search.mockResolvedValue({ items: [], next_cursor: null, glossary: [] })
    renderAt('/search?q=%E6%97%A0', '/search', <SearchPage />)
    expect((await screen.findByTestId('search-no-results')).textContent).toBe('No results for “无”.')
  })
})
