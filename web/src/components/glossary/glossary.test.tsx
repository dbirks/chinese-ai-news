// Glossary, featured word, trends and the saved/review surfaces on synthetic fixture data.
// Covers TREND-01/07/08(basic), VOC-01..04, SAVE-01/02/03/05 and AC-12/18/19 at component level.
// Fixtures: src/api/fixtures/{glossary,entry,trends}.json + home.json's featured word.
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
import { isSaved, list, save, VOCAB_STORAGE_KEY } from '../../lib/vocab'
import { GlossaryPage } from '../../pages/GlossaryPage'
import { GlossaryEntryPage } from '../../pages/GlossaryEntryPage'
import { SavedPage } from '../../pages/SavedPage'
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

describe('glossary page (VOC-03/04)', () => {
  it('puts the search term in the URL so the result set is shareable', async () => {
    const user = userEvent.setup()
    renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-list')

    await user.type(screen.getByTestId('glossary-search'), '内卷')
    await waitFor(() => expect(location()).toContain('q='))
    expect(decodeURIComponent(location())).toContain('q=内卷')
    // the query is what the API was asked for — not a client-side guess over the first page
    await waitFor(() => expect(api.getGlossary).toHaveBeenCalledWith(expect.objectContaining({ q: '内卷' })))
  })

  it('keeps the category chip in the URL and refetches for it', async () => {
    const user = userEvent.setup()
    renderAt('/glossary?category=technical', <GlossaryPage />)
    await screen.findByTestId('glossary-list')
    expect(api.getGlossary).toHaveBeenLastCalledWith(expect.objectContaining({ category: 'technical' }))

    await user.click(screen.getByTestId('glossary-category-all'))
    await waitFor(() => expect(location()).toBe('/glossary'))
    await waitFor(() => expect(api.getGlossary).toHaveBeenLastCalledWith(expect.objectContaining({ category: null })))
  })

  it('hides pinyin until the reader turns the pinyin pref on, and remembers it (VOC-07)', async () => {
    const user = userEvent.setup()
    renderAt('/glossary', <GlossaryPage />)
    const row = await screen.findByTestId(`term-row-${neijuan.id}`)
    expect(within(row).queryByText(neijuan.pinyin)).toBeNull()

    await user.click(screen.getByTestId('toggle-pinyin'))
    expect(await within(row).findByText(neijuan.pinyin)).toBeTruthy()
    expect(JSON.parse(localStorage.getItem(PREFS_STORAGE_KEY) ?? '{}').pinyin).toBe(true)

    await user.click(screen.getByTestId('toggle-pinyin'))
    await waitFor(() => expect(within(row).queryByText(neijuan.pinyin)).toBeNull())
  })

  it('shows the featured word with its example kind label and related article (VOC-04)', async () => {
    renderAt('/glossary', <GlossaryPage />)
    const box = await screen.findByTestId('featured-word')
    expect(within(box).getByText(featured.entry.simplified)).toBeTruthy()
    expect(within(box).getByText('Word of the day')).toBeTruthy()
    expect(within(box).getByText(featured.entry.pinyin)).toBeTruthy()
    expect(within(box).getByText(featured.entry.senses[0].english)).toBeTruthy()
    expect(within(box).getByText('Example (generated)')).toBeTruthy()
    expect(within(box).getByTestId('featured-article').getAttribute('href')).toBe(`/a/${featured.article!.id}`)
    expect(within(box).queryByTestId('featured-reused')).toBeNull()
    expect(within(box).getByTestId('save-word')).toBeTruthy()
  })

  it('labels a reused featured word as coming from the archive (VOC-04)', async () => {
    api.getFeaturedWord.mockResolvedValue({ ...featured, reason: 'fallback_reuse' })
    renderAt('/glossary', <GlossaryPage />)
    expect((await screen.findByTestId('featured-reused')).textContent).toContain('From the archive')
  })

  it('loads the next cursor page on demand', async () => {
    const user = userEvent.setup()
    api.getGlossary.mockImplementation(async ({ cursor }: { cursor?: string | null }) =>
      cursor
        ? { items: glossaryItems.slice(6, 9), next_cursor: null }
        : { items: glossaryItems.slice(0, 6), next_cursor: '6' },
    )
    renderAt('/glossary', <GlossaryPage />)
    await screen.findByTestId('glossary-list')
    expect(rows()).toHaveLength(6)
    await user.click(await screen.findByTestId('glossary-load-more'))
    await waitFor(() => expect(rows()).toHaveLength(9))
    expect(screen.getByTestId('glossary-end').textContent).toContain("That's every entry")
  })

  it('states honestly when nothing matches', async () => {
    api.getGlossary.mockResolvedValue({ items: [], next_cursor: null })
    renderAt('/glossary?q=zzz', <GlossaryPage />)
    expect(await screen.findByTestId('glossary-empty')).toBeTruthy()
  })
})

