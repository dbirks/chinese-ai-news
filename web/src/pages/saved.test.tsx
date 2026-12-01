// /saved on synthetic fixture data (SAVE-01/02/03/05, AC-18, D-033): the card/list word list, the
// band controls, and the swipe review deck — flip, keys, drag, the stored answer and the order the
// next pass starts in. Moved here from components/glossary/glossary.test.tsx for D-033.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { GlossaryEntry, Page, StoryCard } from '../api/types'
import { ApiError } from '../api/client'
import type { GlossaryEntryDetail } from '../api/glossary'
import glossaryJson from '../api/fixtures/glossary.json'
import entryJson from '../api/fixtures/entry.json'
import { list, read, save, VOCAB_STORAGE_KEY, type SaveInput } from '../lib/vocab'
import { SavedPage } from './SavedPage'
import styles from './SavedPage.module.css'

const api = vi.hoisted(() => ({ getEntry: vi.fn(), getGlossary: vi.fn() }))
vi.mock('../api/glossary', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/glossary')>()),
  ...api,
}))

const asPage = (value: unknown) => value as Page<GlossaryEntry>
const glossaryItems = asPage(glossaryJson).items
const related = (entryJson as unknown as GlossaryEntryDetail).related_articles
const fromArticle = related[0] as StoryCard // the article the saved-from column may name
const neijuan = glossaryItems.find((e) => e.id === 'gl_neijuan')!
const tuili = glossaryItems.find((e) => e.id === 'gl_tuili')!

const savedNeijuan = {
  id: 'gl_neijuan',
  surface: neijuan.simplified,
  pinyin: neijuan.pinyin,
  english: 'stale snapshot gloss',
  sense_id: neijuan.senses[0].id,
  article_id: fromArticle.id,
}
const savedTuili = {
  id: 'gl_tuili',
  surface: tuili.simplified,
  pinyin: tuili.pinyin,
  english: 'another snapshot gloss',
}

/** The saved-from column only ever shows a title the glossary handed us. */
function detailFor(entry: GlossaryEntry, withArticle: boolean): GlossaryEntryDetail {
  return {
    ...entry,
    senses: entry.senses.map((s, i) => (i === 0 ? { ...s, english: `live gloss for ${entry.id}` } : s)),
    related_articles: withArticle ? related : [],
  }
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/saved']}>
      <Routes>
        <Route path="/saved" element={<SavedPage />} />
        <Route path="/glossary/:id" element={<div data-testid="entry-page" />} />
        <Route path="/a/:id" element={<div data-testid="article-page" />} />
      </Routes>
    </MemoryRouter>,
  )
}

const cards = () => screen.getAllByTestId(/^saved-row-/)

/** Save with a chosen `saved_at`: two saves in the same millisecond are tie-broken by id, and the
 *  tests below need "newest saved first" to be deterministic. */
function saveAt(item: SaveInput, at: string) {
  save(item)
  const doc = JSON.parse(String(localStorage.getItem(VOCAB_STORAGE_KEY))) as {
    entries: Record<string, { saved_at: string }>
  }
  doc.entries[item.id].saved_at = at
  localStorage.setItem(VOCAB_STORAGE_KEY, JSON.stringify(doc))
}

const EARLIER = '2026-11-20T09:00:00Z' // 内卷: the older save
const LATER = '2026-11-21T09:00:00Z' // 推理: the newest save, so it leads
const reviewResult = (id: string) => read().entries[id]?.review_result
const savedAt = (id: string) => list().find((item) => item.id === id)?.saved_at

async function openDeck() {
  const user = await userEvent.setup()
  renderPage()
  await screen.findByTestId('saved-cards')
  await user.click(screen.getByTestId('saved-review'))
  const deck = screen.getByTestId('review-deck')
  return { user, deck }
}

