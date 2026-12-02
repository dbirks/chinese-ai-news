// D-033/D-034 article page on synthetic fixture data (READ-01/02, SUM-01/02, PROV-02/03, VER-03/05/06,
// ADM-04, UX-04, ANN-03/04): the black band with the word-split Chinese title and "In short", the
// English reading column with the "Original Chinese" switch, the author/words/provenance rail, the
// related list, and the honest failure states.
// D-034 polish: no model names in the reader's face, no TL;DR caveats, a reading-time-only meta line,
// name cards that read English / Chinese / pinyin with their sources folded away, and ruby pinyin
// over the whole Chinese layer (the lazy pinyin-pro chunk is answered by a local mock).
// No network: the article endpoint is mocked, the data is src/api/fixtures/article.json.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { ArticleView } from '../../api/types'
import { ApiError } from '../../api/client'
import articleFixtureJson from '../../api/fixtures/article.json'
import { isSaved } from '../../lib/vocab'
import { PREFS_STORAGE_KEY } from '../../lib/prefs'
import { resetPinyinLoader } from '../../lib/pinyin'
import { ArticlePage } from '../../pages/ArticlePage'

const api = vi.hoisted(() => ({ getArticle: vi.fn() }))
vi.mock('../../api/articles', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/articles')>()),
  getArticle: api.getArticle,
}))

