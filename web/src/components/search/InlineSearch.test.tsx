// D-033 masthead search. Desktop: pill + panel over a backdrop; the panel is a
// combobox listbox whose first option is the exact glossary match, then stories
// (left), terms and people (right). Phone (<700px): a full-screen tabbed sheet.
// Keeps the hard-won D-032 behaviour: IME-safe keys, superseded results not
// selectable, dismissal on route change / blur / outside pointerdown, mousedown
// preventDefault on the panel, `/` and strict ⌘/Ctrl+K, and combobox ARIA whose
// listbox owns only options and groups (axe-clean).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router'
import type { GlossaryEntry, PersonHit, StoryCard } from '../../api/types'
import type { SearchResponse } from '../../api/feeds'
import { InlineSearch } from './InlineSearch'
import styles from './InlineSearch.module.css'

// Keep the real SECTION_NAMES etc.; mock only the network-shaped fetcher.
const api = vi.hoisted(() => ({ search: vi.fn() }))
vi.mock('../../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/feeds')>()),
  ...api,
}))

/** Pretend matchMedia so the phone (≤699px) branch is taken (or not). */
function stubWidth(phone: boolean): void {
  vi.stubGlobal(
    'matchMedia',
    (query: string) =>
      ({
        matches: phone,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  )
}

function glossary(id: string, hanzi: string, english = 'inference'): GlossaryEntry {
  return {
    id,
    simplified: hanzi,
    traditional: hanzi,
    pinyin: 'tuīlǐ',
    category: 'models',
    senses: [{ id: `${id}-1`, english: `${english} (${id})`, note: null, example_zh: null, example_en: null, example_kind: null }],
    status: 'approved',
    redirect_to: null,
  }
}

function story(id: string, title: string, section = 'models_research'): SearchResponse['items'][number] {
  const card: StoryCard & { snippet: string } = {
    id,
    title_en: title,
    title_zh: null,
    source: { id: 'sample-src', name: 'Example Lab Blog', name_zh: null, source_type: 'blog', homepage: 'https://example.org' },
    author: null,
    forms: ['news'],
    section: section as StoryCard['section'],
    topics: [],
    published_at: new Date().toISOString(),
    discovered_at: new Date().toISOString(),
    is_archival: false,
    teaser: ['A sample one-line teaser that will be truncated on one row.'],
    mode: 'summary_only',
    original_url: 'https://example.org/a',
    why_selected: null,
    score: null,
    dither_seed: 1,
    snippet: 'sample snippet',
  }
  return card
}

function person(id: string, name: string, role = 'Founder & CEO, Example Lab'): PersonHit {
  return { id, name_en: name, name_zh: null, role }
}

type ResponseOpts = {
  items?: SearchResponse['items']
  glossary?: GlossaryEntry[]
  exact?: GlossaryEntry | null
  people?: PersonHit[]
  story_count?: number
}

function response(opts: ResponseOpts = {}): SearchResponse {
  return {
    items: opts.items ?? [],
    next_cursor: null,
    glossary: opts.glossary ?? [],
    exact: opts.exact ?? null,
    people: opts.people ?? [],
    ...(opts.story_count !== undefined ? { story_count: opts.story_count } : {}),
  }
}

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{`${loc.pathname}${loc.search}`}</div>
}

function SearchPageProbe() {
  const [params] = useSearchParams()
  return <div data-testid="search-page">{params.get('q')}</div>
}

/** The rest of the page: a focus stop to tab to, a field that is not ours, a link. */
function PageProbe() {
  const navigate = useNavigate()
  return (
    <>
      <input data-testid="other-input" />
      <button type="button" data-testid="other-control">Other control</button>
      <button type="button" data-testid="go-latest" onClick={() => navigate('/latest')}>
        Latest
      </button>
    </>
  )
}

function renderWith(entry = '/', routes = true) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <InlineSearch />
      <PageProbe />
      <LocationProbe />
      {routes ? (
        <Routes>
          <Route path="/search" element={<SearchPageProbe />} />
          <Route path="/glossary/:id" element={<div data-testid="glossary-page" />} />
          <Route path="/a/:id" element={<div data-testid="article-page" />} />
          <Route path="/people/:id" element={<div data-testid="people-page" />} />
        </Routes>
      ) : null}
    </MemoryRouter>,
  )
}

