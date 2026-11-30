// Article page behaviour on synthetic fixture data (READ-01/02, PROV-02/03, VER-03/05, ADM-04).
// No network: the article endpoint is mocked, the data is src/api/fixtures/article.json.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { ArticleView } from '../../api/types'
import { ApiError } from '../../api/client'
import articleFixtureJson from '../../api/fixtures/article.json'
import { ArticlePage } from '../../pages/ArticlePage'

const api = vi.hoisted(() => ({ getArticle: vi.fn() }))
vi.mock('../../api/articles', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/articles')>()),
  getArticle: api.getArticle,
}))

const fixture = articleFixtureJson as unknown as ArticleView

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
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
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('article page — header', () => {
  it('shows the section, the headline, and source · author · published date', async () => {
    renderArticle()
    expect(screen.getByTestId('article-loading')).toBeTruthy()

    const title = await screen.findByTestId('article-title')
    expect(title.textContent).toBe(fixture.title_en)

    const kicker = (await screen.findByTestId('article-header')).querySelector('p')
    expect(kicker?.textContent).toContain('Models & Research')
    // the raw forms list is gone; only the opinion/interview flag stays
    expect(kicker?.textContent).not.toContain('analysis')
    expect(screen.getByTestId('form-chip-interview').textContent).toBe('interview')

    const meta = screen.getByTestId('article-meta').textContent ?? ''
    expect(meta).toBe('Example Lab Blog · Sample Author · published Nov 28')
    expect(meta).not.toMatch(/unknown/i)
    const stamped = Array.from(screen.getByTestId('article-meta').querySelectorAll('[title]'))
      .map((el) => el.getAttribute('title'))
      .filter(Boolean)
    expect(stamped).toContain('2026-11-28 17:45:00 UTC')

    expect(screen.getByTestId('original-link').getAttribute('href')).toBe(fixture.original_url)
    expect(screen.getByTestId('original-link').getAttribute('rel')).toBe('noopener noreferrer')
    expect(screen.getByTestId('original-link').getAttribute('target')).toBe('_blank')
  })

  it('never repeats the Chinese headline under the title', async () => {
    renderArticle()
    const header = await screen.findByTestId('article-header')
    expect(header.textContent).not.toContain(fixture.title_zh!)
  })

  it('says "found …" instead of an unknown date when the article has no publication time', async () => {
    const undated = clone(fixture)
    undated.published_at = null
    renderArticle(undated)
    const meta = (await screen.findByTestId('article-meta')).textContent ?? ''
    expect(meta).toMatch(/found \w+ \d+/)
    expect(meta).not.toMatch(/unknown/i)
  })

  it('drops the author segment entirely when no author is known', async () => {
    const anonymous = clone(fixture)
    anonymous.author = null
    renderArticle(anonymous)
    const meta = (await screen.findByTestId('article-meta')).textContent ?? ''
    expect(meta).toBe('Example Lab Blog · published Nov 28')
  })

  it('shows no reading-mode badge and no right rail (single centred column)', async () => {
    const { container } = renderArticle()
    await screen.findByTestId('article-title')
    expect(screen.queryByTestId('mode-line')).toBeNull()
    expect(screen.queryByTestId('mode-badge')).toBeNull()
    expect(container.querySelector('aside')).toBeNull()
  })
})