// The lazy pinyin chunk, answered locally: a per-character dictionary, so a gloss appears only on
// the fixture's sample words. `resetPinyinLoader` drops the module's one-shot import cache per case.
const mockPinyin = vi.hoisted(() =>
  vi.fn((text: string) => {
    const dict: Record<string, string> = { 内: 'nèi', 卷: 'juǎn', 示: 'shì', 例: 'lì' }
    return Array.from(text).map((char) => dict[char] ?? char)
  }),
)
vi.mock('pinyin-pro', () => ({ pinyin: mockPinyin }))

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
  // `readPrefs` falls back to its in-memory copy when storage is empty, so a switch another test
  // flipped would otherwise leak into this one: write the defaults instead of clearing.
  window.localStorage.clear()
  window.localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify({ learning: false, pinyin: false }))
  resetPinyinLoader()
  mockPinyin.mockClear()
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('header band', () => {
  it('renders the black band skeleton at once and delays the body skeleton by 150ms', () => {
    vi.useFakeTimers()
    api.getArticle.mockImplementation(() => new Promise(() => {}))
    renderRoute()
    expect(screen.getByTestId('article-band-skeleton')).toBeTruthy()
    expect(screen.queryByTestId('article-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(149)
    })
    expect(screen.queryByTestId('article-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(1)
    })
    expect(screen.getByTestId('article-loading')).toBeTruthy()
  })

  it('shows the kicker, the headline and author · source · published time', async () => {
    renderArticle()
    expect(screen.getByTestId('article-band-skeleton')).toBeTruthy()
    expect(screen.queryByTestId('article-loading')).toBeNull()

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
    // D-034: the card is word, pinyin, meaning — no model name in the reader's face
    expect(card.textContent).not.toMatch(/split by|written by|made by|qwen|inkling|title splitter/i)

    await user.keyboard('{Escape}')
    expect(screen.queryByTestId(`title-card-${splitIndex}`)).toBeNull()
  })

  it('leaves punctuation and Latin tokens plain', async () => {
    renderArticle()
    await screen.findByTestId('article-title')
    const row = screen.getByTestId('title-gloss')
    const plain = within(row).getAllByText('：')
    expect(plain[0].tagName).not.toBe('BUTTON')
    expect(plain[0].className).toContain('zhPunctuation')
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
  it('labels the block "In short" and lists the claims and the thesis, without the caveats', async () => {
    renderArticle()
    const block = await screen.findByTestId('tldr')
    expect(within(block).getByRole('heading', { name: 'In short' })).toBeTruthy()
    expect(within(block).getByTestId('tldr-thesis').textContent).toContain(fixture.tldr!.thesis!)
    expect(within(block).getAllByTestId('tldr-claim-0')).toHaveLength(1)
    expect(within(block).getAllByTestId(/^tldr-claim-/)).toHaveLength(fixture.tldr!.claims.length)
    expect(within(block).getByTestId('tldr-speaker-0').textContent).toBe(fixture.tldr!.claims[0].speaker)

    // D-034: the summary's own caveats are no longer printed (the fixture still carries two, so the
    // check proves the reader never sees them rather than that the record happens to be empty)
    expect(fixture.tldr!.caveats.length).toBeGreaterThan(0)
    expect(within(block).queryAllByTestId('tldr-caveat')).toHaveLength(0)
    expect(block.textContent).not.toContain('Caveat:')

    const text = block.textContent ?? ''
    expect(text).not.toContain('TL;DR')
    expect(text).not.toMatch(/generated summary/i)
    expect(text).not.toContain('¶')
  })

  it('groups a shared speaker and keeps differing speakers on their claims', async () => {
    const article = clone(fixture)
    article.tldr!.claims.forEach((claim) => { claim.speaker = 'Example Lab' })
    renderArticle(article)
    const block = await screen.findByTestId('tldr')
    expect(within(block).getByText('According to Example Lab')).toBeTruthy()
    expect(within(block).queryByTestId('tldr-speaker-0')).toBeNull()
    cleanup()
    article.tldr!.claims[1].speaker = 'Example Researcher'
    renderArticle(article)
    const mixed = await screen.findByTestId('tldr')
    expect(within(mixed).getByTestId('tldr-speaker-0').textContent).toBe('Example Lab')
    expect(within(mixed).getByTestId('tldr-speaker-1').textContent).toBe('Example Researcher')
  })

  it('places reading controls in the rail', async () => {
    renderArticle()
    const rail = await screen.findByTestId('article-rail')
    await waitFor(() => expect(within(rail).getByTestId('toggle-pinyin')).toBeTruthy())
  })

  it('keeps a live summary annotation on the claim and drops an uncertain one', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('tldr')
    // ann_sample_5 is marked uncertain, so the claim stays plain text (D-034):
    expect(screen.queryByTestId('ann-ann_sample_5')).toBeNull()
    expect(screen.getByTestId('tldr-claim-0').textContent).toContain('open source')
    cleanup()

    // the same annotation without the uncertainty flag still opens its card
    const sure = clone(fixture)
    sure.annotations = sure.annotations.map((ann) =>
      ann.id === 'ann_sample_5' ? { ...ann, uncertain: false } : ann,
    )
    renderArticle(sure)
    await screen.findByTestId('tldr')
    await user.click(screen.getByTestId('ann-ann_sample_5'))
    const card = await screen.findByTestId('context-card')
    expect(card.textContent).toContain('开源')
    expect(card.textContent).not.toMatch(/uncertain/i)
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

  it('states the reading time only — publication already means full text under review', async () => {
    renderArticle()
    const facts = await screen.findByTestId('reading-facts')
    expect(facts.textContent).toMatch(/^\d+ min read$/)
    expect(facts.textContent).not.toMatch(/translation|review|excerpt|summary/i)
  })

  it('drops the meta line entirely when there is no published text to time', async () => {
    const unchecked = clone(fixture)
    unchecked.reading = { mode: 'summary_only', reason: 'rights', segments: [] }
    unchecked.mode = 'summary_only'
    unchecked.provenance.translation = null
    renderArticle(unchecked)
    await screen.findByTestId('article-title')
    expect(screen.queryByTestId('reading-facts')).toBeNull()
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

  it('shows each reader switch where it can do something, and lets pinyin reveal the original (VOC-05/07)', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    // English layer: a learning_only term lives there; the Pinyin switch is already offered because
    // the record carries Chinese, and switching it on turns that layer on too (D-034).
    expect(screen.getByTestId('toggle-learning')).toBeTruthy()
    expect(screen.getByTestId('toggle-pinyin')).toBeTruthy()
    expect(screen.queryByTestId('original-s1')).toBeNull()

    await user.click(screen.getByTestId('toggle-pinyin'))
    expect(await screen.findByTestId('original-s1')).toBeTruthy()
    expect(screen.getByTestId('toggle-zh').getAttribute('aria-checked')).toBe('true')

    // Mandarin highlights reveal the vocabulary term the English text carries (VOC-05)
    expect(screen.queryByTestId('ann-ann_sample_4')).toBeNull()
    await user.click(screen.getByTestId('toggle-learning'))
    expect(await screen.findByTestId('ann-ann_sample_4')).toBeTruthy()
  })

  it('puts ruby pinyin over every Han run of the Chinese layer once the reader asks (D-034)', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')
    await user.click(screen.getByTestId('toggle-zh'))

    // no ruby while the switch is off, even though the Chinese is on screen
    const off = await screen.findByTestId('original-text-s1')
    expect(off.querySelector('rt')).toBeNull()

    await user.click(screen.getByTestId('toggle-pinyin'))
    const original = await screen.findByTestId('original-text-s1')
    // plain text between triggers gets ruby too, not only annotated words: the segment fetch runs
    await waitFor(() => expect(original.querySelectorAll('rt').length).toBeGreaterThan(0))
    const glossed = Array.from(original.querySelectorAll('ruby')).map((ruby) => `${ruby.textContent}`)
    // ruby per character, over text that carries no annotation at all
    expect(glossed).toContain('示shì')
    expect(glossed).toContain('例lì')
    // the annotated word keeps the dictionary's own reading (the astral 𠮷 has no library entry)
    const s3 = await screen.findByTestId('original-text-s3')
    expect(within(s3).getByTestId('ann-ann_sample_3').querySelector('rt')?.textContent).toBe('jí')
    // English text and the TL;DR never carry ruby
    expect(screen.getByTestId('segment-s1').querySelector('rt')).toBeNull()
    expect(screen.getByTestId('tldr').querySelector('rt')).toBeNull()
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

  it('shows the person card as English name / Chinese name / pinyin, with its sources folded away', async () => {
    const user = userEvent.setup()
    renderArticle()
    await screen.findByTestId('article-title')

    await user.click(screen.getByTestId('ann-ann_sample_2'))
    const card = await screen.findByTestId('context-card')
    expect(card.getAttribute('data-kind')).toBe('person')

    const heading = within(card).getByTestId('card-name-heading')
    const lines = within(heading).getAllByText(/./, { selector: 'span' })
    expect(lines.map((line) => line.textContent)).toEqual(['Dr. Lin Yi', '林一', 'Lín Yī'])
    expect(lines[1].getAttribute('lang')).toBe('zh-Hans')

    expect(card.textContent).toContain('invented Example Lab inference engineer')
    // D-034: no review notice, no model name, no "we haven't confirmed" line on a profiled card
    expect(card.textContent).not.toMatch(/not yet reviewed|written by|we haven’t confirmed/i)
    expect(within(card).queryByTestId('save-word')).toBeNull()

    // sources collapse behind one honest count and open in place
    const toggle = within(card).getByTestId('entity-sources-toggle')
    expect(toggle.textContent).toContain('Sources (2)')
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(within(card).queryAllByRole('link', { name: /↗/ })).toHaveLength(0)
    await user.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    const links = within(card).getAllByRole('link', { name: /↗/ })
    // both sample sources live on one host, so they are told apart by their titles (D-031)
    expect(links.map((l) => l.textContent)).toEqual([
      'Sample interview index (fixture) ↗',
      'Example Lab Blog about page (sample) ↗',
    ])
    for (const link of links) {
      expect(link.getAttribute('rel')).toBe('noopener noreferrer')
      expect(link.getAttribute('target')).toBe('_blank')
    }

    // the quoted sample person is not resolved to a profile page, so the card offers no link
    expect(within(card).queryByTestId('card-person-link')).toBeNull()
  })

  it('puts a resolved name’s "Full profile" on its own right-aligned row with the shared arrow', async () => {
    const user = userEvent.setup()
    const resolved = clone(fixture)
    resolved.annotations = resolved.annotations.map((ann) =>
      ann.entity?.name_zh === '林一' ? { ...ann, entity: { ...ann.entity, id: 'ent_lin_yi_sample' } } : ann,
    )
    renderArticle(resolved)
    await screen.findByTestId('article-title')
    await user.click(screen.getByTestId('ann-ann_sample_2'))
    const card = await screen.findByTestId('context-card')

    const profile = within(card).getByTestId('card-person-link')
    expect(profile.getAttribute('href')).toBe('/people/ent_lin_yi_sample')
    expect(profile.textContent?.trim()).toBe('Full profile')
    expect(profile.querySelector('svg')).toBeTruthy() // the shared ArrowRight, never a text "→"
    expect(card.textContent).not.toContain('→')
    const row = profile.parentElement
    expect(row?.getAttribute('class')).toMatch(/moreFoot/)
  })

  it('shows only the name lines the record actually has', async () => {
    const user = userEvent.setup()
    const single = clone(fixture)
    single.annotations = single.annotations.map((ann) =>
      ann.entity?.name_zh === '林一'
        ? { ...ann, entity: { ...ann.entity, name_zh: null, name_pinyin: null } }
        : ann,
    )
    renderArticle(single)
    await screen.findByTestId('article-title')
    await user.click(screen.getByTestId('ann-ann_sample_2'))
    const heading = within(await screen.findByTestId('context-card')).getByTestId('card-name-heading')
    expect(heading.textContent).toBe('Dr. Lin Yi')
    expect(heading.querySelectorAll('span')).toHaveLength(1)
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
    expect(within(box).getByTestId('author-attribution').textContent).toBe(
      'Intro researched from the sources above.',
    )
    expect(box.textContent).not.toMatch(/written by|sample summariser/i)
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

  it('names a same-model check like any other review, with no "self-checked" label (D-035)', async () => {
    renderArticle()
    const box = await screen.findByTestId('how-made')
    expect(box.textContent).toContain('checked by Sample Verifier')
    expect(box.textContent).not.toContain('self-checked')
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

describe('TL;DR claims citing the same paragraph', () => {
  it('renders every claim even when several cite one segment (keys were the first segment id)', async () => {
    const shared = clone(fixture)
    const claims = shared.tldr!.claims
    for (const claim of claims) claim.segment_ids = ['rev_sample:s1']
    renderArticle(shared)
    await screen.findByTestId('tldr')
    claims.forEach((_, i) => expect(screen.getByTestId(`tldr-claim-${i}`)).toBeTruthy())
  })
})