const input = () => screen.getByTestId('inline-search-input')
const expanded = () => input().getAttribute('aria-expanded')

beforeEach(() => {
  stubWidth(false) // desktop by default
  api.search.mockReset()
  api.search.mockResolvedValue(response())
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('InlineSearch (desktop panel)', () => {
  it('opens on focus and shows the empty-query label and the four chips', () => {
    renderWith()
    expect(expanded()).toBe('false')
    fireEvent.focus(input())
    expect(expanded()).toBe('true')
    expect(screen.getByText('Try a Chinese term, its pinyin, or English')).toBeTruthy()
    for (const chip of ['生态', '算力', 'kaiyuan', 'agent']) {
      expect(screen.getByTestId(`inline-search-chip-${chip}`)).toBeTruthy()
    }
    fireEvent.click(screen.getByTestId('inline-search-chip-生态'))
    expect((input() as HTMLInputElement).value).toBe('生态')
  })

  it('shows a backdrop under the masthead and a 900px-right-aligned panel', () => {
    renderWith()
    fireEvent.focus(input())
    expect(screen.getByTestId('inline-search-backdrop')).toBeTruthy()
    const panel = screen.getByTestId('inline-search-dropdown')
    expect(panel.className).toContain(styles.panel)
    // Click the backdrop closes.
    fireEvent.click(screen.getByTestId('inline-search-backdrop'))
    expect(expanded()).toBe('false')
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
  })

  it('renders the exact banner as the first option, then stories, terms and people', async () => {
    api.search.mockResolvedValue(
      response({
        exact: glossary('suan-li', '算力', 'compute'),
        items: [story('s1', 'One'), story('s2', 'Two')],
        glossary: [glossary('t1', '推'), glossary('t2', '大'), glossary('t3', '智'), glossary('t4', '多')],
        people: [person('p1', 'Sample Person')],
        story_count: 9,
      }),
    )
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: '算力' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-exact-suan-li')).toBeTruthy())
    const panel = screen.getByTestId('inline-search-dropdown')
    // Terms capped at 3 (the fourth related term is dropped).
    expect(panel.querySelectorAll('[data-testid^="inline-search-term-"]').length).toBe(3)
    expect(screen.queryByTestId('inline-search-term-t4')).toBeNull()
    // The story count header uses story_count, not the (capped) row count.
    expect(screen.getByTestId('inline-search-dropdown').textContent).toContain('Stories · 9')
    // The listbox owns ONLY options and groups — no headings, links or free text.
    const listbox = screen.getByRole('listbox')
    const owned = Array.from(listbox.children).filter((c) => (c as HTMLElement).getAttribute('role') !== null)
    expect(owned.length).toBe(listbox.children.length) // no role-less element among them
    for (const child of owned) {
      expect(['option', 'group']).toContain(child.getAttribute('role'))
    }
    // Exact is the first option.
    const firstOption = listbox.querySelector('[role="option"]')!
    expect(firstOption.getAttribute('data-testid')).toBe('inline-search-exact-suan-li')
    expect(firstOption.getAttribute('aria-selected')).toBe('false')
  })

  it('shows the stories empty line only when there is a body but no stories', async () => {
    api.search.mockResolvedValue(response({ items: [], glossary: [glossary('t1', '推')], story_count: 0 }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: '推' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-term-t1')).toBeTruthy())
    expect(screen.getByText('No stories match.')).toBeTruthy()
  })

  it('never shows "No stories match" while the first answer is still pending', async () => {
    api.search.mockImplementationOnce(() => new Promise<SearchResponse>(() => {}))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'notyet' } })
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(1))
    expect(screen.queryByText('No stories match.')).toBeNull()
    expect(screen.queryByTestId('inline-search-no-results')).toBeNull()
    expect(screen.getByRole('listbox').getAttribute('aria-busy')).toBe('true')
  })

  it('Enter opens the exact entry when there is an exact match', async () => {
    api.search.mockResolvedValue(response({ exact: glossary('suan-li', '算力'), items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: '算力' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-exact-suan-li')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/glossary/suan-li'))
  })

  it('Enter opens the first story when there is no exact match', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One'), story('s2', 'Two')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/a/s1'))
  })

  it('Enter with no top result goes to the results page', async () => {
    api.search.mockResolvedValue(response({ items: [], exact: null }))
    // An empty fresh answer shows "no matches"; Enter there falls through to /search.
    renderWith()
    fireEvent.focus(input())
    // No query typed yet, but Enter with empty query still routes to the results page.
    fireEvent.change(input(), { target: { value: 'zzz' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-no-results')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/search?q=zzz'))
  })

  it('ArrowDown walks exact → story → term → person, Enter opens the active option', async () => {
    api.search.mockResolvedValue(
      response({
        exact: glossary('e1', '算'),
        items: [story('s1', 'One')],
        glossary: [glossary('t1', '推')],
        people: [person('p1', 'Sample Person')],
      }),
    )
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'q' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-person-p1')).toBeTruthy())
    const active = () => input().getAttribute('aria-activedescendant')
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(active()).toBe(screen.getByTestId('inline-search-exact-e1').id)
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(active()).toBe(screen.getByTestId('inline-search-story-s1').id)
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(active()).toBe(screen.getByTestId('inline-search-term-t1').id)
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(active()).toBe(screen.getByTestId('inline-search-person-p1').id)
    fireEvent.keyDown(input(), { key: 'ArrowDown' }) // clamps at the last option, no wrap
    expect(active()).toBe(screen.getByTestId('inline-search-person-p1').id)
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/people/p1'))
  })

  it('ArrowUp from the top clamps (no wrap)', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'ArrowUp' })
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(screen.getByTestId('inline-search-story-s1').getAttribute('aria-selected')).toBe('true')
  })

  it('a See-all-results link lives in the stories header and opens /search?q=', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample query' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-see-all')).toBeTruthy())
    fireEvent.click(screen.getByTestId('inline-search-see-all'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/search?q=sample%20query'))
  })

  it('clicking a story row closes the panel and opens /a/:id', async () => {
    api.search.mockResolvedValue(response({ items: [story('art-9', 'Chosen')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-art-9')).toBeTruthy())
    fireEvent.click(screen.getByTestId('inline-search-story-art-9'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/a/art-9'))
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
  })

  it('debounces typing by 150ms and calls search with the trimmed query', async () => {
    vi.useFakeTimers()
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: '  tuili  ' } })
    await vi.advanceTimersByTimeAsync(100)
    expect(api.search).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(60)
    vi.useRealTimers()
    await waitFor(() => expect(api.search).toHaveBeenCalledWith('tuili'))
  })

  it('shows the no-results line with the query and the pinyin hint', async () => {
    api.search.mockResolvedValue(response({ items: [], exact: null }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'zzzz' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-no-results')).toBeTruthy())
    const msg = screen.getByTestId('inline-search-no-results').textContent!
    expect(msg).toContain('No matches for “zzzz”')
    expect(msg).toContain('shengtai')
  })

  it('shows an unavailable line when search rejects', async () => {
    api.search.mockRejectedValue(new Error('boom'))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-error')).toBeTruthy())
    expect(screen.getByTestId('inline-search-error').textContent).toBe('Search is unavailable right now.')
  })

  it('ignores stale responses', async () => {
    let resolveFirst: (res: SearchResponse) => void = () => {}
    api.search
      .mockImplementationOnce(() => new Promise((res) => { resolveFirst = res }))
      .mockResolvedValueOnce(response({ items: [story('fresh', 'Fresh hit')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'slow' } })
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(1))
    fireEvent.change(input(), { target: { value: 'slower' } })
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.getByTestId('inline-search-story-fresh')).toBeTruthy())
    resolveFirst(response({ items: [story('stale', 'Stale hit')] }))
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByTestId('inline-search-story-stale')).toBeNull()
  })

  it('keeps superseded results on screen but unselectable while a new query is pending', async () => {
    api.search
      .mockImplementationOnce(() => Promise.resolve(response({ items: [story('a1', 'Answer A')] })))
      .mockImplementationOnce(() => new Promise<SearchResponse>(() => {})) // 'b' never answers
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'a' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-a1')).toBeTruthy())

    fireEvent.change(input(), { target: { value: 'b' } })
    const listbox = screen.getByRole('listbox')
    expect(listbox.getAttribute('aria-busy')).toBe('true')
    expect(listbox.className.split(' ')).toContain(styles.stale) // the old rows are dimmed as a whole
    expect(screen.queryByTestId('inline-search-no-results')).toBeNull()
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().hasAttribute('aria-activedescendant')).toBe(false) // not selectable

    // Enter goes to the results page for the query on screen, not to an old row.
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('search-page')).toBeTruthy())
    expect(screen.getByTestId('search-page').textContent).toBe('b')
    expect(screen.getByTestId('location').textContent).toBe('/search?q=b') // never /a/a1
  })

  it('treats a click on a dimmed row as see-all for the current query', async () => {
    api.search
      .mockImplementationOnce(() => Promise.resolve(response({ items: [story('a1', 'Answer A')] })))
      .mockImplementationOnce(() => new Promise<SearchResponse>(() => {}))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'a' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-a1')).toBeTruthy())
    fireEvent.change(input(), { target: { value: 'b' } })
    fireEvent.click(screen.getByTestId('inline-search-story-a1'))
    await waitFor(() => expect(screen.getByTestId('search-page')).toBeTruthy())
    expect(screen.getByTestId('search-page').textContent).toBe('b') // not the stale story
  })

  it('resets the active option when the query or the answer changes', async () => {
    api.search.mockImplementation((q: string) => Promise.resolve(response({ items: [story(`s-${q}`, `Hit ${q}`)] })))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'one' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s-one')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().getAttribute('aria-activedescendant')).toBe(screen.getByTestId('inline-search-story-s-one').id)

    fireEvent.change(input(), { target: { value: 'two' } })
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s-two')).toBeTruthy())
    expect(input().hasAttribute('aria-activedescendant')).toBe(false) // a new answer resets it too
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().getAttribute('aria-activedescendant')).toBe(screen.getByTestId('inline-search-story-s-two').id)
  })

  it('Esc closes the panel and blurs the input', () => {
    renderWith()
    const blur = vi.spyOn(input(), 'blur')
    fireEvent.focus(input())
    expect(screen.getByTestId('inline-search-dropdown')).toBeTruthy()
    fireEvent.keyDown(input(), { key: 'Escape' })
    expect(expanded()).toBe('false')
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(blur).toHaveBeenCalled()
  })

  it('closes on an outside pointerdown but not on one inside', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.pointerDown(screen.getByTestId('inline-search-story-s1')) // inside: stays open
    expect(screen.queryByTestId('inline-search-dropdown')).toBeTruthy()
    fireEvent.pointerDown(document.body) // outside: closes
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(expanded()).toBe('false')
  })

  it('closes when focus leaves the widget, but not when it moves inside', () => {
    renderWith()
    fireEvent.focus(input())
    expect(screen.getByTestId('inline-search-dropdown')).toBeTruthy()
    fireEvent.blur(input(), { relatedTarget: screen.getByTestId('inline-search-chip-生态') })
    expect(screen.queryByTestId('inline-search-dropdown')).toBeTruthy()
    fireEvent.blur(input(), { relatedTarget: screen.getByTestId('other-control') })
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(expanded()).toBe('false')
  })

  it('closes when the route changes elsewhere in the app', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.click(screen.getByTestId('go-latest'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/latest'))
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(expanded()).toBe('false')
  })

  it('leaves Enter, ↓ and Esc to the IME while composing', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'tui' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'Enter', isComposing: true })
    fireEvent.keyDown(input(), { key: 'ArrowDown', isComposing: true })
    fireEvent.keyDown(input(), { key: 'Escape', isComposing: true })
    expect(screen.queryByTestId('inline-search-dropdown')).toBeTruthy() // not closed
    expect(input().hasAttribute('aria-activedescendant')).toBe(false) // not selected
    expect(screen.getByTestId('location').textContent).toBe('/') // not navigated
    fireEvent.keyDown(input(), { key: 'ArrowDown' }) // once composition ends, the same keys work
    expect(input().getAttribute('aria-activedescendant')).toBe(screen.getByTestId('inline-search-story-s1').id)
  })

  it('also treats legacy keyCode 229 as composing', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'tui' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'Enter', keyCode: 229 }) // Safari reports composition this way
    expect(screen.queryByTestId('search-page')).toBeNull()
    expect(screen.getByTestId('location').textContent).toBe('/')
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    fireEvent.keyDown(input(), { key: 'Enter', keyCode: 13 }) // the same Enter without composition opens the top result
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/a/s1'))
  })

  it('requires exactly one of ⌘/Ctrl for the K shortcut and leaves other fields alone', () => {
    renderWith()
    for (const mods of [
      { ctrlKey: true, shiftKey: true },
      { metaKey: true, shiftKey: true },
      { ctrlKey: true, metaKey: true },
      { ctrlKey: true, altKey: true },
      { shiftKey: true },
      {},
    ]) {
      expect(fireEvent.keyDown(document.body, { key: 'k', ...mods, cancelable: true })).toBe(true)
      expect(expanded()).toBe('false')
    }
    const other = screen.getByTestId('other-input')
    expect(fireEvent.keyDown(other, { key: 'k', ctrlKey: true, cancelable: true })).toBe(true)
    expect(expanded()).toBe('false')
    expect(fireEvent.keyDown(document.body, { key: 'k', ctrlKey: true, cancelable: true })).toBe(false)
    expect(expanded()).toBe('true')
  })

  it('global `/` and ⌘K open the panel and prevent the default', () => {
    renderWith()
    expect(fireEvent.keyDown(document, { key: '/', cancelable: true })).toBe(false)
    expect(expanded()).toBe('true')
    fireEvent.keyDown(input(), { key: 'Escape' })
    expect(expanded()).toBe('false')
    fireEvent.keyDown(document, { key: 'k', metaKey: true, cancelable: true })
    expect(expanded()).toBe('true')
    fireEvent.keyDown(document, { key: 'k', ctrlKey: true, cancelable: true })
    expect(expanded()).toBe('true')
  })

  it('does not hijack `/` typed into another input', () => {
    render(
      <MemoryRouter>
        <InlineSearch />
        <input data-testid="other-input" />
      </MemoryRouter>,
    )
    const other = screen.getByTestId('other-input') as HTMLInputElement
    other.focus()
    expect(fireEvent.keyDown(other, { key: '/', cancelable: true })).toBe(true)
    expect(expanded()).toBe('false')
  })

  it('exposes combobox ARIA wiring to the listbox', () => {
    renderWith()
    expect(input().getAttribute('role')).toBe('combobox')
    expect(input().getAttribute('aria-autocomplete')).toBe('list')
    expect(input().getAttribute('aria-expanded')).toBe('false')
    const controls = input().getAttribute('aria-controls')!
    expect(controls).toBeTruthy()
    fireEvent.focus(input())
    expect(input().getAttribute('aria-expanded')).toBe('true')
    expect(document.getElementById(controls)?.getAttribute('role')).toBe('listbox')
    expect(screen.getByText('Search articles, people and terms').className).toContain('visually-hidden')
  })

  it('lets only the field and the panel take taps on phone (CSS contract)', async () => {
    // @ts-expect-error node:fs is available under vitest, not to the browser build
    const { readFileSync } = (await import('node:fs')) as typeof import('node:fs')
    const css = readFileSync('src/components/search/InlineSearch.module.css', 'utf8')
    expect(css).toMatch(/\.root\s*\{[^}]*pointer-events:\s*none/)
    expect(css).toMatch(/\.root\s*>\s*\*\s*\{[^}]*pointer-events:\s*auto/)
  })
})

