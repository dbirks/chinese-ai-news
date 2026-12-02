// The Voices quote jump (D-034): a verbatim quote on a /voices card opens the article at that very
// sentence. All of the tricky part — matching a sentence that is split over several text nodes by the
// annotation buttons, in the English layer only, with the typographic quote marks folded away — is
// tested here as a pure function over a DOM that looks like ReadingView's output. The page-side half
// says what the card hands over: the quote as router state for a quotation, nothing for a summary.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { StoryCard } from '../../api/types'
import { findQuoteRange, normalise, quoteFromState } from './QuoteHighlight'
import { VoicesPage } from '../../pages/VoicesPage'

const api = vi.hoisted(() => ({ getVoices: vi.fn() }))
vi.mock('../../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/feeds')>()),
  ...api,
}))

/** One paragraph of the reading column, shaped like ReadingView/AnnotatedText render it. */
function readingView(...paragraphs: ReactNode[]) {
  return render(
    <div data-testid="reading-view">
      {paragraphs.map((p, index) => (
        <div key={index} data-segment-id={`s${index}`} data-kind="p">
          {p}
        </div>
      ))}
    </div>,
  )
}

/** English text with an annotation trigger in the middle: the sentence is three text nodes, not one. */
function annotatedParagraph() {
  return (
    <p>
      <span data-segment-id="s0" lang="en">
        The sample lab says{' '}
        <button type="button" aria-haspopup="dialog">
          memory bandwidth
        </button>{' '}
        is the wall, not raw compute.
      </span>
    </p>
  )
}

function root(): Element {
  return screen.getByTestId('reading-view')
}

describe('normalise', () => {
  it('folds typographic quotes and collapses whitespace, but keeps case', () => {
    expect(normalise('“The  weights\ttell me everything.”')).toBe('"The weights tell me everything."')
    expect(normalise("it’s here")).toBe("it's here")
    expect(normalise('  A   B ')).toBe('A B')
    expect(normalise('The AND the')).toBe('The AND the')
  })
})

describe('findQuoteRange', () => {
  it('finds a sentence that the annotation buttons split over several text nodes', () => {
    readingView(annotatedParagraph())
    const range = findQuoteRange(root(), 'The sample lab says memory bandwidth is the wall, not raw compute.')
    expect(range).not.toBeNull()
    expect(normalise(range!.toString())).toBe(
      'The sample lab says memory bandwidth is the wall, not raw compute.',
    )
    // The range starts and ends inside the text nodes, not on the element boundaries.
    expect(range!.startContainer.nodeType).toBe(Node.TEXT_NODE)
    expect(range!.endContainer.nodeType).toBe(Node.TEXT_NODE)
  })

  it('matches a stored curly quote against straight text and the other way round', () => {
    readingView(
      <p>
        <span data-segment-id="s0" lang="en">
          She said &quot;the weights tell me everything&quot; and meant it.
        </span>
      </p>,
    )
    expect(findQuoteRange(root(), '“the weights tell me everything”')).not.toBeNull()
  })

  it('matches a straight-typed quote against curly marks in the text', () => {
    readingView(
      <p>
        <span data-segment-id="s0" lang="en">
          She said “the weights tell me everything” and meant it.
        </span>
      </p>,
    )
    expect(findQuoteRange(root(), '"the weights tell me everything"')).not.toBeNull()
  })

  it('falls back to the first sixty characters when the tail no longer matches', () => {
    readingView(
      <p>
        <span data-segment-id="s0" lang="en">
          Sample sentence that goes on until the published translation ends here.
        </span>
      </p>,
    )
    const quote =
      'Sample sentence that goes on until the published translation ends here, and then the card keeps quoting.'
    const range = findQuoteRange(root(), quote)
    expect(range).not.toBeNull()
    // Sixty characters of the quote is all the reader is walked to — the highlight stops there.
    expect(range!.toString()).toBe(quote.slice(0, 60))
  })

  it('says nothing when the translation does not hold the sentence', () => {
    readingView(annotatedParagraph())
    expect(findQuoteRange(root(), 'A sentence nobody wrote.')).toBeNull()
  })

  it('an empty quote matches nothing', () => {
    readingView(annotatedParagraph())
    expect(findQuoteRange(root(), '   ')).toBeNull()
  })

  it('never pulses the Chinese original', () => {
    readingView(
      <p lang="zh-Hans">
        <span data-segment-id="s0" lang="zh-Hans">
          示例文字：显存带宽是瓶颈。
        </span>
      </p>,
    )
    expect(findQuoteRange(root(), '显存带宽是瓶颈。')).toBeNull()
  })

  it('skips the gloss of an open annotation card', () => {
    readingView(
      <p>
        <span data-segment-id="s0" lang="en">
          The sample lab ships weights.
          <span role="dialog">
            <button type="button">weights</button>
            <p>Sample gloss: weights, in the model sense.</p>
          </span>
        </span>
      </p>,
    )
    // The card text contains "weights, in the model sense" — a sentence of its own that must not be
    // mistaken for the article text.
    expect(findQuoteRange(root(), 'weights, in the model sense')).toBeNull()
    expect(findQuoteRange(root(), 'The sample lab ships weights.')).not.toBeNull()
  })
})

