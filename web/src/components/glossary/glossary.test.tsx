// Glossary, word of the day and trends on synthetic fixture data. The saved list and the review
// deck live in src/pages/saved.test.tsx (D-033). Covers TREND-01/07/08(basic), VOC-01..04,
// SAVE-01/05 and AC-12/19 at component level.
// D-033: the card/list browse views and the entry band are tested here; fixtures are
// src/api/fixtures/{glossary,entry,trends}.json + home.json's featured word.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import type { FeaturedWord, GlossaryEntry, Page, TrendBlock } from '../../api/types'
import { ApiError } from '../../api/client'
import type { GlossaryEntryDetail } from '../../api/glossary'
import glossaryJson from '../../api/fixtures/glossary.json'
import entryJson from '../../api/fixtures/entry.json'
import trendsJson from '../../api/fixtures/trends.json'
import homeJson from '../../api/fixtures/home.json'
import { PREFS_STORAGE_KEY } from '../../lib/prefs'
import { isSaved } from '../../lib/vocab'
import { GlossaryPage } from '../../pages/GlossaryPage'
import { GlossaryEntryPage } from '../../pages/GlossaryEntryPage'
import { TrendingPage } from '../../pages/TrendingPage'

// Keep the pure helpers (categoryLabel, exampleKindLabel, plainPinyin); mock the network-shaped fetchers.
const api = vi.hoisted(() => ({
  getGlossary: vi.fn(),
  getEntry: vi.fn(),
  getTrends: vi.fn(),
  getFeaturedWord: vi.fn(),
}))
vi.mock('../../api/glossary', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/glossary')>()),
  ...api,
}))

// The word-of-the-day slot turns at the reader's local midnight (a timer concern, tested in
// home.test.tsx); here it passes the page's fetched featured word straight through.
vi.mock('../../components/home/useWordOfDay', () => ({
  useWordOfDay: (initial: FeaturedWord | null) => initial,
}))

const notFound = () => new ApiError(404, { code: 'not_found' })
const asPage = (value: unknown) => value as Page<GlossaryEntry>
const glossaryItems = asPage(glossaryJson).items
const entry = entryJson as unknown as GlossaryEntryDetail
const trends = trendsJson as TrendBlock
const featured = (homeJson as { featured_word: FeaturedWord | null }).featured_word!
const neijuan = glossaryItems.find((e) => e.id === 'gl_neijuan')!

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{`${loc.pathname}${loc.search}`}</div>
}