beforeEach(() => {
  localStorage.clear()
  api.getGlossary.mockResolvedValue({ items: glossaryItems, next_cursor: null, total: glossaryItems.length })
  api.getEntry.mockImplementation(async (id: string) => {
    const found = glossaryItems.find((e) => e.id === id)
    if (!found) throw new ApiError(404, { code: 'not_found' })
    return detailFor(found, found.id === savedNeijuan.id)
  })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('saved words page (SAVE-02/03/05, D-033)', () => {
  it('shows cards by default: black lead card, hanzi, pinyin, live sense', async () => {
    saveAt(savedNeijuan, EARLIER)
    saveAt(savedTuili, LATER)
    renderPage()

    expect(screen.getByTestId('saved-disclosure').textContent).toBe(
      'Saved in this browser only. Clearing site data removes them.',
    )
    await screen.findByTestId('saved-cards')
    const items = cards()
    expect(items).toHaveLength(2)
    // newest saved first, and the lead card is the black one
    expect(items[0].getAttribute('data-testid')).toBe('saved-row-gl_tuili')
    expect(items[0].className).toContain(styles.cardLead)
    expect(items[1].className).not.toContain(styles.cardLead)

    expect(items[0].textContent).toContain('推理')
    expect(items[0].textContent).toContain(tuili.pinyin)
    await waitFor(() => expect(items[0].textContent).toContain('live gloss for gl_tuili'))
    expect(within(items[0]).getByTestId('saved-remove-gl_tuili')).toBeTruthy()
    expect(within(items[0]).getByRole('link', { name: /推理/ }).getAttribute('href')).toBe('/glossary/gl_tuili')
  })

  it('the × removes the word and the empty state says where to start (SAVE-02)', async () => {
    const user = userEvent.setup()
    saveAt(savedNeijuan, EARLIER)
    saveAt(savedTuili, LATER)
    renderPage()
    await screen.findByTestId('saved-cards')

    await user.click(within(cards()[0]).getByTestId('saved-remove-gl_tuili'))
    await waitFor(() => expect(cards()).toHaveLength(1))
    expect(list().map((item) => item.id)).toEqual(['gl_neijuan'])

    await user.click(within(cards()[0]).getByTestId('saved-remove-gl_neijuan'))
    const empty = await screen.findByTestId('saved-empty')
    expect(empty.textContent).toContain('No saved words yet.')
    expect(empty.textContent).toContain('Hover a dotted word in any article and click the bookmark')
    expect(list()).toHaveLength(0)
    expect(screen.queryByTestId('saved-review')).toBeNull() // no words, no deck
    expect(screen.queryByTestId('saved-search')).toBeNull()
  })

  it('saving the same word twice leaves one card (SAVE-01)', async () => {
    save(savedNeijuan)
    save({ ...savedNeijuan, english: 'a corrected gloss' })
    renderPage()
    await screen.findByTestId('saved-cards')
    expect(cards()).toHaveLength(1)
    expect(list()).toHaveLength(1)
  })

  it('the List switch adds the saved-from column and links the title we were given', async () => {
    const user = userEvent.setup()
    saveAt(savedNeijuan, EARLIER)
    saveAt(savedTuili, LATER)
    renderPage()
    await screen.findByTestId('saved-cards')

    await user.click(screen.getByTestId('saved-view-list'))
    const listEl = screen.getByTestId('saved-list')
    expect(within(listEl).getByText('中文')).toBeTruthy()
    expect(within(listEl).getByText('Pinyin')).toBeTruthy()
    expect(within(listEl).getByText('Meaning')).toBeTruthy()
    expect(within(listEl).getByText('Saved from')).toBeTruthy()
    expect(screen.getByTestId('saved-view-list').getAttribute('aria-pressed')).toBe('true')

    const from = await within(listEl).findByTestId('saved-article-gl_neijuan')
    expect(from.getAttribute('href')).toBe(`/a/${fromArticle.id}`)
    expect(from.textContent).toBe(fromArticle.title_en) // never a made-up title
    // gl_tuili has no related article in the fixture, so its cell stays empty rather than guessing
    expect(within(within(listEl).getByTestId('saved-row-gl_tuili')).queryByTestId('saved-article-gl_tuili')).toBeNull()

    await user.click(within(listEl).getByTestId('saved-remove-gl_tuili'))
    await waitFor(() => expect(cards()).toHaveLength(1))
    expect(screen.getByTestId('saved-list')).toBeTruthy() // the switch survives the change
  })

  it('filters the collection locally and says so when nothing matches (SAVE-02)', async () => {
    const user = userEvent.setup()
    saveAt(savedNeijuan, EARLIER)
    saveAt(savedTuili, LATER)
    renderPage()
    await screen.findByTestId('saved-cards')

    await user.type(screen.getByTestId('saved-search'), '内卷')
    await waitFor(() => expect(cards()).toHaveLength(1))
    expect(cards()[0].getAttribute('data-testid')).toBe('saved-row-gl_neijuan')
    expect(screen.getByTestId('saved-review').textContent).toContain('Review 1 word')

    await user.clear(screen.getByTestId('saved-search'))
    await user.type(screen.getByTestId('saved-search'), 'tuili') // pinyin without tones
    await waitFor(() => expect(cards()).toHaveLength(1))
    expect(cards()[0].getAttribute('data-testid')).toBe('saved-row-gl_tuili')

    await user.clear(screen.getByTestId('saved-search'))
    await user.type(screen.getByTestId('saved-search'), 'zzzz')
    expect(await screen.findByTestId('saved-no-match')).toBeTruthy()
    expect(screen.queryByTestId('saved-cards')).toBeNull()
  })

  it('keeps a vanished entry removable and says the gloss is only the local snapshot (SAVE-05)', async () => {
    const user = userEvent.setup()
    save({ ...savedTuili, english: 'a snapshot gloss from 2026' })
    api.getEntry.mockRejectedValue(new ApiError(404, { code: 'not_found' }))
    renderPage()

    const card = await screen.findByTestId('saved-row-gl_tuili')
    expect(await within(card).findByTestId('saved-gone-gl_tuili')).toBeTruthy()
    expect(card.textContent).toContain('a snapshot gloss from 2026')
    expect(card.textContent).toContain('No longer in the glossary')

    await user.click(within(card).getByTestId('saved-remove-gl_tuili'))
    await waitFor(() => expect(list()).toHaveLength(0))
  })

  it('says when browser storage is blocked instead of faking the list (SAVE-03/AC-18)', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota exceeded')
    })
    renderPage()
    const notice = screen.getByTestId('saved-unavailable')
    expect(notice.textContent).toContain("This browser won't keep saved words.")
    expect(screen.queryByTestId('saved-cards')).toBeNull()
    expect(screen.queryByTestId('saved-empty')).toBeNull()
    expect(localStorage.getItem(VOCAB_STORAGE_KEY)).toBeNull()
  })
})