describe('article page — reading column', () => {
  it('defaults to English and lists both other tabs', async () => {
    renderArticle()
    await screen.findByTestId('article-title')

    const tabs = screen.getAllByRole('tab').map((tab) => tab.textContent)
    expect(tabs).toEqual(['English', '中文', 'Both'])
    expect(screen.getByRole('tab', { name: 'English' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByTestId('reading-view')).toBeTruthy()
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

  it('shows each reader switch only where it does something (VOC-05/07)', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    // English tab: a learning_only annotation lives on the en layer, no pinyin without the zh layer
    expect(screen.getByTestId('toggle-learning')).toBeTruthy()
    expect(screen.queryByTestId('toggle-pinyin')).toBeNull()

    await user.click(screen.getByRole('tab', { name: '中文' }))
    expect(screen.queryByTestId('toggle-learning')).toBeNull()
    expect(screen.getByTestId('toggle-pinyin')).toBeTruthy()

    await user.click(screen.getByRole('tab', { name: 'Both' }))
    expect(screen.getByTestId('toggle-pinyin')).toBeTruthy()
  })

  it('hides both switches when nothing on screen can use them', async () => {
    const bare = clone(fixture)
    bare.annotations = (bare.annotations ?? []).filter((a) => a.layer === 'summary')
    renderArticle(bare)
    await screen.findByTestId('article-title')
    expect(screen.queryByTestId('reading-toggles')).toBeNull()
  })

  it('wires the annotation layer into the summary and the reading column', async () => {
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

  it('renders no reading view for a summary-only article (READ-02, VER-05)', async () => {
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
    expect(screen.queryByTestId('mode-badge')).toBeNull()
    // the summary block never claims to be a translation
    expect(screen.getByTestId('tldr').textContent).not.toContain('not a translation')
  })
})

describe('article page — summary block', () => {
  it('is headed "Summary" with no generated-summary, argument or paragraph labels', async () => {
    renderArticle()
    const block = await screen.findByTestId('tldr')
    expect(within(block).getByRole('heading', { name: 'Summary' })).toBeTruthy()
    const text = block.textContent ?? ''
    expect(text).not.toContain('TL;DR')
    expect(text).not.toContain('Generated summary')
    expect(text).not.toMatch(/the argument/i)
    expect(text).not.toContain('¶')
    expect(text).not.toMatch(/attributed opinion|author’s claim|claimed finding|announcement/i)
  })

  it('keeps the thesis as the first line and the speaker prefix on an attributed claim', async () => {
    renderArticle()
    const block = await screen.findByTestId('tldr')
    expect(within(block).getByTestId('tldr-thesis').textContent).toContain(fixture.tldr!.thesis!)
    expect(within(block).getByTestId('tldr-speaker-0').textContent).toBe(
      fixture.tldr!.claims[0].speaker,
    )
    expect(within(block).getAllByTestId('tldr-caveat').length).toBe(fixture.tldr!.caveats.length)
  })

  it('leaves out a speaker label that is still in Chinese (summaries are English-only)', async () => {
    const zh = clone(fixture)
    zh.tldr!.claims[0].speaker = '林發立'
    renderArticle(zh)
    const block = await screen.findByTestId('tldr')
    expect(within(block).queryByTestId('tldr-speaker-0')).toBeNull()
    expect(block.textContent).not.toContain('林發立')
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
  })

  it('states the input scope when the summariser saw less than the whole text', async () => {
    const partial = clone(fixture)
    partial.tldr!.input_scope = 'feed_excerpt'
    renderArticle(partial)
    const scope = await screen.findByTestId('tldr-scope')
    expect(scope.textContent).toContain('Summarized from the feed excerpt only')
  })
})

describe('article page — how this was made', () => {
  it('names the models in friendly words, with the date and the no-fact-check caveat', async () => {
    const made = clone(fixture)
    made.provenance.translation!.run.resolved_model = 'david-birks/qwen3-8-flash-next'
    made.provenance.translation!.review!.reviewer = 'david-birks/inkling-2-mini'
    made.provenance.translation!.review!.independent = true
    made.provenance.summary!.run.resolved_model = 'david-birks/qwen3-8-flash-next'
    made.provenance.summary!.review!.reviewer = 'david-birks/inkling-2-mini'
    renderArticle(made)

    const box = await screen.findByTestId('how-made')
    const text = box.textContent ?? ''
    expect(text).toContain('How this was made')
    expect(text).toContain(
      'Translated by Qwen 3.8 Flash Next · checked by Inkling 2 Mini on Nov 28, 2026.',
    )
    expect(text).toContain('Summary by Qwen 3.8 Flash Next · checked by Inkling 2 Mini.')
    expect(text).toContain(
      'The check compares the English with the Chinese original; it does not fact-check the article.',
    )
    // provider names, raw ids and version numbers stay out of the reader's way
    expect(text).not.toContain('llm_collective')
    expect(text).not.toContain('sample-translator@')
    expect(text).not.toMatch(/a different model/i)
    expect(text).not.toMatch(/\d{2}:\d{2}/)
  })

  it('labels a same-model check honestly (VER-03)', async () => {
    renderArticle()
    const box = await screen.findByTestId('how-made')
    // the fixture's translation was checked by the same model it was translated with
    expect(box.textContent).toContain('checked by Sample Verifier (self-checked)')
    // …while the summary was checked by another one, so that line says no such thing
    const summaryLine = within(box).getByTestId('how-made-summary').textContent ?? ''
    expect(summaryLine).not.toContain('self-checked')
  })

  it('says an editor reviewed the piece when the reviewer was human (VER-06)', async () => {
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
    const box = await screen.findByTestId('how-made')
    expect(box.textContent).toContain('checked by an editor')
    expect(box.textContent).not.toContain('self-checked')
  })

  it('omits the translation sentence when no translation is published', async () => {
    const noTranslation = clone(fixture)
    noTranslation.provenance.translation = null
    renderArticle(noTranslation)
    const box = await screen.findByTestId('how-made')
    expect(within(box).queryByTestId('how-made-translated')).toBeNull()
    expect(within(box).getByTestId('how-made-summary').textContent).toContain('Summary by')
  })

  it('keeps the exact stamps in a collapsed Details list', async () => {
    renderArticle()
    const details = (await screen.findByTestId('how-made-details')) as HTMLDetailsElement
    expect(details.tagName).toBe('DETAILS')
    expect(details.open).toBe(false)
    const labels = Array.from(details.querySelectorAll('dt')).map((dt) => dt.textContent)
    expect(labels).toEqual(['Source published', 'Found by us', 'Translated', 'Reviewed', 'Last updated'])
    // dates only — the processing clock never shows a time to readers
    expect(details.textContent).not.toMatch(/\d{2}:\d{2}/)
  })
})

describe('article page — corrections', () => {
  it('has no report-a-problem control on the page', async () => {
    renderArticle()
    await screen.findByTestId('article-title')
    expect(screen.queryByTestId('correction-open')).toBeNull()
    expect(screen.queryByText(/report a problem/i)).toBeNull()
  })

  it('shows published correction notes at the top of the body', async () => {
    const corrected = clone(fixture)
    corrected.corrections = [
      { public_note: 'An earlier version mistranslated the model name.', at: '2026-11-29T09:00:00Z' },
    ]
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
    related.related = [
      card,
      { ...card, id: 'rel-2' },
      { ...card, id: 'rel-3' },
      { ...card, id: 'rel-4' },
      { ...card, id: 'rel-5' },
    ]
    renderArticle(related)
    await screen.findByTestId('related')
    expect(screen.getAllByTestId('story-item')).toHaveLength(4)
  })
})