function renderAt(entryPath: string, element: React.ReactElement, routePath?: string) {
  const path = routePath ?? entryPath.split('?')[0]
  return render(
    <MemoryRouter initialEntries={[entryPath]}>
      <Routes>
        <Route path={path} element={<>{element}<LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  )
}

const cards = () => screen.getAllByTestId(/^term-card-/)
const rows = () => screen.getAllByTestId(/^term-row-/)
const location = () => screen.getByTestId('location').textContent ?? ''

beforeEach(() => {
  localStorage.clear()
  localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify({ learning: false, pinyin: false }))
  api.getGlossary.mockResolvedValue({ items: glossaryItems.slice(0, 6), next_cursor: '6' })
  api.getEntry.mockResolvedValue(entry)
  api.getTrends.mockResolvedValue(trends)
  api.getFeaturedWord.mockResolvedValue(featured)
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('glossary page (VOC-03/04, D-033)', () => {
  it('puts the search term in the URL so the result set is shareable', async () => {
    const user = userEvent.setup()
    renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    await user.type(screen.getByTestId('glossary-search'), '内卷')
    await waitFor(() => expect(location()).toContain('q='))
    expect(decodeURIComponent(location())).toContain('q=内卷')
    // the query is what the API was asked for — not a client-side guess over the first page
    await waitFor(() => expect(api.getGlossary).toHaveBeenCalledWith(expect.objectContaining({ q: '内卷' })))
  })

  it('keeps the category chip in the URL and refetches for it', async () => {
    const user = userEvent.setup()
    renderAt('/glossary?category=technical', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    expect(api.getGlossary).toHaveBeenLastCalledWith(expect.objectContaining({ category: 'technical' }))

    await user.click(screen.getByTestId('glossary-category-all'))
    await waitFor(() => expect(location()).toBe('/glossary'))
    await waitFor(() => expect(api.getGlossary).toHaveBeenLastCalledWith(expect.objectContaining({ category: null })))
  })

  it('offers the four D-033 categories as chips but never a legacy value', async () => {
    renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    for (const value of ['all', 'technical', 'industry', 'policy', 'culture']) {
      expect(screen.getByTestId(`glossary-category-${value}`)).toBeTruthy()
    }
    expect(screen.queryByTestId('glossary-category-vocab')).toBeNull()
    expect(screen.queryByTestId('glossary-category-cultural')).toBeNull()
  })

  it('counts terms honestly: the API total when present, else the loaded count with "+"', async () => {
    // default mock: 6 loaded items, a next cursor and no total → "6+ terms", never an invented 214.
    const first = renderAt('/glossary', <GlossaryPage />)
    expect((await screen.findByTestId('glossary-count')).textContent).toBe('6+ terms')
    first.unmount()

    api.getGlossary.mockResolvedValue({ items: glossaryItems.slice(0, 6), next_cursor: '6', total: 15 })
    renderAt('/glossary?category=policy', <GlossaryPage />)
    expect((await screen.findByTestId('glossary-count')).textContent).toBe('15 terms')
  })

  it('leads the unfiltered cards grid with the word of the day and never repeats it', async () => {
    renderAt('/glossary', <GlossaryPage />)
    const tile = await screen.findByTestId('word-of-day')
    expect(tile.textContent).toContain(featured.entry.simplified)
    expect(tile.textContent).toContain(featured.entry.pinyin)
    expect(tile.textContent).toContain(featured.entry.senses[0].english)
    expect(tile.textContent).toContain('Word of the day')
    expect(tile.getAttribute('href')).toBe(`/glossary/${featured.entry.id}`)

    // D-034: three stacked lines in reading order — Chinese, then pinyin, then meaning — never side
    // by side. The DOM order is what the single-column layout prints, at every width.
    const order = Array.from(tile.children).map((el) => el.className)
    const line = (key: string) => order.findIndex((c) => c.includes(key))
    expect(line('wodZh')).toBeGreaterThanOrEqual(0)
    expect(line('wodZh')).toBeLessThan(line('wodPinyin'))
    expect(line('wodPinyin')).toBeLessThan(line('wodSense'))

    // D-034: "Open entry" carries the shared ArrowRight svg, not a text "→"
    const open = Array.from(tile.children).find((el) => el.className.includes('wodOpen'))
    expect(open?.textContent).toBe('Open entry ')
    expect(open?.querySelector('svg')).toBeTruthy()
    expect(tile.textContent).not.toContain('→')

    // the featured word appears once: not again as a card
    expect(screen.queryByTestId(`term-card-${featured.entry.id}`)).toBeNull()
    expect(cards().length).toBeGreaterThan(0)
    // cards show pinyin and the first sense (D-033 design)
    const card = screen.getByTestId(`term-card-${glossaryItems[0].id}`)
    expect(card.textContent).toContain(glossaryItems[0].pinyin)
    expect(card.textContent).toContain(glossaryItems[0].senses[0].english)
  })

  it('keeps the stacked lines and the honest archive note in the reused word-of-the-day tile', async () => {
    // the "not a new term" variant must keep the same three lines and the same padding box
    api.getFeaturedWord.mockResolvedValue({ ...featured, reason: 'fallback_reuse' })
    renderAt('/glossary', <GlossaryPage />)
    const tile = await screen.findByTestId('word-of-day')
    expect(within(tile).getByTestId('wod-reused').textContent).toBe('From the archive — not a new term')
    const order = Array.from(tile.children).map((el) => el.className)
    const line = (key: string) => order.findIndex((c) => c.includes(key))
    expect(line('wodZh')).toBeLessThan(line('wodPinyin'))
    expect(line('wodPinyin')).toBeLessThan(line('wodSense'))
    // the note sits inside the tile, above the link line, not in a tighter box of its own
    expect(line('wodReused')).toBeGreaterThan(line('wodSense'))
    expect(line('wodReused')).toBeLessThan(line('wodOpen'))
    // the reused tile stays one link with no nested control
    expect(tile.querySelectorAll('a, button')).toHaveLength(0)
  })

  it('hides the word-of-the-day tile once the reader filters (prototype showWod)', async () => {
    renderAt('/glossary?category=technical', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    expect(screen.queryByTestId('word-of-day')).toBeNull()
  })

  it('saves a word from its card through the vocab store', async () => {
    const user = userEvent.setup()
    renderAt('/glossary', <GlossaryPage />)
    const card = await screen.findByTestId(`term-card-${neijuan.id}`)
    await user.click(within(card).getByTestId('save-word'))
    expect(isSaved(neijuan.id)).toBe(true)
    expect((within(card).getByTestId('save-word') as HTMLButtonElement).getAttribute('aria-pressed')).toBe('true')
  })

  it('list view shows pinyin, category and the seen-in count (blank when null)', async () => {
    const user = userEvent.setup()
    const first = renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    await user.click(screen.getByTestId('glossary-view-list'))
    const row = await screen.findByTestId(`term-row-${neijuan.id}`)
    expect(within(row).getByText(neijuan.pinyin)).toBeTruthy()
    expect(within(row).getByText('4 articles')).toBeTruthy()
    // the featured word becomes one black strip, still not a second row
    expect(screen.getByTestId('word-of-day-strip')).toBeTruthy()
    expect(screen.queryByTestId(`term-row-${featured.entry.id}`)).toBeNull()
    first.unmount()

    // a count of null stays blank
    api.getGlossary.mockResolvedValue({ items: [glossaryItems.find((e) => e.id === 'gl_mozhe')!], next_cursor: null })
    renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    await user.click(screen.getByTestId('glossary-view-list'))
    const mozhe = await screen.findByTestId('term-row-gl_mozhe')
    expect(within(mozhe).getByTestId('term-seen-gl_mozhe').textContent ?? '').toBe('')
  })

  it('humanises legacy categories in list rows', async () => {
    const user = userEvent.setup()
    api.getGlossary.mockResolvedValue({
      items: glossaryItems.filter((e) => ['gl_mozhe', 'gl_chuhai'].includes(e.id)),
      next_cursor: null,
    })
    renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    await user.click(screen.getByTestId('glossary-view-list'))
    await screen.findByTestId('term-row-gl_mozhe')
    expect(rows()).toHaveLength(2)
    expect(screen.getByTestId('term-row-gl_mozhe').textContent).toContain('Idioms')
    expect(screen.getByTestId('term-row-gl_chuhai').textContent).toContain('Industry')
  })

  it('loads the next cursor page on demand', async () => {
    const user = userEvent.setup()
    api.getGlossary.mockImplementation(async ({ cursor }: { cursor?: string | null }) =>
      cursor
        ? { items: glossaryItems.slice(6, 9), next_cursor: null }
        : { items: glossaryItems.slice(0, 6), next_cursor: '6' },
    )
    renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-cards')
    // 6 loaded, but the word of the day (also loaded) leads as its own tile, not as a card
    expect(cards()).toHaveLength(5)
    await user.click(await screen.findByTestId('glossary-load-more'))
    await waitFor(() => expect(cards()).toHaveLength(8))
    expect(screen.getByTestId('glossary-end').textContent).toContain("That's every entry")
  })

  it('states honestly when nothing matches', async () => {
    api.getGlossary.mockResolvedValue({ items: [], next_cursor: null })
    renderAt('/glossary?q=zzz', <GlossaryPage />)
    const empty = await screen.findByTestId('glossary-empty')
    expect(empty.textContent).toContain('No term matches “zzz”.')
    expect(empty.textContent).toContain('Try pinyin without tones or the English meaning.')
  })
})

describe('glossary entry page (VOC-01/02, SAVE-05, D-033)', () => {
  it('shows the band: headword, pinyin, first sense, category + seen-in, and the traditional form only when it differs', async () => {
    renderAt('/glossary/gl_tuili', <GlossaryEntryPage />, '/glossary/:id')
    const page = await screen.findByTestId('glossary-entry')
    expect(within(page).getByRole('heading', { level: 1 }).textContent).toContain(entry.simplified)
    expect(within(page).getByTestId('entry-pinyin').textContent).toBe(entry.pinyin)
    // the first sense shows twice: in the band and as meaning 1
    expect(within(page).getAllByText(entry.senses[0].english).length).toBeGreaterThanOrEqual(2)
    expect(within(page).getByTestId('entry-category').textContent).toBe('Technical · seen in 11 articles')
    // entry.json's traditional equals the simplified form → not shown
    expect(within(page).queryByText(/^Traditional:/)).toBeNull()
    expect(within(page).getByTestId('entry-back')).toBeTruthy()
  })

  it('shows the traditional form and drops the seen-in part when the API has no count', async () => {
    api.getEntry.mockResolvedValue({ ...entry, traditional: '內卷', seen_in: null })
    renderAt('/glossary/gl_tuili', <GlossaryEntryPage />, '/glossary/:id')
    const page = await screen.findByTestId('glossary-entry')
    expect(within(page).getByText('Traditional: 內卷')).toBeTruthy()
    expect(within(page).getByTestId('entry-category').textContent).toBe('Technical')
  })

  it('renders every sense, its note and the example origin label', async () => {
    renderAt('/glossary/gl_tuili', <GlossaryEntryPage />, '/glossary/:id')
    const page = await screen.findByTestId('glossary-entry')
    expect(within(page).getAllByTestId(/^entry-sense-/)).toHaveLength(entry.senses.length)
    expect(within(page).getByText(entry.senses[0].note!)).toBeTruthy()
    expect(within(page).getAllByText('Example (generated)').length).toBeGreaterThan(0)
    expect(within(page).getByText('Quoted from source')).toBeTruthy()
    expect(within(page).getByText(entry.senses[1].example_zh!)).toBeTruthy()
    expect(within(page).getByTestId('entry-related').textContent).toContain('Sample study')
  })

  it('shows the character-by-character block with its provenance and hides it when absent', async () => {
    renderAt('/glossary/gl_tuili', <GlossaryEntryPage />, '/glossary/:id')
    const charsBox = await screen.findByTestId('entry-characters')
    const chars = entry.characters!
    expect(within(charsBox).getByTestId('entry-char-推').textContent).toContain('to push')
    expect(within(charsBox).getByTestId('entry-char-理').textContent).toContain('管理')
    expect(within(charsBox).getByText(chars.note!)).toBeTruthy()
    expect(charsBox.textContent).not.toContain(chars.made_by)

    const { characters: _omit, ...noChars } = entry
    api.getEntry.mockResolvedValue(noChars)
    const second = renderAt('/glossary/gl_xunlian', <GlossaryEntryPage />, '/glossary/:id')
    await second.findByTestId('glossary-entry')
    expect(within(second.container as HTMLElement).queryByTestId('entry-characters')).toBeNull()
  })

  it('links the related-word chips', async () => {
    renderAt('/glossary/gl_tuili', <GlossaryEntryPage />, '/glossary/:id')
    const chip = await screen.findByTestId('entry-related-term-gl_xunlian')
    expect(chip.getAttribute('href')).toBe('/glossary/gl_xunlian')
    expect(chip.textContent).toContain('训练')
  })

  it('keeps a saved id working after the entry was merged elsewhere (AC-19)', async () => {
    const user = userEvent.setup()
    renderAt('/glossary/gl_old_id', <GlossaryEntryPage />, '/glossary/:id')
    const page = await screen.findByTestId('glossary-entry')
    expect(within(page).getByTestId('entry-merged').textContent).toContain('gl_old_id')
    await user.click(within(page).getByTestId('save-word'))
    expect(isSaved(entry.id)).toBe(true)
    expect(within(page).getByTestId('save-word').textContent).toContain('Saved')
  })

  it('says so when an entry is retired and links the redirect target (SAVE-05)', async () => {
    api.getEntry.mockResolvedValue({
      ...entry,
      id: 'gl_damoxing_old',
      status: 'retired',
      redirect_to: 'gl_damoxing',
    })
    renderAt('/glossary/gl_damoxing_old', <GlossaryEntryPage />, '/glossary/:id')
    const notice = await screen.findByTestId('entry-retired')
    expect(notice.textContent).toContain('This entry was retired.')
    expect(screen.getByTestId('entry-redirect-link').getAttribute('href')).toBe('/glossary/gl_damoxing')
    expect(screen.queryByTestId('entry-merged')).toBeNull()
  })

  it('reports an unknown id honestly', async () => {
    api.getEntry.mockRejectedValue(notFound())
    renderAt('/glossary/nope', <GlossaryEntryPage />, '/glossary/:id')
    expect(await screen.findByTestId('entry-missing')).toBeTruthy()
  })

  it('offers the correction report', async () => {
    renderAt('/glossary/gl_tuili', <GlossaryEntryPage />, '/glossary/:id')
    expect(await screen.findByTestId('entry-correction')).toBeTruthy()
  })
})

describe('trending page (TREND-01/07, AC-12)', () => {
  it('shows the explainer, the evidence line and the supporting articles', async () => {
    renderAt('/trending', <TrendingPage />)
    const cards = await screen.findAllByTestId('trend-card')
    expect(cards).toHaveLength(trends.items.length)
    expect(cards[0].id).toBe(trends.items[0].id)
    expect(screen.getByTestId('trend-status').textContent).toContain('updated')
    expect(cards[0].textContent).toContain('Independently reported')
    expect(cards[0].textContent).toMatch(/7 independent sources · 23 mentions · first seen .* · latest /)
    const links = within(cards[0]).getAllByRole('link')
    expect(links[0].getAttribute('href')).toBe(`/a/${trends.items[0].articles[0].id}`)
  })

  it('names kind, label and confirmation in words', async () => {
    renderAt('/trending', <TrendingPage />)
    await screen.findAllByTestId('trend-card')
    expect(screen.getByTestId('trend-kind-sample-trend-1').textContent).toBe('Event')
    expect(screen.getByTestId('trend-kind-sample-trend-3').textContent).toBe('Debate')
    // Owner 2026-11-28: no "Emerging signal" / "Single source" chips.
    expect(screen.queryByTestId('trend-label-sample-trend-2')).toBeNull()
    expect(screen.getByTestId('trend-label-sample-trend-3').textContent).toBe('Renewed discussion')
    expect(screen.queryByTestId('trend-label-sample-trend-4')).toBeNull()
    expect(screen.getByTestId('trend-confirmation-sample-trend-4').textContent).toBe('Rumor')
    expect(screen.getByTestId('trend-confirmation-sample-trend-5').textContent).toBe('Unconfirmed')
  })

  it('says a summary is unavailable instead of inventing one (TREND-06)', async () => {
    renderAt('/trending', <TrendingPage />)
    await screen.findAllByTestId('trend-card')
    expect(screen.getByTestId('trend-no-synthesis-sample-trend-2').textContent).toBe(
      'Summary unavailable — here are the sources.',
    )
  })

  it('switches window through the URL and refetches', async () => {
    const user = userEvent.setup()
    renderAt('/trending', <TrendingPage />)
    await screen.findAllByTestId('trend-card')
    await user.click(screen.getByTestId('trend-window-6'))
    await waitFor(() => expect(location()).toBe('/trending?window=6'))
    await waitFor(() => expect(api.getTrends).toHaveBeenCalledWith(6))
  })

  it('is honest about empty, stale and never (AC-12/TREND-07)', async () => {
    api.getTrends.mockResolvedValue({ ...trends, items: [], status: 'empty' })
    const first = renderAt('/trending', <TrendingPage />)
    expect((await screen.findByTestId('trend-status')).textContent).toBe(
      'quiet: nothing is trending in monitored sources',
    )
    expect(screen.getByTestId('trending-empty')).toBeTruthy()
    expect(screen.queryAllByTestId('trend-card')).toHaveLength(0)
    first.unmount()

    api.getTrends.mockResolvedValue({ ...trends, status: 'stale', stale: true })
    const second = renderAt('/trending', <TrendingPage />)
    expect((await screen.findByTestId('trend-status')).textContent).toMatch(/^stale · last updated /)
    expect(screen.getByTestId('trending-stale-note')).toBeTruthy()
    expect(screen.getAllByTestId('trend-card')).toHaveLength(trends.items.length)
    second.unmount()

    api.getTrends.mockResolvedValue({ ...trends, items: [], status: 'never', calculated_at: null })
    renderAt('/trending', <TrendingPage />)
    expect((await screen.findByTestId('trend-status')).textContent).toBe('no trends yet')
    expect(screen.getByTestId('trending-never')).toBeTruthy()
  })
})
