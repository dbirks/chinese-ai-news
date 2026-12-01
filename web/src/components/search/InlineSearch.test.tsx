// Masthead inline search (D-032 §2): open/close, debounced live results, glossary
// before stories with caps, keyboard navigation, global `/` shortcut, ARIA combobox.
// Plus the review findings: IME-safe keys, dismissal on route change / Tab-out,
// unselectable superseded results, index resets, modifier-strict ⌘/Ctrl+K,
// pointerdown dismissal and the phone pointer-events contract.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router'
import type { GlossaryEntry, StoryCard } from '../../api/types'
import type { SearchResponse } from '../../api/feeds'
import { InlineSearch } from './InlineSearch'
import styles from './InlineSearch.module.css'

// Keep the real SECTION_NAMES; mock only the network-shaped fetcher.
const api = vi.hoisted(() => ({ search: vi.fn() }))
vi.mock('../../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/feeds')>()),
  ...api,
}))

function glossary(id: string, hanzi: string): GlossaryEntry {
  return {
    id,
    simplified: hanzi,
    traditional: null,
    pinyin: 'tuīlǐ',
    category: 'models',
    senses: [{ id: `${id}-1`, english: `inference (${id})`, note: null, example_zh: null, example_en: null, example_kind: null }],
    status: 'approved',
    redirect_to: null,
  }
}

function story(id: string, title: string, section = 'models_research'): StoryCard & { snippet: string } {
  const card = {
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
    teaser: [],
    mode: 'summary_only' as StoryCard['mode'],
    original_url: 'https://example.org/a',
    why_selected: null,
    score: null,
    dither_seed: 1,
    snippet: 'sample snippet',
  }
  return card
}

