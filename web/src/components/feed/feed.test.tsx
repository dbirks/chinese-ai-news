// Feed pages on synthetic fixture data (filters → URL, ranked view + selection
// reasons, cursor pagination, honest empty/error states, voices attribution,
// sources rights wording).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { Page, StoryCard } from '../../api/types'
import latestJson from '../../api/fixtures/latest.json'
import voicesJson from '../../api/fixtures/voices.json'
import sourcesJson from '../../api/fixtures/sources.json'
import searchJson from '../../api/fixtures/search.json'
import personJson from '../../api/fixtures/person.json'
import { ApiError } from '../../api/client'
import { LatestPage } from '../../pages/LatestPage'
import { TopPage } from '../../pages/TopPage'
import { VoicesPage } from '../../pages/VoicesPage'
import { SourcesPage } from '../../pages/SourcesPage'
import { SearchPage } from '../../pages/SearchPage'
import { PeoplePage } from '../../pages/PeoplePage'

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
const latestPage2: Page<StoryCard> = {
  items: [(latestJson as Page<StoryCard>).items[0]],
  next_cursor: null,
}

/** Latest with one snake_case topic added, so the topic label conversion is exercised. */
function withTopic(page: Page<StoryCard>, topic: string): Page<StoryCard> {
  const [first, ...rest] = page.items
  return { ...page, items: [{ ...first, topics: [...first.topics, topic] }, ...rest] }
}

const topicPage = withTopic(latestPage1, 'open_weights')
const voices = voicesJson as Page<StoryCard>
const sources = sourcesJson as { sources: unknown[]; methodology_md: string }
const searchRes = searchJson as { items: StoryCard[] & { snippet: string }[]; next_cursor: null; glossary: unknown[] }
const person = personJson as { articles: StoryCard[] } & Record<string, unknown>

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
  vi.clearAllMocks()
})

