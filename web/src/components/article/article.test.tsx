// D-033 article page on synthetic fixture data (READ-01/02, SUM-01/02, PROV-02/03, VER-03/05/06,
// ADM-04, UX-04, ANN-03/04): the black band with the word-split Chinese title and "In short", the
// English reading column with the "Original Chinese" switch, the author/words/provenance rail, the
// related list, and the honest failure states.
// No network: the article endpoint is mocked, the data is src/api/fixtures/article.json.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { ArticleView } from '../../api/types'
import { ApiError } from '../../api/client'
import articleFixtureJson from '../../api/fixtures/article.json'
import { isSaved } from '../../lib/vocab'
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

describe('header band', () => {
  it('shows the kicker, the headline and author · source · published time', async () => {
    renderArticle()
    expect(screen.getByTestId('article-loading')).toBeTruthy()

    const header = await screen.findByTestId('article-header')
    const title = screen.getByTestId('article-title')
    expect(title.textContent).toBe(fixture.title_en)
    expect(header.querySelector('h1')).toBe(title)

    expect(screen.getByTestId('article-kicker').textContent).toBe('Models & Research · Interview')
    // the raw forms list is gone; the opinion/interview flag stays in words (OPN-02)
    expect(screen.getByTestId('article-kicker').textContent).not.toContain('analysis')

    const meta = screen.getByTestId('article-meta').textContent ?? ''
    expect(meta).toContain('Sample Author')
    expect(meta).toContain('Example Lab Blog')
    expect(meta).toMatch(/Nov 28/)
    expect(meta).not.toMatch(/unknown/i)
    const stamped = Array.from(screen.getByTestId('article-meta').querySelectorAll('[title]'))
      .map((el) => el.getAttribute('title'))
      .filter(Boolean)
    expect(stamped).toContain('2026-11-28 17:45:00 UTC')
  })

  it('says "found …" instead of an unknown date, and drops a missing author', async () => {
    const undated = clone(fixture)
    undated.published_at = null
    undated.author = null
    renderArticle(undated)
    const meta = (await screen.findByTestId('article-meta')).textContent ?? ''
    expect(meta).toMatch(/found \w+ \d+/)
    expect(meta).not.toMatch(/unknown/i)
    expect(meta.startsWith('Example Lab Blog')).toBe(true)
  })

  it('splits the Chinese title into hoverable words, with a card above each one', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    const row = screen.getByTestId('title-gloss')
    // every glossed word is a button; the ones the model could not gloss are not
    expect(within(row).getAllByRole('button').length).toBe(
      fixture.title_gloss!.words.filter((w) => w.pinyin && w.en).length,
    )
    const words = [...fixture.title_gloss!.words]
    const splitIndex = words.findIndex((w) => w.zh === '内卷')
    const trigger = screen.getByTestId(`title-word-${splitIndex}`)
    expect(trigger.textContent).toBe('内卷')
    expect(screen.getByText('稀疏注意力').closest('button')).toBeTruthy()

    await user.click(trigger)
    const card = await screen.findByTestId(`title-card-${splitIndex}`)
    expect(within(card).getByText('内卷')).toBeTruthy()
    expect(within(card).getByText('nèijuǎn')).toBeTruthy()
    expect(within(card).getByText(/involution/i)).toBeTruthy()
    // the card never invents: it names the model that actually made the split
    expect(within(card).getByText('Word split by Sample Title Splitter')).toBeTruthy()

    await user.keyboard('{Escape}')
    expect(screen.queryByTestId(`title-card-${splitIndex}`)).toBeNull()
  })

  it('leaves punctuation and Latin tokens plain', async () => {
    renderArticle()
    await screen.findByTestId('article-title')
    const row = screen.getByTestId('title-gloss')
    const plain = within(row).getAllByText('：')
    expect(plain[0].tagName).not.toBe('BUTTON')
    expect(within(row).queryByTestId(/^title-word-1$/)).toBeNull()
  })

  it('shows the published Chinese title unsplit when the record has no word split', async () => {
    const bare = clone(fixture)
    bare.title_gloss = null
    renderArticle(bare)
    await screen.findByTestId('article-title')
    const plain = await screen.findByTestId('article-title-zh')
    expect(plain.textContent).toBe(fixture.title_zh)
    expect(plain.getAttribute('lang')).toBe('zh-Hans')
    expect(screen.queryByTestId('title-gloss')).toBeNull()
    expect(screen.queryByTestId(/^title-word-/)).toBeNull()
  })
})

