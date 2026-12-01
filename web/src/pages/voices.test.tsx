// /voices (D-033 §Voices, "1a watermark" cards): a verbatim pull quote may be drawn as a quotation with
// the huge ” behind it; without one the card shows the first summary bullet in the same italic voice and no
// quote mark. Every card is attributed and links to the article; paging and the honest states stay.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { Page, StoryCard } from '../api/types'
import { ApiError } from '../api/client'
import { VoicesPage, authorLine, quoteText, roleLine, summaryText } from './VoicesPage'

// Keep the real useFeed; mock only the network-shaped fetchers.
const api = vi.hoisted(() => ({ getVoices: vi.fn() }))
vi.mock('../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/feeds')>()),
  ...api,
}))

function story(id: string, over: Partial<StoryCard> = {}): StoryCard {
  return {
    id,
    title_en: `Sample story ${id}`,
    title_zh: null,
    source: {
      id: 'example-lab',
      name: 'Example Lab Blog',
      name_zh: null,
      source_type: 'blog',
      homepage: 'https://example.org',
    },
    author: 'Sample Author',
    forms: ['opinion'],
    section: 'voices',
    topics: [],
    published_at: new Date(Date.now() - 3_600_000).toISOString(),
    discovered_at: new Date(Date.now() - 3_600_000).toISOString(),
    is_archival: false,
    teaser: ['Sample bullet for the summary line.'],
    mode: 'full',
    original_url: 'https://example.org/sample',
    why_selected: null,
    score: null,
    dither_seed: 1,
    ...over,
  }
}

const page = (items: StoryCard[], next_cursor: string | null = null): Page<StoryCard> => ({ items, next_cursor })

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{`${loc.pathname}${loc.search}`}</div>
}

function renderAt(entry = '/voices') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/voices" element={<>{<VoicesPage />}<LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  api.getVoices.mockResolvedValue(page([]))
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('card copy helpers', () => {
  it('only treats pull_quote as a quotation', () => {
    expect(quoteText(story('a', { pull_quote: '  A verbatim line.  '}))).toBe('A verbatim line.')
    expect(quoteText(story('b', { pull_quote: '   '}))).toBeNull()
    expect(quoteText(story('c'))).toBeNull()
  })

  it('falls back to the first teaser bullet as a summary', () => {
    expect(summaryText(story('a'))).toBe('Sample bullet for the summary line.')
    expect(summaryText(story('b', { teaser: [] }))).toBeNull()
  })

  it('attributes to the author, and to the source when the piece carries no byline', () => {
    expect(authorLine(story('a'))).toBe('— Sample Author')
    expect(authorLine(story('b', { author: null }))).toBe('— Example Lab Blog')
    expect(authorLine(story('c', { author: null, source: { ...story('c').source, name: '' } }))).toBeNull()
  })

  it('shows the stated role, else the source name; never a second copy of the byline', () => {
    expect(roleLine(story('a', { author_role: 'Engineer, sample column' }))).toBe('Engineer, sample column')
    expect(roleLine(story('b'))).toBe('Example Lab Blog')
    expect(roleLine(story('c', { author: null }))).toBeNull()
  })
})