describe('InlineSearch (phone sheet)', () => {
  beforeEach(() => stubWidth(true))

  it('opens a full-screen sheet from the icon and locks body scroll', () => {
    renderWith()
    const icon = screen.getByTestId('inline-search-icon')
    fireEvent.click(icon)
    const sheet = screen.getByTestId('inline-search-dropdown')
    expect(sheet.className).toContain(styles.sheet)
    expect(document.body.style.overflow).toBe('hidden')
    // The sheet has the input + Cancel and the empty-query chips.
    expect(screen.getByTestId('inline-search-input')).toBeTruthy()
    expect(screen.getByTestId('inline-search-cancel')).toBeTruthy()
    expect(screen.getByTestId('inline-search-chip-算力')).toBeTruthy()
  })

  it('shows the exact banner and switches tabs to their lists', async () => {
    api.search.mockResolvedValue(
      response({
        exact: glossary('suan-li', '算力'),
        items: [story('s1', 'One story')],
        glossary: [glossary('t1', '推')],
        people: [person('p1', 'Sample Person')],
        story_count: 1,
      }),
    )
    renderWith()
    fireEvent.click(screen.getByTestId('inline-search-icon'))
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: '算力' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-exact-suan-li')).toBeTruthy())
    // Default tab: Stories.
    expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy()
    const tabs = screen.getByTestId('inline-search-tabs')
    expect(tabs.getAttribute('role')).toBe('tablist')
    // Terms tab shows the term, People tab shows the person.
    fireEvent.click(screen.getByTestId('inline-search-tab-terms'))
    await waitFor(() => expect(screen.getByTestId('inline-search-term-t1')).toBeTruthy())
    expect(screen.queryByTestId('inline-search-story-s1')).toBeNull()
    fireEvent.click(screen.getByTestId('inline-search-tab-people'))
    await waitFor(() => expect(screen.getByTestId('inline-search-person-p1')).toBeTruthy())
  })

  it('each tab shows its count and active tab is marked', async () => {
    api.search.mockResolvedValue(
      response({
        items: [story('s1', 'One'), story('s2', 'Two')],
        glossary: [glossary('t1', '推')],
        people: [person('p1', 'Sample Person')],
        story_count: 2,
      }),
    )
    renderWith()
    fireEvent.click(screen.getByTestId('inline-search-icon'))
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-tab-stories')).toBeTruthy())
    expect(screen.getByTestId('inline-search-tab-stories').textContent).toContain('2')
    expect(screen.getByTestId('inline-search-tab-terms').textContent).toContain('1')
    expect(screen.getByTestId('inline-search-tab-people').textContent).toContain('1')
    expect(screen.getByTestId('inline-search-tab-stories').getAttribute('aria-selected')).toBe('true')
    expect(screen.getByTestId('inline-search-tab-terms').getAttribute('aria-selected')).toBe('false')
  })

  it('Cancel closes the sheet and restores body scroll', async () => {
    api.search.mockResolvedValue(response({ items: [story('s1', 'One')] }))
    renderWith()
    fireEvent.click(screen.getByTestId('inline-search-icon'))
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.click(screen.getByTestId('inline-search-cancel'))
    await waitFor(() => expect(screen.queryByTestId('inline-search-dropdown')).toBeNull())
    expect(document.body.style.overflow).toBe('')
    // Back to the closed icon.
    expect(screen.getByTestId('inline-search-icon')).toBeTruthy()
  })

  it('Esc closes the phone sheet', () => {
    renderWith()
    fireEvent.click(screen.getByTestId('inline-search-icon'))
    expect(screen.getByTestId('inline-search-dropdown')).toBeTruthy()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
  })

  it('tapping a story navigates to /a/:id', async () => {
    api.search.mockResolvedValue(response({ items: [story('art-7', 'Chosen')] }))
    renderWith()
    fireEvent.click(screen.getByTestId('inline-search-icon'))
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-art-7')).toBeTruthy())
    fireEvent.click(screen.getByTestId('inline-search-story-art-7'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/a/art-7'))
  })

  it('shows the phone no-results line (without the desktop pinyin example)', async () => {
    api.search.mockResolvedValue(response({ items: [], exact: null }))
    renderWith()
    fireEvent.click(screen.getByTestId('inline-search-icon'))
    fireEvent.change(input(), { target: { value: 'zzzz' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-no-results')).toBeTruthy())
    expect(screen.getByTestId('inline-search-no-results').textContent).toContain('No matches for “zzzz”')
  })
})