describe('glossary entry page (VOC-01/02, SAVE-05)', () => {
  it('renders every sense, its note and the example origin label', async () => {
    renderAt('/glossary/gl_tuili', <GlossaryEntryPage />, '/glossary/:id')
    const page = await screen.findByTestId('glossary-entry')
    expect(within(page).getAllByTestId(/^entry-sense-/)).toHaveLength(entry.senses.length)
    expect(within(page).getByText(entry.senses[0].english)).toBeTruthy()
    expect(within(page).getByText(entry.senses[0].note!)).toBeTruthy()
    expect(within(page).getAllByText('Example (generated)').length).toBeGreaterThan(0)
    expect(within(page).getByText('Quoted from source')).toBeTruthy()
    expect(within(page).getByText(entry.senses[1].example_zh!)).toBeTruthy()
    expect(within(page).getByTestId('entry-related').textContent).toContain('Sample study')
  })

  it('keeps a saved id working after the entry was merged elsewhere (AC-19)', async () => {
    const user = userEvent.setup()
    renderAt('/glossary/gl_old_id', <GlossaryEntryPage />, '/glossary/:id')
    const page = await screen.findByTestId('glossary-entry')
    expect(within(page).getByTestId('entry-merged').textContent).toContain('gl_old_id')
    await user.click(within(page).getByTestId('save-word'))
    expect(isSaved(entry.id)).toBe(true)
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

describe('saved words + review mode (SAVE-01/02/03, AC-18)', () => {
  const savedNeijuan = {
    id: 'gl_neijuan',
    surface: neijuan.simplified,
    pinyin: neijuan.pinyin,
    english: 'stale snapshot gloss',
    sense_id: neijuan.senses[0].id,
    article_id: 'sample-2002',
  }
  const savedKaiyuan = { id: 'gl_kaiyuan', surface: '开源', pinyin: 'kāiyuán', english: 'open source' }

  const refreshed = (base: GlossaryEntry) => ({
    ...base,
    senses: base.senses.map((s, i) => (i === 0 ? { ...s, english: `live gloss for ${base.id}` } : s)),
    related_articles: [],
  })

  it('shows a saved word, refreshes the gloss from the glossary and removes it', async () => {
    const user = userEvent.setup()
    save(savedNeijuan)
    api.getEntry.mockImplementation(async () => refreshed(neijuan))
    renderAt('/saved', <SavedPage />)
    const row = await screen.findByTestId('saved-row-gl_neijuan')
    expect(row.textContent).toContain('内卷')
    expect(await within(row).findByText('live gloss for gl_neijuan')).toBeTruthy()
    expect(screen.getByTestId('saved-disclosure').textContent).toBe(
      'Saved in this browser only. Clearing site data removes them. Nothing is sent to our server.',
    )
    expect(screen.getByTestId('saved-article-gl_neijuan').getAttribute('href')).toBe('/a/sample-2002')

    await user.click(within(row).getByTestId('saved-remove-gl_neijuan'))
    await waitFor(() => expect(screen.queryByTestId('saved-row-gl_neijuan')).toBeNull())
    expect(list()).toHaveLength(0)
    expect(screen.getByTestId('saved-empty').textContent).toContain(
      'No saved words yet. Tap a dotted word in any article and choose Save.',
    )
  })

  it('filters locally and keeps the row removable when the entry disappeared (SAVE-05)', async () => {
    const user = userEvent.setup()
    save(savedNeijuan)
    save(savedKaiyuan)
    api.getEntry.mockImplementation(async (id: string) => {
      if (id === 'gl_neijuan') return refreshed(neijuan)
      throw notFound()
    })
    renderAt('/saved', <SavedPage />)
    await screen.findByTestId('saved-row-gl_kaiyuan')
    const gone = await screen.findByTestId('saved-gone-gl_kaiyuan')
    expect(gone.textContent).toContain('No longer in the glossary')
    expect(gone.textContent).toContain('open source') // the snapshot is not thrown away

    await user.type(screen.getByTestId('saved-search'), '内卷')
    await waitFor(() => expect(screen.queryByTestId('saved-row-gl_kaiyuan')).toBeNull())
    expect(screen.getByTestId('saved-row-gl_neijuan')).toBeTruthy()

    await user.clear(screen.getByTestId('saved-search'))
    await user.click(screen.getByTestId('saved-remove-gl_kaiyuan'))
    await waitFor(() => expect(screen.queryByTestId('saved-row-gl_kaiyuan')).toBeNull())
    expect(isSaved('gl_kaiyuan')).toBe(false)
  })

  it('review mode reveals one meaning at a time, moves with the keyboard and exits on Escape', async () => {
    const user = userEvent.setup()
    save(savedNeijuan)
    save(savedKaiyuan)
    api.getEntry.mockImplementation(async (id: string) => {
      const found = glossaryItems.find((e) => e.id === id)
      return found ? refreshed(found) : entry
    })
    renderAt('/saved', <SavedPage />)
    await screen.findByTestId('saved-row-gl_neijuan')
    await user.click(screen.getByTestId('saved-review'))

    const deck = screen.getByTestId('review-deck')
    expect(within(deck).getByRole('dialog').getAttribute('aria-modal')).toBe('true')
    expect(within(deck).getByTestId('review-progress').textContent).toBe('1 of 2')
    expect(within(deck).getByTestId('review-hidden')).toBeTruthy()

    await user.keyboard('{Space}')
    expect(await within(deck).findByTestId('review-meaning')).toBeTruthy()
    expect(within(deck).queryByTestId('review-hidden')).toBeNull()
    expect(within(deck).getByText(/^live gloss for gl_/)).toBeTruthy()

    await user.keyboard('{ArrowRight}')
    expect(within(deck).getByTestId('review-progress').textContent).toBe('2 of 2')
    expect(within(deck).getByTestId('review-hidden')).toBeTruthy() // the next card starts hidden
    expect((screen.getByTestId('review-next') as HTMLButtonElement).disabled).toBe(true)

    await user.keyboard('{ArrowLeft}')
    expect(within(deck).getByTestId('review-progress').textContent).toBe('1 of 2')

    await user.click(screen.getByTestId('review-reveal'))
    expect(within(deck).getByTestId('review-meaning')).toBeTruthy()

    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('review-deck')).toBeNull())
    expect(screen.getByTestId('saved-page')).toBeTruthy()
  })

  it('says when browser storage is blocked instead of faking the list (SAVE-03/AC-18)', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota exceeded')
    })
    renderAt('/saved', <SavedPage />)
    const notice = screen.getByTestId('saved-unavailable')
    expect(notice.textContent).toContain("This browser won't keep saved words.")
    expect(screen.queryByTestId('saved-list')).toBeNull()
    expect(screen.queryByTestId('saved-empty')).toBeNull()
    expect(localStorage.getItem(VOCAB_STORAGE_KEY)).toBeNull()
  })

  it('saving twice leaves one row (SAVE-01)', () => {
    save(savedNeijuan)
    save({ ...savedNeijuan, english: 'a corrected gloss' })
    renderAt('/saved', <SavedPage />)
    expect(screen.getAllByTestId('saved-row-gl_neijuan')).toHaveLength(1)
    expect(list()).toHaveLength(1)
  })
})