describe('in short', () => {
  it('labels the block "In short" and lists the claims, the thesis and the caveat', async () => {
    renderArticle()
    const block = await screen.findByTestId('tldr')
    expect(within(block).getByRole('heading', { name: 'In short' })).toBeTruthy()
    expect(within(block).getByTestId('tldr-thesis').textContent).toContain(fixture.tldr!.thesis!)
    expect(within(block).getAllByTestId('tldr-claim-0')).toHaveLength(1)
    expect(within(block).getAllByTestId(/^tldr-claim-/)).toHaveLength(fixture.tldr!.claims.length)
    expect(within(block).getByTestId('tldr-speaker-0').textContent).toBe(fixture.tldr!.claims[0].speaker)
    const caveats = within(block).getAllByTestId('tldr-caveat')
    expect(caveats).toHaveLength(fixture.tldr!.caveats.length)
    expect(caveats[0].textContent).toBe(`Caveat: ${fixture.tldr!.caveats[0]}`)

    const text = block.textContent ?? ''
    expect(text).not.toContain('TL;DR')
    expect(text).not.toMatch(/generated summary/i)
    expect(text).not.toContain('¶')
  })

  it('keeps the summary annotations live on the claims', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('tldr')
    await user.click(screen.getByTestId('ann-ann_sample_5'))
    const card = await screen.findByTestId('context-card')
    expect(card.textContent).toContain('开源')
  })

  it('leaves out a speaker label still in Chinese and states the input scope', async () => {
    const zh = clone(fixture)
    zh.tldr!.claims[0].speaker = '林發立'
    zh.tldr!.input_scope = 'feed_excerpt'
    renderArticle(zh)
    const block = await screen.findByTestId('tldr')
    expect(within(block).queryByTestId('tldr-speaker-0')).toBeNull()
    expect(block.textContent).not.toContain('林發立')
    expect(within(block).getByTestId('tldr-scope').textContent).toContain('feed excerpt only')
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
    // and the page says so where the text would have been
    expect(screen.getByTestId('reading-none').textContent).toContain('does not let us publish the text')
  })

  it('builds one honest line from mode, review result and word count', async () => {
    renderArticle()
    const facts = await screen.findByTestId('reading-facts')
    expect(facts.textContent).toMatch(/^Full translation · reviewed · \d+ min read$/)
  })

  it('never claims a check it does not have and drops "min read" without text', async () => {
    const unchecked = clone(fixture)
    unchecked.reading = { mode: 'summary_only', reason: 'rights', segments: [] }
    unchecked.mode = 'summary_only'
    unchecked.provenance.translation = null
    renderArticle(unchecked)
    const facts = await screen.findByTestId('reading-facts')
    expect(facts.textContent).toBe('Summary only')
  })
})

describe('reading column', () => {
  it('is English only by default and puts each paragraph’s original underneath when asked', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    const view = screen.getByTestId('reading-view')
    expect(screen.getByTestId('segment-s1').textContent).toContain('In a sample interview')
    expect(screen.queryByTestId('original-s1')).toBeNull()
    expect(view.textContent).not.toContain('示例实验室')

    await user.click(screen.getByTestId('toggle-zh'))
    const block = await screen.findByTestId('original-s1')
    expect(block.textContent).toContain('示例采访中')
    expect(block.querySelector('[lang="zh-Hans"]')).toBeTruthy()
    // one switch, not a per-paragraph control
    expect(screen.getAllByTestId(/^toggle-zh$/)).toHaveLength(1)
    expect(screen.queryAllByRole('tab')).toHaveLength(0)

    await user.click(screen.getByTestId('toggle-zh'))
    await waitFor(() => expect(screen.queryByTestId('original-s1')).toBeNull())
  })

  it('shows each reader switch only where it can do something (VOC-05/07)', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    // English layer: a learning_only term lives there, pinyin has nothing to do yet
    expect(screen.getByTestId('toggle-learning')).toBeTruthy()
    expect(screen.queryByTestId('toggle-pinyin')).toBeNull()

    await user.click(screen.getByTestId('toggle-zh'))
    expect(await screen.findByTestId('toggle-pinyin')).toBeTruthy()

    // Mandarin highlights reveal the vocabulary term the English text carries (VOC-05)
    expect(screen.queryByTestId('ann-ann_sample_4')).toBeNull()
    await user.click(screen.getByTestId('toggle-learning'))
    expect(await screen.findByTestId('ann-ann_sample_4')).toBeTruthy()
  })

  it('shows pinyin over the Chinese original only when the reader asks for it', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')
    await user.click(screen.getByTestId('toggle-zh'))
    await user.click(await screen.findByTestId('toggle-pinyin'))

    const original = await screen.findByTestId('original-text-s3')
    const trigger = within(original).getByTestId('ann-ann_sample_3')
    expect(trigger.querySelector('rt')?.textContent).toBe('jí')
  })

  it('keeps the paragraph anchors a #seg- link needs', async () => {
    renderArticle()
    await screen.findByTestId('article-title')
    expect(document.getElementById('seg-s2')).toBeTruthy()
    expect(screen.queryByTestId(/^permalink-/)).toBeNull()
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
    expect(screen.queryByTestId('mode-line')).toBeNull()
    expect(screen.getByTestId('tldr').textContent).not.toContain('not a translation')
  })
})

