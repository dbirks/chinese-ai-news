// Article page behaviour on synthetic fixture data (READ-01/02, PROV-02, VER-03, ADM-03).
// No network: the article/correction endpoints are mocked, the data is src/api/fixtures/article.json.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { ArticleView } from '../../api/types'
import { ApiError } from '../../api/client'
import articleFixtureJson from '../../api/fixtures/article.json'
import { ArticlePage } from '../../pages/ArticlePage'

const api = vi.hoisted(() => ({ getArticle: vi.fn(), postCorrection: vi.fn() }))
vi.mock('../../api/articles', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/articles')>()),
  getArticle: api.getArticle,
  postCorrection: api.postCorrection,
}))

const fixture = articleFixtureJson as unknown as ArticleView

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

/** Control the ≥1100px breakpoint: 'true' puts provenance in the rail, 'false' folds it at the end. */
function stubMatchMedia(wide: boolean): void {
  const matchMedia = (query: string) => ({
    matches: wide && query.includes('1100'),
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })
  vi.stubGlobal('matchMedia', matchMedia)
}

function renderRoute(id: string = fixture.id) {
  return render(
    <MemoryRouter initialEntries={[`/a/${id}`]}>
      <Routes>
        <Route path="/a/:id" element={<ArticlePage />} />
      </Routes>
    </MemoryRouter>,
  )
}

function renderArticle(article: ArticleView = fixture) {
  api.getArticle.mockResolvedValue(article)
  return renderRoute(article.id)
}

beforeEach(() => {
  window.localStorage.clear()
  stubMatchMedia(true)
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('article page — reading modes', () => {
  it('shows a skeleton, then the title, both language tabs and the full-text badge', async () => {
    renderArticle()
    expect(screen.getByTestId('article-loading')).toBeTruthy()

    const title = await screen.findByTestId('article-title')
    expect(title.textContent).toBe(fixture.title_en)

    const tabs = screen.getAllByRole('tab').map((tab) => tab.textContent)
    expect(tabs).toEqual(['English', '中文', 'Both'])
    expect(screen.getByRole('tab', { name: 'English' }).getAttribute('aria-selected')).toBe('true')

    expect(screen.getByTestId('mode-badge').textContent).toBe('Full translation')
    expect(screen.getByTestId('reading-view')).toBeTruthy()
    expect(screen.getByTestId('original-link').getAttribute('href')).toBe(fixture.original_url)
    expect(screen.getByTestId('original-link').getAttribute('rel')).toBe('noopener noreferrer')
    expect(screen.getByTestId('original-link').getAttribute('target')).toBe('_blank')
  })

  it('keeps both language tabs after switching, and shows the Chinese text under 中文', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    await user.click(screen.getByRole('tab', { name: '中文' }))
    expect(screen.getByRole('tab', { name: '中文' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('tab', { name: 'English' })).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Both' })).toBeTruthy()

    const first = document.getElementById('seg-s1')
    expect(first).toBeTruthy()
    expect(first!.querySelector('[lang="zh-Hans"]')).toBeTruthy()
    expect(first!.textContent).toContain('示例实验室')

    await user.click(screen.getByRole('tab', { name: 'Both' }))
    expect(first!.querySelector('[lang="zh-Hans"]')).toBeTruthy()
    expect(first!.querySelector('[lang="en"]')).toBeTruthy()

    await user.click(screen.getByRole('tab', { name: 'English' }))
    expect(screen.getByRole('tab', { name: 'English' }).getAttribute('aria-selected')).toBe('true')
    expect(first!.querySelector('[lang="zh-Hans"]')).toBeNull()

    // the tablist is keyboard-operable (arrow keys move the selection, focus follows)
    screen.getByRole('tab', { name: 'English' }).focus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: '中文' }).getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: '中文' }))
  })

  it('wires the annotation layer into the TL;DR and the reading column', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    // summary-layer annotation on a TL;DR claim (ANN-03)
    expect(within(screen.getByTestId('tldr')).getByTestId('ann-ann_sample_5')).toBeTruthy()
    // learning vocabulary stays hidden until Mandarin highlights is on (VOC-05)
    expect(screen.queryByTestId('ann-ann_sample_4')).toBeNull()
    await user.click(screen.getByTestId('toggle-learning'))
    expect(await screen.findByTestId('ann-ann_sample_4')).toBeTruthy()

    // one shared card provider: clicking a reading trigger opens its context card
    await user.click(screen.getByTestId('ann-ann_sample_1'))
    const card = await screen.findByTestId('context-card')
    expect(card.textContent).toContain('内卷')
  })

  it('renders no reading view for a summary-only article and says why (READ-02, VER-05)', async () => {
    const summaryOnly = clone(fixture)
    summaryOnly.mode = 'summary_only'
    summaryOnly.reading = {
      mode: 'summary_only',
      reason: 'rights allow summaries and links only for this source',
      segments: [],
    }
    renderArticle(summaryOnly)
    await screen.findByTestId('article-title')

    expect(screen.queryByTestId('reading-view')).toBeNull()
    expect(screen.getByTestId('mode-badge').textContent).toBe('Summary only')
    const line = screen.getByTestId('mode-line').textContent ?? ''
    expect(line).toContain('Why there is no more text here')
    expect(line).toContain('Rights allow summaries and links only for this source')
    // the summary itself is still labelled as generated, not a translation
    expect(screen.getByTestId('tldr').textContent).toContain('Generated summary — not a translation')
  })

  it('says there is no summary when the article has none', async () => {
    const bare = clone(fixture)
    bare.tldr = null
    bare.mode = 'link_only'
    bare.reading = { mode: 'link_only', reason: 'the source permits links only', segments: [] }
    renderArticle(bare)
    await screen.findByTestId('article-title')
    expect(screen.getByTestId('tldr-empty').textContent).toContain(
      'No summary yet — only the title and link are available.',
    )
    expect(screen.getByTestId('mode-badge').textContent).toBe('Link only')
  })
})