describe('/latest', () => {
  it('writes the section filter to the URL and refetches', async () => {
    api.getLatest.mockResolvedValue(latestPage1)
    renderAt('/latest', '/latest', <LatestPage />)
    await screen.findByTestId('story-list')

    await userEvent.click(screen.getByTestId('filter-section-voices'))
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe('/latest?section=voices'),
    )
    expect(api.getLatest).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: 'voices' }),
    )
  })

  it('writes the form filter through the select', async () => {
    api.getLatest.mockResolvedValue(latestPage1)
    renderAt('/latest', '/latest', <LatestPage />)
    await screen.findByTestId('story-list')
    await userEvent.selectOptions(screen.getByTestId('filter-form'), 'opinion')
    expect(screen.getByTestId('location').textContent).toBe('/latest?form=opinion')
  })

  it('clears filters back to a bare /latest', async () => {
    api.getLatest.mockResolvedValue(latestPage1)
    renderAt('/latest?section=voices', '/latest', <LatestPage />)
    await screen.findByTestId('story-list')
    await userEvent.click(screen.getByTestId('clear-filters'))
    expect(screen.getByTestId('location').textContent).toBe('/latest')
  })

  it('appends the next cursor page on Load more, then says the feed ended', async () => {
    api.getLatest.mockResolvedValueOnce(latestPage1).mockResolvedValueOnce(latestPage2)
    renderAt('/latest', '/latest', <LatestPage />)
    await screen.findByTestId('story-list')
    expect(screen.getByTestId('load-more')).toBeTruthy()
    expect(screen.getAllByTestId('story-row').length).toBe(latestPage1.items.length)

    await userEvent.click(screen.getByTestId('load-more'))
    await waitFor(() =>
      expect(screen.getAllByTestId('story-row').length).toBe(latestPage1.items.length + latestPage2.items.length),
    )
    expect(api.getLatest).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: 'Y3Vyc29yLXBhZ2UtMg' }))
    expect(screen.queryByTestId('load-more')).toBeNull()
    expect(screen.getByTestId('feed-end').textContent).toBe("That's everything.")
  })

  it('shows the quiet-day message when there are no stories and no filters', async () => {
    api.getLatest.mockResolvedValue({ items: [], next_cursor: null })
    renderAt('/latest', '/latest', <LatestPage />)
    expect((await screen.findByTestId('feed-empty')).textContent).toBe(
      'No new stories yet. Sources are checked about every hour.',
    )
  })

  it('shows the filtered-empty message when filters are set', async () => {
    api.getLatest.mockResolvedValue({ items: [], next_cursor: null })
    renderAt('/latest?section=voices&form=opinion', '/latest', <LatestPage />)
    expect((await screen.findByTestId('feed-empty')).textContent).toBe('Nothing matches these filters.')
  })

  it('shows an error with Retry and refetches', async () => {
    api.getLatest.mockRejectedValue(new ApiError(500, {}))
    renderAt('/latest', '/latest', <LatestPage />)
    await waitFor(() => expect(api.getLatest).toHaveBeenCalled())
    await screen.findByTestId('feed-error', {}, { timeout: 2000 })
    api.getLatest.mockResolvedValue(latestPage1)
    await userEvent.click(screen.getByTestId('feed-retry'))
    await screen.findByTestId('story-list')
    expect(screen.queryByTestId('feed-error')).toBeNull()
  })

  it('shows the mono time column, both ages and the mode chip on a row', async () => {
    api.getLatest.mockResolvedValue(latestPage1)
    renderAt('/latest', '/latest', <LatestPage />)
    await screen.findByTestId('story-list')
    const meta = screen.getAllByText(/published .* · found /)[0].textContent ?? ''
    expect(meta).toContain('found')
    expect(screen.getAllByTestId('mode-chip').length).toBeGreaterThan(0)
    // the archival story carries no publish time → "—" in the time column + archive chip
    expect(screen.getByTestId('archival-chip').textContent).toBe('archive')
  })

  it('does not claim a selection reason on the chronological list', async () => {
    api.getLatest.mockResolvedValue(latestPage1) // one fixture row does carry why_selected
    renderAt('/latest', '/latest', <LatestPage />)
    await screen.findByTestId('story-list')
    expect(screen.queryAllByTestId('story-why')).toEqual([])
  })

  it('links to the ranked view from the description', async () => {
    api.getLatest.mockResolvedValue(latestPage1)
    renderAt('/latest', '/latest', <LatestPage />)
    const link = await screen.findByTestId('ranked-link')
    expect(link.getAttribute('href')).toBe('/top')
  })

  it('offers the topics of the loaded stories and writes ?topic=', async () => {
    api.getLatest.mockResolvedValue(topicPage)
    renderAt('/latest', '/latest', <LatestPage />)
    await screen.findByTestId('story-list')
    const select = screen.getByTestId('filter-topic')
    // snake_case tag in the URL, human words on screen
    await within(select).findByRole('option', { name: 'Open weights' })
    await userEvent.selectOptions(select, 'open_weights')
    expect(screen.getByTestId('location').textContent).toBe('/latest?topic=open_weights')
    expect(api.getLatest).toHaveBeenLastCalledWith(expect.objectContaining({ topic: 'open_weights' }))
  })

  it('keeps an active topic visible in the select while the filtered list is empty', async () => {
    api.getLatest.mockResolvedValue({ items: [], next_cursor: null })
    renderAt('/latest?topic=open_weights', '/latest', <LatestPage />)
    await screen.findByTestId('feed-empty')
    const select = screen.getByTestId('filter-topic') as HTMLSelectElement
    expect(select.value).toBe('open_weights')
    expect(within(select).getByRole('option', { name: 'Open weights' })).toBeTruthy()
  })
})