describe('term and name cards', () => {
  it('opens the D-033 term card above a glossary word in the English text', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    await user.click(screen.getByTestId('ann-ann_sample_1'))
    const card = await screen.findByTestId('context-card')
    expect(card.getAttribute('data-kind')).toBe('vocab')
    expect(card.textContent).toContain('内卷')
    expect(card.textContent).toContain('nèijuǎn')
    expect(card.textContent).toContain('excessive or self-defeating competition')
    expect(card.textContent).toContain('competitive pressure that lowers returns')
    // other readings are kept apart from the one this passage uses (ANN-05)
    expect(card.textContent).toContain('anthropology')
    expect(within(card).getByTestId('card-glossary-link').getAttribute('href')).toBe('/glossary/gl_neijuan')
    // the bookmark is the save control
    expect(within(card).getByTestId('save-word').getAttribute('aria-pressed')).toBe('false')
    expect(within(card).queryByText('Senses')).toBeNull()
  })

  it('keeps the person card on the D-031 content', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    await user.click(screen.getByTestId('ann-ann_sample_2'))
    const card = await screen.findByTestId('context-card')
    expect(card.getAttribute('data-kind')).toBe('person')
    expect(card.textContent).toContain('Dr. Lin Yi')
    expect(card.textContent).toContain('Example Lab engineer')
    expect(card.textContent).toContain('Profile not yet reviewed.')
    expect(within(card).queryByTestId('save-word')).toBeNull()
  })

  it('opens on hover in a hover-capable viewport and closes when the pointer leaves', async () => {
    vi.stubGlobal(
      'matchMedia',
      (query: string) =>
        ({
          matches: query.includes('hover: hover'),
          media: query,
          onchange: null,
          addEventListener: () => {},
          removeEventListener: () => {},
          dispatchEvent: () => false,
        }) as unknown as MediaQueryList,
    )
    const { fireEvent } = await import('@testing-library/react')
    renderArticle()
    await screen.findByTestId('article-title')
    const trigger = screen.getByTestId('ann-ann_sample_1')
    fireEvent.pointerEnter(trigger, { pointerType: 'mouse' })
    expect(await screen.findByTestId('context-card')).toBeTruthy()
    // a preview card under the mouse must not take the reader's focus (ANN-06)
    expect(document.activeElement).not.toBe(document.getElementById('cain-card-heading-ann_sample_1'))
    fireEvent.pointerLeave(trigger, { pointerType: 'mouse' })
    await waitFor(() => expect(screen.queryByTestId('context-card')).toBeNull())

    // a click still opens a card that stays, and it does take the focus (keyboard parity)
    await userEvent.click(trigger)
    expect(screen.getByTestId('context-card')).toBeTruthy()
    expect(document.activeElement).toBe(document.getElementById('cain-card-heading-ann_sample_1'))
    fireEvent.pointerLeave(trigger, { pointerType: 'mouse' })
    expect(screen.getByTestId('context-card')).toBeTruthy()
  })
})