describe('article page — provenance', () => {
  it('discloses that the reviewer was the same model, not an independent check (VER-03)', async () => {
    renderArticle()
    const panel = await screen.findByTestId('provenance')
    const text = panel.textContent ?? ''
    expect(text).toContain('Translated from Simplified Chinese')
    expect(text).toContain('llm_collective / sample-translator@2.1')
    expect(text).toContain('sample-verifier@1 · the same model — not an independent check')
    expect(text).toContain('Passed with minor issues (2)')
    expect(text).toContain('factual claims not independently verified')
    expect(text).toContain('Translation version 2 · source revision 7')
    // the summary was reviewed by a different model, so that line says so
    expect(text).toContain('a different model')
  })

  it('labels an unreported model id as unavailable instead of guessing (PROV-01)', async () => {
    const unknown = clone(fixture)
    unknown.provenance.translation!.run.resolved_model = null
    renderArticle(unknown)
    const panel = await screen.findByTestId('provenance')
    expect(panel.textContent).toContain('sample-translator@2 (reported id unavailable)')
  })

  it('shows an editor review as a human review (VER-06)', async () => {
    const human = clone(fixture)
    human.provenance.translation!.review = {
      result: 'passed',
      reviewer_kind: 'human',
      reviewer: 'editor-a',
      independent: false,
      scope: 'full',
      completed_at: '2026-11-28T19:00:00Z',
      minor_findings: 0,
    }
    renderArticle(human)
    const panel = await screen.findByTestId('provenance')
    expect(panel.textContent).toContain('Reviewed by an editor')
  })

  it('lists the five distinct events with their own times (PROV-03)', async () => {
    renderArticle()
    const times = await screen.findByTestId('provenance-times')
    const labels = Array.from(times.querySelectorAll('dt')).map((dt) => dt.textContent)
    expect(labels).toEqual([
      'Source published',
      'Found by us',
      'Translated',
      'Reviewed',
      'Last updated',
    ])
  })

  it('folds provenance to the end of the column on narrow screens', async () => {
    stubMatchMedia(false)
    renderArticle()
    await screen.findByTestId('article-title')
    expect(screen.getByTestId('provenance-fold')).toBeTruthy()
    expect(screen.getByTestId('toggles-bar')).toBeTruthy()
  })
})