describe('quoteFromState', () => {
  it('reads only the one key the Voices card writes', () => {
    expect(quoteFromState({ highlightQuote: ' A line. ' })).toBe(' A line. ')
    expect(quoteFromState({ highlightQuote: '  ' })).toBeNull()
    expect(quoteFromState(null)).toBeNull()
    expect(quoteFromState('A line.')).toBeNull()
    expect(quoteFromState({})).toBeNull()
  })
})

// ── the card side: what /voices hands to the article ─────────────────────────

function story(id: string, over: Partial<StoryCard> = {}): StoryCard {
  return {
    id,
    title_en: `Sample story ${id}`,
    title_zh: null,
    source: {
      id: 'example-lab',
      name: 'Example Lab Blog',
      name_zh: null,
      source_type: 'independent_blog',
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

const page = (items: StoryCard[]): { items: StoryCard[]; next_cursor: null } => ({
  items,
  next_cursor: null,
})

/** Where the click landed, printed as the state it came with. */
function ArrivalProbe() {
  const location = useLocation()
  const state = location.state as { highlightQuote?: string } | null
  return (
    <div data-testid="arrival">
      {JSON.stringify({ path: location.pathname, quote: state?.highlightQuote ?? null })}
    </div>
  )
}

function renderVoices() {
  return render(
    <MemoryRouter initialEntries={['/voices']}>
      <Routes>
        <Route path="/voices" element={<VoicesPage />} />
        <Route path="/a/:id" element={<ArrivalProbe />} />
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

describe('/voices quote card', () => {
  it('hands its quote to the article page as router state', async () => {
    api.getVoices.mockResolvedValue(
      page([story('q1', { pull_quote: 'The weights tell me everything.' })]),
    )
    renderVoices()
    await screen.findByTestId('voice-quote-q1')
    await userEvent.click(screen.getByTestId('voice-link-q1'))
    expect((await screen.findByTestId('arrival')).textContent).toContain(
      JSON.stringify({ path: '/a/q1', quote: 'The weights tell me everything.' }),
    )
  })

  it('a summary card — no pull_quote — hands over nothing', async () => {
    api.getVoices.mockResolvedValue(page([story('s1')]))
    renderVoices()
    await screen.findByTestId('voice-summary-s1')
    await userEvent.click(screen.getByTestId('voice-link-s1'))
    expect((await screen.findByTestId('arrival')).textContent).toContain(
      JSON.stringify({ path: '/a/s1', quote: null }),
    )
  })
})

describe('mergeLines', () => {
  it('unions the rects of one visual line so overlapping boxes never double the yellow', async () => {
    const { mergeLines } = await import('./QuoteHighlight')
    const lines = mergeLines([
      { left: 100, top: 10, width: 50, height: 20 },
      { left: 150, top: 11, width: 30, height: 19 }, // an annotation button on the same line
      { left: 0, top: 40, width: 200, height: 20 },
      { left: 0, top: 70, width: 0, height: 20 }, // empty rect dropped
    ])
    // real browser rects keep their fields on the prototype; they must survive the merge
    const proto = { get left() { return 5 }, get top() { return 6 }, get width() { return 7 }, get height() { return 8 } }
    expect(mergeLines([Object.create(proto)])).toEqual([{ left: 5, top: 6, width: 7, height: 8 }])
    expect(lines).toEqual([
      { left: 100, top: 10, width: 80, height: 20 },
      { left: 0, top: 40, width: 200, height: 20 },
    ])
  })
})