describe('/top', () => {
  it('states the ranking basis and shows each row\u2019s selection reason', async () => {
    api.getRanked.mockResolvedValue(latestPage1)
    renderAt('/top', '/top', <TopPage />)
    await screen.findByTestId('story-list')

    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Top stories')
    expect(screen.getByTestId('top-page').textContent).toContain(
      'Ranked by depth, originality and relevance over the last week — not by popularity.',
    )

    // only the sample lead story carries a reason, and it reads as a sentence
    const whys = screen.getAllByTestId('story-why')
    expect(whys.length).toBe(1)
    expect(whys[0].textContent).toContain("Why it's here: Sample fixture:")
    expect(api.getRanked).toHaveBeenCalledWith(expect.objectContaining({ topic: null, section: null }))
  })

  it('filters the ranked list with the same bar and URL params', async () => {
    api.getRanked.mockResolvedValue(topicPage)
    renderAt('/top', '/top', <TopPage />)
    await screen.findByTestId('story-list')

    await userEvent.click(screen.getByTestId('filter-section-voices'))
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe('/top?section=voices'),
    )
    expect(api.getRanked).toHaveBeenLastCalledWith(expect.objectContaining({ section: 'voices' }))

    const select = screen.getByTestId('filter-topic')
    await within(select).findByRole('option', { name: 'Open weights' })
    await userEvent.selectOptions(select, 'open_weights')
    expect(screen.getByTestId('location').textContent).toBe('/top?section=voices&topic=open_weights')
    expect(api.getRanked).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: 'voices', topic: 'open_weights' }),
    )
  })

  it('says so when nothing is ranked yet, without inventing reasons', async () => {
    api.getRanked.mockResolvedValue({ items: [], next_cursor: null })
    renderAt('/top', '/top', <TopPage />)
    expect((await screen.findByTestId('feed-empty')).textContent).toBe(
      'Nothing has been ranked yet. Stories are scored as they are processed.',
    )
  })
})

describe('/voices', () => {
  it('shows each row\u2019s author prominently ("{author} in {source}")', async () => {
    api.getVoices.mockResolvedValue(voices)
    renderAt('/voices', '/voices', <VoicesPage />)
    await screen.findByTestId('story-list')
    const author = screen.getAllByTestId('story-author')[0]
    expect(author.textContent).toBe('Sample Columnist in 示例社区')
  })
})

describe('/sources', () => {
  it('shows the sampling caveat and rights wording in words', async () => {
    api.getSources.mockResolvedValue(sources)
    renderAt('/sources', '/sources', <SourcesPage />)
    const table = await screen.findByTestId('sources-table')
    expect(screen.getByTestId('sources-caveat').textContent).toContain(
      'They are not a representative sample of Chinese-language opinion; mainland sources operate under censorship and other constraints.',
    )
    expect(within(table).getByTestId('source-row-example-lab-blog').textContent).toContain('summaries and links')
    expect(within(table).getByTestId('source-row-demo-community').textContent).toContain('links only')
    expect(within(table).getByTestId('source-row-prototype-weekly').textContent).toContain('full translations')
    expect(within(table).getByTestId('source-row-sample-engineer-notes').textContent).toContain('unknown') // region null
    expect(within(table).getByTestId('source-status-demo-community').textContent).toContain('Having trouble')
    // methodology rendered as plain text: heading from '## ' line, no raw markdown
    expect(screen.getByTestId('methodology').textContent).toContain('How we choose sources')
    expect(screen.getByTestId('methodology').textContent).not.toContain('##')
    expect(within(table).getByTestId('source-home-demo-community')).toBeTruthy()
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

describe('/people/:id', () => {
  it('shows the not-found copy for a missing profile', async () => {
    api.getPerson.mockResolvedValue(null)
    renderAt('/people/ghost', '/people/:id', <PeoplePage />)
    expect((await screen.findByTestId('people-404')).textContent).toBe(
      "We don't have a profile for this person.",
    )
  })

  it('shows roles with as-of dates and the unreviewed note', async () => {
    api.getPerson.mockResolvedValue(person)
    renderAt('/people/sample-person-1', '/people/:id', <PeoplePage />)
    await screen.findByTestId('people-page')
    expect(screen.getByTestId('person-unreviewed').textContent).toContain(
      "This profile hasn't been reviewed by an editor yet.",
    )
    expect(screen.getByTestId('role-0').textContent).toContain('chief scientist · Example Lab')
    expect(screen.getByTestId('role-0').textContent).toContain('as of 2026-11-01')
    expect(screen.getAllByTestId('story-row').length).toBe(person.articles.length)
  })
})