describe('article page — corrections', () => {
  it('sends a report and confirms an editor will look at it (ADM-03)', async () => {
    const user = userEvent.setup()
    api.postCorrection.mockResolvedValue({ id: 'cor_1', status: 'received' })
    renderArticle()
    await screen.findByTestId('article-title')

    await user.click(screen.getByTestId('correction-open'))
    await user.selectOptions(screen.getByTestId('correction-category'), 'mistranslation')
    await user.selectOptions(screen.getByTestId('correction-segment'), 's2')
    await user.type(
      screen.getByTestId('correction-message'),
      'Paragraph two renders 显存带宽 as "cpu memory"; it should be memory bandwidth.',
    )
    await user.click(screen.getByTestId('correction-submit'))

    const done = await screen.findByTestId('correction-done')
    expect(done.textContent).toContain('Thanks — an editor will look at this.')
    expect(api.postCorrection).toHaveBeenCalledWith({
      target_type: 'article',
      target_id: fixture.id,
      segment_id: 's2',
      category: 'mistranslation',
      message: 'Paragraph two renders 显存带宽 as "cpu memory"; it should be memory bandwidth.',
      contact: null,
    })
  })

  it('validates the message inline before sending anything', async () => {
    const user = userEvent.setup()
    api.postCorrection.mockResolvedValue({ id: 'cor_1', status: 'received' })
    renderArticle()
    await screen.findByTestId('article-title')
    await user.click(screen.getByTestId('correction-open'))
    await user.click(screen.getByTestId('correction-submit'))

    expect(screen.queryByTestId('correction-error')).toBeNull()
    const errors = screen.getAllByRole('alert').map((el) => el.textContent)
    expect(errors).toContain('Pick what the problem is.')
    expect(api.postCorrection).not.toHaveBeenCalled()
  })

  it('explains the rate limit when the API returns 429', async () => {
    const user = userEvent.setup()
    api.postCorrection.mockRejectedValue(
      new ApiError(429, { detail: { code: 'rate_limited', message: 'Too many corrections submitted.' } }),
    )
    renderArticle()
    await screen.findByTestId('article-title')
    await user.click(screen.getByTestId('correction-open'))
    await user.selectOptions(screen.getByTestId('correction-category'), 'other')
    await user.type(screen.getByTestId('correction-message'), 'A short but real report about this piece.')
    await user.click(screen.getByTestId('correction-submit'))

    const error = await screen.findByTestId('correction-error')
    expect(error.textContent).toBe('Too many reports from this browser; try again later.')
  })

  it('shows published correction notes at the top of the body', async () => {
    const corrected = clone(fixture)
    corrected.corrections = [{ public_note: 'An earlier version mistranslated the model name.', at: '2026-11-29T09:00:00Z' }]
    renderArticle(corrected)
    const note = await screen.findByTestId('correction-note-0')
    expect(note.textContent).toContain('Correction')
    expect(note.textContent).toContain('An earlier version mistranslated the model name.')
  })
})

describe('article page — failure states', () => {
  it('states a withdrawn article without showing any content (410)', async () => {
    api.getArticle.mockRejectedValue(
      new ApiError(410, { withdrawn: true, reason: 'The source asked us to take this piece down.' }),
    )
    renderRoute()
    const gone = await screen.findByTestId('article-gone')
    expect(gone.textContent).toContain('This article has been withdrawn.')
    expect(gone.textContent).toContain('The source asked us to take this piece down.')
    expect(screen.queryByTestId('article-title')).toBeNull()
    expect(screen.queryByTestId('reading-view')).toBeNull()
    expect(screen.queryByTestId('tldr')).toBeNull()
  })

  it('states an unknown article (404)', async () => {
    api.getArticle.mockRejectedValue(new ApiError(404, { detail: { code: 'not_found' } }))
    renderRoute()
    const missing = await screen.findByTestId('article-missing')
    expect(missing.textContent).toContain("We couldn't find that article.")
  })

  it('retries a network failure', async () => {
    const user = userEvent.setup()
    api.getArticle.mockRejectedValueOnce(new Error('offline'))
    api.getArticle.mockResolvedValue(fixture)
    renderRoute()
    const error = await screen.findByTestId('article-error')
    await user.click(within(error).getByTestId('article-retry'))
    expect(await screen.findByTestId('article-title')).toBeTruthy()
    expect(api.getArticle).toHaveBeenCalledTimes(2)
  })

  it('lists related stories without exceeding four', async () => {
    const related = clone(fixture)
    const card = { ...fixture, id: 'rel-1', title_en: 'Sample related piece' }
    related.related = [card, { ...card, id: 'rel-2' }, { ...card, id: 'rel-3' }, { ...card, id: 'rel-4' }, { ...card, id: 'rel-5' }]
    renderArticle(related)
    await screen.findByTestId('related')
    expect(screen.getAllByTestId('story-item')).toHaveLength(4)
  })
})