function response(items: SearchResponse['items'] = [], glossaryHits: GlossaryEntry[] = []): SearchResponse {
  return { items, next_cursor: null, glossary: glossaryHits }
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

function renderSearch() {
  return render(
    <MemoryRouter>
      <InlineSearch />
      <PageProbe />
      <LocationProbe />
      <Routes>
        <Route path="/search" element={<SearchPageProbe />} />
      </Routes>
    </MemoryRouter>,
  )
}

const input = () => screen.getByTestId('inline-search-input')
const expanded = () => input().getAttribute('aria-expanded')

beforeEach(() => {
  api.search.mockReset()
  api.search.mockResolvedValue(response())
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe('InlineSearch', () => {
  it('opens on focus and shows the empty-query label and chips', () => {
    renderSearch()
    expect(expanded()).toBe('false')
    fireEvent.focus(input())
    expect(expanded()).toBe('true')
    expect(screen.getByText('Try a Chinese term, its pinyin, or English')).toBeTruthy()
    for (const chip of ['生态', '推理', 'open weights', 'suanli']) {
      expect(screen.getByTestId(`inline-search-chip-${chip}`)).toBeTruthy()
    }
    // The chip fills the query and triggers a search.
    fireEvent.click(screen.getByTestId('inline-search-chip-生态'))
    expect((input() as HTMLInputElement).value).toBe('生态')
  })

  it('shows glossary hits before stories, capped at 3 and 4', async () => {
    api.search.mockResolvedValue(
      response(
        [story('s1', 'One'), story('s2', 'Two'), story('s3', 'Three'), story('s4', 'Four'), story('s5', 'Five')],
        [glossary('g1', '一'), glossary('g2', '二'), glossary('g3', '三'), glossary('g4', '四')],
      ),
    )
    vi.useFakeTimers()
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await vi.advanceTimersByTimeAsync(150)
    vi.useRealTimers()
    await waitFor(() => expect(screen.getByTestId('inline-search-glossary-g1')).toBeTruthy())
    const dropdown = screen.getByTestId('inline-search-dropdown')
    const glossaryRows = Array.from(dropdown.querySelectorAll('[data-testid^="inline-search-glossary-"]'))
    const storyRows = Array.from(dropdown.querySelectorAll('[data-testid^="inline-search-story-"]'))
    expect(glossaryRows.length).toBe(3)
    expect(storyRows.length).toBe(4)
    expect(glossaryRows.map((r) => r.getAttribute('data-testid'))).toEqual([
      'inline-search-glossary-g1',
      'inline-search-glossary-g2',
      'inline-search-glossary-g3',
    ])
    // Glossary rows come first in the option order.
    const options = Array.from(dropdown.querySelectorAll('[role="option"]'))
    expect(options.slice(0, 3).every((o) => o.getAttribute('data-testid')?.startsWith('inline-search-glossary'))).toBe(true)
    expect(options.slice(3).every((o) => o.getAttribute('data-testid')?.startsWith('inline-search-story'))).toBe(true)
    expect(screen.queryByTestId('inline-search-story-s5')).toBeNull()
  })

  it('debounces typing by 150ms and calls search with the trimmed query', async () => {
    vi.useFakeTimers()
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: '  tuili  ' } })
    await vi.advanceTimersByTime(100)
    expect(api.search).not.toHaveBeenCalled()
    await vi.advanceTimersByTime(60)
    vi.useRealTimers()
    await waitFor(() => expect(api.search).toHaveBeenCalledWith('tuili'))
  })

  it('shows the no-results line with the query', async () => {
    api.search.mockResolvedValue(response([], []))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'zzzz' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-no-results')).toBeTruthy())
    expect(screen.getByTestId('inline-search-no-results').textContent).toContain('No matches for “zzzz”')
    expect(screen.getByTestId('inline-search-no-results').textContent).toContain('shengtai')
  })

  it('shows an unavailable line when search rejects', async () => {
    api.search.mockRejectedValue(new Error('boom'))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-error')).toBeTruthy())
    expect(screen.getByTestId('inline-search-error').textContent).toBe('Search is unavailable right now.')
  })

  it('ignores stale responses', async () => {
    let resolveFirst: (res: SearchResponse) => void = () => {}
    api.search
      .mockImplementationOnce(() => new Promise((res) => { resolveFirst = res }))
      .mockResolvedValueOnce(response([story('fresh', 'Fresh hit')]))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'slow' } })
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(1))
    fireEvent.change(input(), { target: { value: 'slower' } })
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.getByTestId('inline-search-story-fresh')).toBeTruthy())
    resolveFirst(response([story('stale', 'Stale hit')]))
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByTestId('inline-search-story-stale')).toBeNull()
  })

  it('Enter without an active option navigates to /search?q=…', async () => {
    api.search.mockResolvedValue(response([story('s1', 'One')]))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample query' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('search-page')).toBeTruthy())
    expect(screen.getByTestId('search-page').textContent).toBe('sample query')
    expect(screen.getByTestId('location').textContent).toBe('/search?q=sample%20query')
    expect(expanded()).toBe('false')
  })

  it('ArrowDown then Enter opens the first glossary entry', async () => {
    api.search.mockResolvedValue(response([story('s1', 'One')], [glossary('tui-li', '推理')]))
    render(
      <MemoryRouter initialEntries={['/latest']}>
        <InlineSearch />
        <LocationProbe />
        <Routes>
          <Route path="/glossary/:id" element={<div data-testid="glossary-page" />} />
        </Routes>
      </MemoryRouter>,
    )
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'tuili' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-glossary-tui-li')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().getAttribute('aria-activedescendant')).toBe(
      screen.getByTestId('inline-search-glossary-tui-li').id,
    )
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/glossary/tui-li'))
  })

  it('ArrowDown moves from glossary into stories and clamps at both ends', async () => {
    api.search.mockResolvedValue(response([story('s1', 'One')], [glossary('g1', '一')]))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'ArrowUp' }) // clamps at -1
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(screen.getByTestId('inline-search-glossary-g1').getAttribute('aria-selected')).toBe('true')
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(screen.getByTestId('inline-search-story-s1').getAttribute('aria-selected')).toBe('true')
    fireEvent.keyDown(input(), { key: 'ArrowDown' }) // clamps at last option, no wrap
    expect(screen.getByTestId('inline-search-story-s1').getAttribute('aria-selected')).toBe('true')
  })

  it('clicking a story row closes and navigates to /a/:id', async () => {
    api.search.mockResolvedValue(response([story('art-9', 'Chosen')]))
    render(
      <MemoryRouter initialEntries={['/latest']}>
        <InlineSearch />
        <LocationProbe />
      </MemoryRouter>,
    )
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-art-9')).toBeTruthy())
    fireEvent.click(screen.getByTestId('inline-search-story-art-9'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/a/art-9'))
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
  })

  it('Esc closes the dropdown and blurs the input', () => {
    renderSearch()
    const blur = vi.spyOn(input(), 'blur')
    fireEvent.focus(input())
    expect(screen.getByTestId('inline-search-dropdown')).toBeTruthy()
    fireEvent.keyDown(input(), { key: 'Escape' })
    expect(expanded()).toBe('false')
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(blur).toHaveBeenCalled()
  })

  it('pointerdown outside the root closes', () => {
    renderSearch()
    fireEvent.focus(input())
    expect(screen.queryByTestId('inline-search-dropdown')).toBeTruthy()
    fireEvent.pointerDown(document.body)
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(expanded()).toBe('false')
  })

  it('pointerdown inside the root keeps it open', async () => {
    api.search.mockResolvedValue(response([story('s1', 'One')]))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.pointerDown(screen.getByTestId('inline-search-story-s1'))
    expect(screen.queryByTestId('inline-search-dropdown')).toBeTruthy()
  })

  it('closes when focus leaves the widget, but not when it moves inside', () => {
    renderSearch()
    fireEvent.focus(input())
    expect(screen.getByTestId('inline-search-dropdown')).toBeTruthy()
    // Tabbing to a chip inside the widget keeps the suggestions up.
    fireEvent.blur(input(), { relatedTarget: screen.getByTestId('inline-search-chip-生态') })
    expect(screen.queryByTestId('inline-search-dropdown')).toBeTruthy()
    // Tab-out to the rest of the page dismisses it.
    fireEvent.blur(input(), { relatedTarget: screen.getByTestId('other-control') })
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(expanded()).toBe('false')
  })

  it('closes when the route changes elsewhere in the app', async () => {
    api.search.mockResolvedValue(response([story('s1', 'One')]))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'sample' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    fireEvent.click(screen.getByTestId('go-latest'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/latest'))
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
    expect(expanded()).toBe('false')
  })

  it('leaves Enter, ↓ and Esc to the IME while composing', async () => {
    api.search.mockResolvedValue(response([story('s1', 'One')]))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'tui' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    // While composing 推理 these keys belong to the IME, not to us.
    fireEvent.keyDown(input(), { key: 'Enter', isComposing: true })
    fireEvent.keyDown(input(), { key: 'ArrowDown', isComposing: true })
    fireEvent.keyDown(input(), { key: 'Escape', isComposing: true })
    expect(screen.queryByTestId('inline-search-dropdown')).toBeTruthy()
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    expect(screen.getByTestId('location').textContent).toBe('/')
    // Once the composition is over the same keys work again.
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().getAttribute('aria-activedescendant')).toBe(
      screen.getByTestId('inline-search-story-s1').id,
    )
  })

  it('also treats legacy keyCode 229 as composing', async () => {
    api.search.mockResolvedValue(response([story('s1', 'One')]))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'tui' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s1')).toBeTruthy())
    const seen: number[] = []
    const probe = (event: Event) => {
      seen.push((event as KeyboardEvent).keyCode)
    }
    document.addEventListener('keydown', probe)
    fireEvent.keyDown(input(), { key: 'Enter', keyCode: 229 }) // Safari reports composition this way
    document.removeEventListener('keydown', probe)
    expect(seen).toEqual([229]) // jsdom carries the legacy code …
    // … and the widget ignores that key: no navigation, no selection.
    expect(screen.queryByTestId('search-page')).toBeNull()
    expect(screen.getByTestId('location').textContent).toBe('/')
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    // Control: the very same Enter with keyCode 13 does navigate.
    fireEvent.keyDown(input(), { key: 'Enter', keyCode: 13 })
    await waitFor(() => expect(screen.getByTestId('search-page')).toBeTruthy())
  })

  it('keeps superseded results on screen but unselectable while a new query is pending', async () => {
    api.search
      .mockImplementationOnce(() => Promise.resolve(response([story('a1', 'Answer A')])))
      .mockImplementationOnce(() => new Promise<SearchResponse>(() => {})) // 'b' never answers
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'a' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-a1')).toBeTruthy())

    fireEvent.change(input(), { target: { value: 'b' } })
    const listbox = screen.getByRole('listbox')
    expect(listbox.getAttribute('aria-busy')).toBe('true')
    // The old list stays, dimmed, and is not treated as an answer for 'b'.
    const row = screen.getByTestId('inline-search-story-a1')
    expect((row.parentElement as HTMLElement).className.split(' ')).toContain(styles.stale)
    expect(screen.queryByTestId('inline-search-no-results')).toBeNull()
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)

    // Enter goes to the results page for the query on screen, not to an old row.
    fireEvent.keyDown(input(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByTestId('search-page')).toBeTruthy())
    expect(screen.getByTestId('search-page').textContent).toBe('b')
    expect(screen.getByTestId('location').textContent).toBe('/search?q=b') // never /a/a1
  })

  it('treats a click on a dimmed row as see-all for the current query', async () => {
    api.search
      .mockImplementationOnce(() => Promise.resolve(response([story('a1', 'Answer A')])))
      .mockImplementationOnce(() => new Promise<SearchResponse>(() => {}))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'a' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-a1')).toBeTruthy())
    fireEvent.change(input(), { target: { value: 'b' } })
    fireEvent.click(screen.getByTestId('inline-search-story-a1'))
    await waitFor(() => expect(screen.getByTestId('search-page')).toBeTruthy())
    expect(screen.getByTestId('search-page').textContent).toBe('b') // not the stale story
    expect(screen.queryByTestId('inline-search-dropdown')).toBeNull()
  })

  it('never claims "no matches" while the first answer is still pending', async () => {
    api.search.mockImplementationOnce(() => new Promise<SearchResponse>(() => {}))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'notyet' } })
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(1))
    expect(screen.queryByTestId('inline-search-no-results')).toBeNull()
    expect(screen.getByRole('listbox').getAttribute('aria-busy')).toBe('true')
  })

  it('resets the active option when the query, the answer or the error changes', async () => {
    api.search.mockImplementation((q: string) => Promise.resolve(response([story(`s-${q}`, `Hit ${q}`)])))
    renderSearch()
    fireEvent.focus(input())
    fireEvent.change(input(), { target: { value: 'one' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s-one')).toBeTruthy())
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().getAttribute('aria-activedescendant')).toBe(
      screen.getByTestId('inline-search-story-s-one').id,
    )

    // Superseded query: the index is dropped, so it cannot point at a dimmed row.
    fireEvent.change(input(), { target: { value: 'two' } })
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    await waitFor(() => expect(screen.getByTestId('inline-search-story-s-two')).toBeTruthy())
    expect(input().hasAttribute('aria-activedescendant')).toBe(false) // a new answer resets it too
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    const actived = input().getAttribute('aria-activedescendant')
    expect(actived).toBe(screen.getByTestId('inline-search-story-s-two').id)
    expect(document.getElementById(actived as string)).toBeTruthy() // it points at a rendered row

    // A failing query resets the index and reports the error instead of rows.
    api.search.mockRejectedValueOnce(new Error('boom'))
    fireEvent.change(input(), { target: { value: 'three' } })
    await waitFor(() => expect(screen.getByTestId('inline-search-error')).toBeTruthy())
    expect(input().hasAttribute('aria-activedescendant')).toBe(false)
    expect(screen.queryByTestId('inline-search-story-s-two')).toBeNull()
    expect(screen.getByRole('listbox').getAttribute('aria-busy')).toBe('false')
  })

  it('requires exactly one of ⌘/Ctrl for the K shortcut and leaves other fields alone', () => {
    renderSearch()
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
    // The chord belongs to another editable element outside the widget.
    const other = screen.getByTestId('other-input')
    expect(fireEvent.keyDown(other, { key: 'k', ctrlKey: true, cancelable: true })).toBe(true)
    expect(expanded()).toBe('false')
    // From the page itself it still opens.
    expect(fireEvent.keyDown(document.body, { key: 'k', ctrlKey: true, cancelable: true })).toBe(false)
    expect(expanded()).toBe('true')
  })

  it('lets only the field and the dropdown take taps on phone (CSS contract)', async () => {
    // jsdom does not evaluate the module, so assert on the rules the masthead slot relies on.
    // Node builtins are not in the app tsconfig types, hence the cast.
    // @ts-expect-error node:fs is available under vitest, not to the browser build
    const { readFileSync } = (await import('node:fs')) as typeof import('node:fs')
    const css = readFileSync('src/components/search/InlineSearch.module.css', 'utf8')
    expect(css).toMatch(/\.root\s*\{[^}]*pointer-events:\s*none/)
    expect(css).toMatch(/\.root\s*>\s*\*\s*\{[^}]*pointer-events:\s*auto/)
  })

  it('global `/` and ⌘K open the field and prevent the default', () => {
    renderSearch()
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

  it('exposes combobox ARIA wiring with a listbox', () => {
    renderSearch()
    expect(input().getAttribute('role')).toBe('combobox')
    expect(input().getAttribute('aria-autocomplete')).toBe('list')
    expect(input().getAttribute('aria-expanded')).toBe('false')
    const controls = input().getAttribute('aria-controls')
    expect(controls).toBeTruthy()
    fireEvent.focus(input())
    expect(input().getAttribute('aria-expanded')).toBe('true')
    const listbox = document.getElementById(controls as string)
    expect(listbox?.getAttribute('role')).toBe('listbox')
    expect(screen.getByText('Search articles, people and terms').className).toContain('visually-hidden')
  })
})