describe('review deck (SAVE-02, AC-18, D-033)', () => {
  beforeEach(() => {
    saveAt(savedNeijuan, EARLIER)
    saveAt(savedTuili, LATER)
  })

  it('flips with Space, answers with ← / →, stores each answer and tallies at the end', async () => {
    const neijuanSavedAt = savedAt('gl_neijuan')
    const { user, deck } = await openDeck()
    expect(screen.getByTestId('saved-review').textContent).toContain('Review 2 words')
    expect(within(deck).getByRole('dialog').getAttribute('aria-modal')).toBe('true')
    expect(within(deck).getByTestId('review-progress').textContent).toBe('Reviewing · 1 of 2')
    expect(within(deck).getByTestId('review-hidden')).toBeTruthy() // meaning hidden
    expect(within(deck).queryByTestId('review-meaning')).toBeNull()

    await user.keyboard('{Space}')
    const meaning = await within(deck).findByTestId('review-meaning')
    await waitFor(() => expect(meaning.textContent).toContain('live gloss for gl_tuili'))
    expect(within(deck).getByTestId('review-bar').getAttribute('style')).toContain('width: 0%')

    await user.keyboard('{ArrowRight}') // knew it
    await waitFor(() => expect(within(deck).getByTestId('review-progress').textContent).toBe('Reviewing · 2 of 2'))
    expect(reviewResult('gl_tuili')).toBe('knew')
    expect(within(deck).getByTestId('review-hidden')).toBeTruthy() // the next card starts hidden

    await user.keyboard('{ArrowLeft}') // still learning
    const done = await within(deck).findByTestId('review-done')
    expect(within(done).getByTestId('review-tally').textContent).toBe('Knew 1 · still learning 1')
    expect(reviewResult('gl_neijuan')).toBe('learning')
    expect(read().entries['gl_neijuan'].reviewed_at).toBeTruthy()
    expect(savedAt('gl_neijuan')).toBe(neijuanSavedAt) // the save itself survives an answer
    await waitFor(() => expect(within(deck).getByTestId('review-bar').getAttribute('style')).toContain('width: 100%'))

    // "Review again" starts a second pass over the same words
    await user.click(within(done).getByTestId('review-again'))
    expect(within(deck).getByTestId('review-progress').textContent).toBe('Reviewing · 1 of 2')

    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('review-deck')).toBeNull())
    expect(screen.getByTestId('saved-page')).toBeTruthy()
  })

  it('the answer buttons work, and a tap on the card flips it', async () => {
    const { user, deck } = await openDeck()
    const card = within(deck).getByTestId('review-card')

    fireEvent.pointerDown(card, { clientX: 400, pointerId: 1 })
    fireEvent.pointerUp(card, { clientX: 400, pointerId: 1 })
    expect(await within(deck).findByTestId('review-meaning')).toBeTruthy() // a tap flips; it is not a swipe

    await user.click(within(deck).getByTestId('review-learning'))
    await waitFor(() => expect(within(deck).getByTestId('review-progress').textContent).toBe('Reviewing · 2 of 2'))
    expect(reviewResult('gl_tuili')).toBe('learning')

    await user.click(within(deck).getByTestId('review-knew'))
    expect(await within(deck).findByTestId('review-done')).toBeTruthy()
    expect(reviewResult('gl_neijuan')).toBe('knew')
  })

  it('dragging the card past 100px answers it in that direction', async () => {
    const { deck } = await openDeck()
    const card = within(deck).getByTestId('review-card')

    fireEvent.pointerDown(card, { clientX: 300, pointerId: 1 })
    fireEvent.pointerMove(card, { clientX: 412, pointerId: 1 })
    expect(within(deck).getByTestId('review-stamp-knew')).toBeTruthy() // the badge follows the drag
    fireEvent.pointerUp(card, { clientX: 412, pointerId: 1 })
    await waitFor(() => expect(within(deck).getByTestId('review-progress').textContent).toBe('Reviewing · 2 of 2'))
    expect(reviewResult('gl_tuili')).toBe('knew')

    // and a left drag means "still learning"
    const next = within(deck).getByTestId('review-card')
    fireEvent.pointerDown(next, { clientX: 300, pointerId: 1 })
    fireEvent.pointerMove(next, { clientX: 180, pointerId: 1 })
    expect(within(deck).getByTestId('review-stamp-learning')).toBeTruthy()
    fireEvent.pointerUp(next, { clientX: 180, pointerId: 1 })
    expect(await within(deck).findByTestId('review-done')).toBeTruthy()
    expect(reviewResult('gl_neijuan')).toBe('learning')
  })

  it('a short drag is neither an answer nor a flip', async () => {
    const { user, deck } = await openDeck()
    const card = within(deck).getByTestId('review-card')
    fireEvent.pointerDown(card, { clientX: 300, pointerId: 1 })
    fireEvent.pointerMove(card, { clientX: 340, pointerId: 1 })
    fireEvent.pointerUp(card, { clientX: 340, pointerId: 1 })
    expect(within(deck).getByTestId('review-progress').textContent).toBe('Reviewing · 1 of 2')
    expect(within(deck).queryByTestId('review-meaning')).toBeNull()
    expect(reviewResult('gl_tuili')).toBeUndefined() // the first card is the newest save
    await user.keyboard('{Escape}')
  })

  it('words answered "still learning" lead the next pass', async () => {
    const { user, deck } = await openDeck()
    expect(within(deck).getByTestId('review-card').textContent).toContain('推理') // newest first, nothing stored yet
    await user.keyboard('{ArrowRight}') // gl_tuili: knew
    await waitFor(() => expect(within(deck).getByTestId('review-progress').textContent).toBe('Reviewing · 2 of 2'))
    await user.keyboard('{ArrowLeft}') // gl_neijuan: still learning
    await within(deck).findByTestId('review-done')
    await user.click(within(deck).getByTestId('review-back'))
    await waitFor(() => expect(screen.queryByTestId('review-deck')).toBeNull())

    await user.click(screen.getByTestId('saved-review'))
    await waitFor(() => expect(screen.getByTestId('review-card').textContent).toContain('内卷'))
    await user.keyboard('{Space}')
    const meaning = await within(screen.getByTestId('review-deck')).findByTestId('review-meaning')
    await waitFor(() => expect(meaning.textContent).toContain('live gloss for gl_neijuan'))
  })

  it('Escape exits without answering anything', async () => {
    const { user, deck } = await openDeck()
    expect(within(deck).getByTestId('review-card')).toBeTruthy()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('review-deck')).toBeNull())
    expect(list()).toHaveLength(2)
    expect(reviewResult('gl_tuili')).toBeUndefined()
  })
})