describe('/voices cards', () => {
  it('draws a pull quote as a quotation: the quote text, the watermark, the byline and the linked title', async () => {
    api.getVoices.mockResolvedValue(page([story('q1', { pull_quote: 'Nobody on my team could say what we were paying for.', author_role: 'Engineer, sample column' })]))
    renderAt()
    const card = await screen.findByTestId('voice-card-q1')
    expect(card.textContent).toContain('Nobody on my team could say what we were paying for.')
    expect(card.querySelector('[data-testid="voice-quote-q1"]')).toBeTruthy()
    expect(card.querySelector('[data-testid="voice-summary-q1"]')).toBeNull()
    // the ” watermark exists only behind a real quotation
    const mark = card.querySelector('[data-testid="voice-mark-q1"]')
    expect(mark?.textContent).toBe('\u201d')
    expect(card.textContent).toContain('— Sample Author')
    expect(card.textContent).toContain('Engineer, sample column')
    const link = screen.getByTestId('voice-link-q1')
    expect(link.getAttribute('href')).toBe('/a/q1')
    expect(link.textContent).toContain('Sample story q1')
    // D-034: the card's arrow is the shared svg icon, never a typed "→"
    expect(link.querySelector('svg')).toBeTruthy()
    expect(link.textContent).not.toMatch(/[\u2192\u2794\u00bb]/)
  })

  it('shows the first summary bullet in the same voice, labelled as ours, with no watermark', async () => {
    api.getVoices.mockResolvedValue(page([story('s1')]))
    renderAt()
    const card = await screen.findByTestId('voice-card-s1')
    const line = card.querySelector('[data-testid="voice-summary-s1"]')
    expect(line?.textContent).toBe('Sample bullet for the summary line.')
    expect(card.querySelector('[data-testid="voice-quote-s1"]')).toBeNull()
    expect(card.querySelector('[data-testid^="voice-mark-"]')).toBeNull() // no ” behind a summary
    expect(card.textContent).toContain('In short') // the reading page's own TL;DR words
    expect(card.textContent).not.toContain('\u201c')
    expect(card.textContent).not.toContain('\u201d')
  })

  it('gives a verbatim quote no label at all', async () => {
    api.getVoices.mockResolvedValue(page([story('q1', { pull_quote: 'A verbatim sentence.' })]))
    renderAt()
    const card = await screen.findByTestId('voice-card-q1')
    expect(card.textContent).not.toContain('In short')
  })

  it('still attributes a card with nothing to quote', async () => {
    api.getVoices.mockResolvedValue(page([story('n1', { teaser: [], mode: 'link_only' })]))
    renderAt()
    const card = await screen.findByTestId('voice-card-n1')
    expect(card.querySelector('[data-testid="voice-quote-n1"]')).toBeNull()
    expect(card.querySelector('[data-testid="voice-summary-n1"]')).toBeNull()
    expect(card.textContent).toContain('— Sample Author')
    expect(card.textContent).toContain('Sample story n1')
  })

  it('renders one card per story', async () => {
    api.getVoices.mockResolvedValue(page([story('a'), story('b'), story('c')]))
    renderAt()
    await screen.findByTestId('voice-card-a')
    expect(screen.getAllByTestId(/^voice-card-/)).toHaveLength(3)
  })
})

describe('/voices states and paging', () => {
  it('says so when there is nothing yet, and when a filter is to blame', async () => {
    api.getVoices.mockResolvedValue(page([]))
    renderAt('/voices')
    expect((await screen.findByTestId('feed-empty')).textContent).toBe(
      'No new voices yet. Sources are checked about every hour.',
    )
    cleanup()

    api.getVoices.mockResolvedValue(page([]))
    renderAt('/voices?form=opinion')
    expect((await screen.findByTestId('feed-empty')).textContent).toBe('Nothing matches these filters.')
    // the filter still travels to the API (UX-05)
    expect(api.getVoices).toHaveBeenLastCalledWith(expect.objectContaining({ form: 'opinion', cursor: null }))
  })

  it('loads the next page and reports the end', async () => {
    api.getVoices
      .mockResolvedValueOnce(page([story('a')], 'cursor-2'))
      .mockResolvedValueOnce(page([story('b')], null))
    renderAt()
    await screen.findByTestId('voice-card-a')
    await userEvent.click(screen.getByTestId('load-more'))
    await waitFor(() => expect(screen.getByTestId('voice-card-b')).toBeTruthy())
    expect(api.getVoices).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: 'cursor-2' }))
    expect(screen.getByTestId('feed-end').textContent).toBe("That's everything.")
  })

  it('offers a retry when the list cannot load', async () => {
    api.getVoices.mockRejectedValue(new ApiError(500, null))
    renderAt()
    await screen.findByTestId('feed-error')
    api.getVoices.mockResolvedValue(page([story('ok')]))
    await userEvent.click(screen.getByTestId('feed-retry'))
    await waitFor(() => expect(screen.getByTestId('voice-card-ok')).toBeTruthy())
  })

  it('shows the page band with the design sub-line and one h1', async () => {
    api.getVoices.mockResolvedValue(page([story('a')]))
    renderAt()
    const band = await screen.findByTestId('page-band')
    expect(band.querySelector('h1')?.textContent).toBe('Voices')
    expect(band.textContent).toContain('Essays, opinion, interviews, and personal writing.')
    expect(document.querySelectorAll('h1')).toHaveLength(1)
    // card titles are h2s, so the reading order stays honest
    expect(screen.getByTestId('voice-card-a').querySelector('h2')?.textContent).toContain('Sample story a')
  })
})
