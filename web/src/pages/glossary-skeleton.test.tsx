// D-036 §4.6/§4.7 for /glossary: the loading placeholder is the view the reader is looking at
// (List draws the list, Cards draw the cards), it only appears after 150ms, and the black band is
// there from the first paint. Bar sizing, colour and reduced motion are the shared primitives'
// concern (components/skeleton/skeleton.test.tsx).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { GlossaryPage } from './GlossaryPage'

const api = vi.hoisted(() => ({
  getGlossary: vi.fn(),
  getFeaturedWord: vi.fn(),
}))
vi.mock('../api/glossary', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/glossary')>()),
  ...api,
}))

// The word of the day is a timer concern tested in home.test.tsx; here the fetch never answers, so
// what is on screen is the placeholder and nothing else.
vi.mock('../components/home/useWordOfDay', () => ({
  useWordOfDay: (initial: unknown) => initial,
}))

const pending = () => new Promise<never>(() => {})
// CSS modules hash the class names (`_skelCard_1a2b`), so every lookup here matches the generated
// name, exactly the way the D-033 tests do it.
const BARS = '[class*="_bar_"]'

function renderGlossary(entryPath = '/glossary') {
  return render(
    <MemoryRouter initialEntries={[entryPath]}>
      <Routes>
        <Route path="/glossary" element={<GlossaryPage />} />
      </Routes>
    </MemoryRouter>,
  )
}

function skeletonAfter150ms() {
  act(() => {
    vi.advanceTimersByTime(150)
  })
  return screen.getByTestId('glossary-loading')
}

beforeEach(() => {
  api.getGlossary.mockImplementation(pending)
  api.getFeaturedWord.mockImplementation(pending)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('glossary loading skeleton (D-036 §4)', () => {
  it('keeps the band at once, shows no skeleton before 150ms and one after', () => {
    vi.useFakeTimers()
    renderGlossary()
    expect(screen.getByTestId('glossary-band')).toBeTruthy()
    expect(screen.queryByTestId('glossary-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(149)
    })
    expect(screen.queryByTestId('glossary-loading')).toBeNull()

    expect(skeletonAfter150ms()).toBeTruthy()
  })

  it('draws the card grid — word-of-the-day tile plus entry cards — in Cards view', () => {
    vi.useFakeTimers()
    renderGlossary()
    const sk = skeletonAfter150ms()

    expect(sk.getAttribute('data-view')).toBe('cards')
    expect(sk.className).toContain('cards') // the real grid container, same gap and columns
    // the tile is bars, never copy: no real word of the day on screen while it loads
    expect(screen.queryByTestId('word-of-day')).toBeNull()
    expect(sk.querySelectorAll('[class*="_skelWod_"]')).toHaveLength(1) // the 2×2 black tile slot
    expect(sk.querySelectorAll('[class*="_skelCard_"]')).toHaveLength(8)
    // six bars in the tile (pill, hanzi, pinyin, two meaning lines, "Open entry"), four in every card
    expect(sk.querySelectorAll(BARS)).toHaveLength(6 + 8 * 4)
    // no copy of its own beyond the screen-reader line: nothing reads as real content
    expect(sk.textContent ?? '').toBe('Loading glossary…')
  })

  it('follows the view switch: List draws the strip, the header row and ten rows of bars', () => {
    vi.useFakeTimers()
    renderGlossary()
    skeletonAfter150ms()

    // the chip/switch row is static chrome, so it answers while the list is still loading
    fireEvent.click(screen.getByTestId('glossary-view-list'))

    const sk = screen.getByTestId('glossary-loading')
    expect(sk.getAttribute('data-view')).toBe('list')
    expect(sk.className).toContain('list')
    // the black word-of-the-day strip leads, ABOVE the real table header row (§4.6 with §6.1)
    const order = Array.from(sk.children).map((n) => n.className)
    const strip = order.findIndex((c) => c.includes('_skelStrip_'))
    const head = order.findIndex((c) => c.includes('_listHead_'))
    const firstRow = order.findIndex((c) => c.includes('_skelRow_'))
    expect(strip).toBeGreaterThan(-1)
    expect(strip).toBeLessThan(head)
    expect(head).toBeLessThan(firstRow)
    expect(firstRow).toBeGreaterThan(-1)
    expect(sk.querySelectorAll('[class*="_skelRow_"]')).toHaveLength(10)
    // the strip is five bars, every row five (hanzi, pinyin, meaning, category, seen-in): the colour
    // swatch and the bookmark stay hidden, so there is no sixth bar anywhere
    expect(sk.querySelectorAll(BARS)).toHaveLength(5 + 10 * 5)
    // only the static chrome carries text: no term, no pill copy, no "Entry"
    expect(sk.textContent ?? '').toContain('Loading glossary…')
    expect(sk.textContent ?? '').not.toContain('Word of the day')
    expect(sk.textContent ?? '').not.toContain('Entry')
  })

  it('leaves the word of the day out of the placeholder once the reader filters', () => {
    vi.useFakeTimers()
    renderGlossary('/glossary?category=technical')
    const sk = skeletonAfter150ms()
    expect(sk.getAttribute('data-view')).toBe('cards')
    expect(sk.querySelector('[class*="_skelWod_"]')).toBeNull()
    expect(sk.querySelectorAll('[class*="_skelCard_"]')).toHaveLength(8)
  })

  it('never flashes: an answer that arrives before 150ms shows no skeleton at all', async () => {
    vi.useFakeTimers()
    api.getGlossary.mockResolvedValue({ items: [], next_cursor: null })
    renderGlossary()
    await act(async () => {
      vi.advanceTimersByTime(1)
    })
    expect(screen.queryByTestId('glossary-loading')).toBeNull()
    await act(async () => {
      vi.advanceTimersByTime(300)
    })
    expect(screen.queryByTestId('glossary-loading')).toBeNull()
  })
})