describe('rail', () => {
  it('shows the author with the researched background, its sources and the profile link', async () => {
    renderArticle()
    const box = await screen.findByTestId('author-box')
    expect(within(box).getByText('Sample Author')).toBeTruthy()
    expect(within(box).getByTestId('author-bio').textContent).toContain('fictional Beijing software company')
    const sources = within(box).getByTestId('author-sources').textContent ?? ''
    // both sample sources live on one host: they are told apart by their titles
    expect(sources).toContain('Example Lab Blog about page (sample) ↗')
    expect(sources).toContain('Sample interview index (fixture) ↗')
    expect(within(box).getByTestId('author-attribution').textContent).toContain('Sample Summariser')
    expect(within(box).getByTestId('author-profile-link').getAttribute('href')).toBe(
      '/people/ent_sample_author',
    )
  })

  it('labels a source that stands alone by its hostname', async () => {
    const one = clone(fixture)
    one.author_profile!.background = {
      ...one.author_profile!.background!,
      sources: [{ title: 'Sample Wire profile', url: 'https://sample-wire.org/people/sample-author' }],
    }
    renderArticle(one)
    const box = await screen.findByTestId('author-box')
    expect(within(box).getByTestId('author-sources').textContent).toContain('sample-wire.org ↗')
  })

  it('never invents a biography when the record has none', async () => {
    const bare = clone(fixture)
    bare.author_profile = null
    renderArticle(bare)
    const box = await screen.findByTestId('author-box')
    expect(within(box).getByText('Sample Author')).toBeTruthy()
    expect(within(box).queryByTestId('author-bio')).toBeNull()
    expect(box.textContent).toContain('We have no background on this author yet.')
    expect(within(box).queryByTestId('author-profile-link')).toBeNull()
    expect(within(box).queryByTestId('author-sources')).toBeNull()
  })

  it('lists the words this article annotates, once each, and saves from there', async () => {
    const user = userEvent.setup()
    renderArticle()
    const block = await screen.findByTestId('words-in-article')
    const rows = within(block).getAllByTestId(/^word-row-/)
    const ids = new Set(fixture.annotations.filter((a) => a.glossary).map((a) => a.glossary!.id))
    expect(rows).toHaveLength(ids.size)
    expect(within(block).getByTestId('word-link-gl_neijuan').textContent).toBe('内卷')
    expect(within(block).getByText(/nèijuǎn/)).toBeTruthy()

    await user.click(within(block).getByTestId('word-save-gl_neijuan').querySelector('button')!)
    expect(isSaved('gl_neijuan')).toBe(true)
    await waitFor(() =>
      expect(within(block).getByTestId('word-save-gl_neijuan').querySelector('button')?.getAttribute('aria-pressed')).toBe(
        'true',
      ),
    )
  })

  it('says so when no words are annotated', async () => {
    const bare = clone(fixture)
    bare.annotations = []
    renderArticle(bare)
    await screen.findByTestId('article-title')
    expect(screen.getByTestId('words-empty').textContent).toContain('No glossary words are marked')
  })

  it('names the models in friendly words, states the published time and links out', async () => {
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
    expect(text).toContain('Translated by Qwen 3.8 Flash Next · checked by Inkling 2 Mini on Nov 28, 2026.')
    expect(text).toContain('Summary by Qwen 3.8 Flash Next · checked by Inkling 2 Mini.')
    expect(text).toContain(
      'The check compares the English with the Chinese original; it does not fact-check the article.',
    )
    expect(text).toContain('Published Nov 28')
    expect(text).not.toContain('llm_collective')
    expect(text).not.toContain('sample-translator@')

    const link = within(box).getByTestId('original-link')
    expect(link.getAttribute('href')).toBe(fixture.original_url)
    expect(link.getAttribute('rel')).toBe('noopener noreferrer')
    expect(link.getAttribute('target')).toBe('_blank')
  })

  it('labels a same-model check honestly (VER-03)', async () => {
    renderArticle()
    const box = await screen.findByTestId('how-made')
    expect(box.textContent).toContain('checked by Sample Verifier (self-checked)')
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

  it('keeps the exact stamps in a collapsed Details list, dates only', async () => {
    renderArticle()
    const details = (await screen.findByTestId('how-made-details')) as HTMLDetailsElement
    expect(details.tagName).toBe('DETAILS')
    expect(details.open).toBe(false)
    const labels = Array.from(details.querySelectorAll('dt')).map((dt) => dt.textContent)
    expect(labels).toEqual(['Source published', 'Found by us', 'Translated', 'Reviewed', 'Last updated'])
    expect(details.textContent).not.toMatch(/\d{2}:\d{2}/)
  })
})

describe('more from this section', () => {
  it('caps the list at three under a heading that names the section', async () => {
    const related = clone(fixture)
    const card = { ...fixture, id: 'rel-1', title_en: 'Sample related piece' }
    related.related = [card, { ...card, id: 'rel-2' }, { ...card, id: 'rel-3' }, { ...card, id: 'rel-4' }]
    renderArticle(related)
    await screen.findByTestId('related')
    expect(screen.getAllByTestId('related-item')).toHaveLength(3)
    expect(screen.getByTestId('related').textContent).toContain('More from Models & Research')
  })

  it('says when there is nothing related', async () => {
    const bare = clone(fixture)
    bare.related = []
    renderArticle(bare)
    await screen.findByTestId('article-title')
    expect(screen.getByTestId('related-empty').textContent).toContain('No related pieces')
  })
})

describe('corrections', () => {
  it('has no report-a-problem control on the page', async () => {
    renderArticle()
    await screen.findByTestId('article-title')
    expect(screen.queryByTestId('correction-open')).toBeNull()
    expect(screen.queryByText(/report a problem/i)).toBeNull()
  })

  it('shows published correction notes above the text', async () => {
    const corrected = clone(fixture)
    corrected.corrections = [
      { public_note: 'An earlier version mistranslated the model name.', at: '2026-11-29T09:00:00Z' },
    ]
    renderArticle(corrected)
    const note = await screen.findByTestId('correction-note-0')
    expect(note.textContent).toContain('Correction')
    expect(note.textContent).toContain('An earlier version mistranslated the model name.')
    expect(screen.getByTestId('correction-notes')).toBeTruthy()
  })
})

describe('failure states', () => {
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
    expect(screen.queryByTestId('author-box')).toBeNull()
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
})
