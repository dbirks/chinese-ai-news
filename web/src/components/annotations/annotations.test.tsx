// Annotation reading layer: code-point spans, triggers, context cards, save control, reader toggles.
// Covers ANN-03/04/06, VOC-05..07, SAVE-01/03/05, NFR-01/02 and AC-13/14/17/18 at component level.
// Fixture content is synthetic "Example Lab Blog" sample material (web/src/api/fixtures/article.json).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import type { ArticleView, EntityCard, GlossaryEntry } from '../../api/types'
import articleJson from '../../api/fixtures/article.json'
import { cpLength, sliceCp, splitByAnnotations } from '../../lib/codepoints'
import { PREFS_STORAGE_KEY } from '../../lib/prefs'
import { isSaved, list, VOCAB_STORAGE_KEY } from '../../lib/vocab'
import { captureAnchor, ReadingToggles, restoreAnchor } from './ReadingToggles'
import { AnnotatedText } from './AnnotatedText'
import { AnnotationCardProvider } from './ContextCard'
import { SaveWordButton } from './SaveWordButton'

const article = articleJson as ArticleView

function segText(id: string, layer: 'en' | 'zh'): string {
  const segment = article.reading.segments.find((s) => s.id === id)
  if (!segment) throw new Error(`no fixture segment ${id}`)
  const text = layer === 'en' ? segment.en : segment.zh
  if (!text) throw new Error(`fixture segment ${id} has no ${layer} text`)
  return text
}

/** Route-free harness: the provider + one segment, exactly as the article page will mount them. */
function Harness({
  segmentId,
  layer,
  learning = false,
  pinyin = false,
  children,
}: {
  segmentId: string
  layer: 'en' | 'zh' | 'summary'
  learning?: boolean
  pinyin?: boolean
  children?: ReactNode
}) {
  const text = layer === 'summary' ? article.tldr!.claims[0].text : segText(segmentId, layer)
  return (
    <MemoryRouter>
      <AnnotationCardProvider>
        <AnnotatedText
          text={text}
          annotations={article.annotations}
          layer={layer}
          learning={learning}
          lang={layer === 'zh' ? 'zh-Hans' : 'en'}
          segmentId={segmentId}
          articleId={article.id}
          pinyin={pinyin}
        />
        {children}
      </AnnotationCardProvider>
    </MemoryRouter>
  )
}

const segmentHost = (id: string) => document.querySelector(`[data-segment-id="${id}"]`)

/** Pretend matchMedia so the phone (<700px) branch is taken. */
function asPhoneWidth(): void {
  vi.stubGlobal(
    'matchMedia',
    (query: string) =>
      ({
        matches: query.includes('max-width'),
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

/** Rectangle helper: put an element at a known offset from the top of the viewport. */
function rectAt(top: number, height = 20): DOMRect {
  return {
    top,
    bottom: top + height,
    left: 40,
    right: 140,
    width: 100,
    height,
    x: 40,
    y: top,
    toJSON: () => ({}),
  } as DOMRect
}

/** Render one synthetic zh annotation for an entity card (background block tests). */
function renderEntityCard(entity: EntityCard, note: string | null, kind: 'person' | 'organization' = 'organization') {
  const surface = '示例实验室'
  const text = `${surface}公布了示例基准结果。`
  const ann = {
    id: 'ann_bg_sample',
    sense_id: null,
    segment_id: 's9',
    layer: 'zh' as const,
    start: 0,
    end: Array.from(surface).length,
    surface,
    kind,
    learning_only: false,
    uncertain: false,
    note,
    glossary: null,
    entity,
  }
  render(
    <MemoryRouter>
      <AnnotationCardProvider>
        <AnnotatedText
          text={text}
          annotations={[ann]}
          layer="zh"
          learning={false}
          lang="zh-Hans"
          segmentId="s9"
        />
      </AnnotationCardProvider>
    </MemoryRouter>,
  )
  return surface
}

beforeEach(() => {
  localStorage.clear()
  localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify({ learning: false, pinyin: false }))
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('code point spans (ANN-02/08, AC-14)', () => {
  it('slices by code points, not UTF-16 units', () => {
    const text = '示例𠮷字'
    expect(sliceCp(text, 2, 3)).toBe('𠮷')
    expect(sliceCp(text, 0, 3)).toBe('示例𠮷')
    expect(cpLength(text)).toBe(4)
    expect(text.length).toBe(5) // UTF-16 code units would say 5
  })

  it('splits the astral surface out of the zh fixture text without breaking the glyph', () => {
    const zh = segText('s3', 'zh')
    const ann = article.annotations.find((a) => a.id === 'ann_sample_3')!
    const chunks = splitByAnnotations(zh, [ann])
    expect(chunks.map((c) => c.text).join('')).toBe(zh)
    expect(chunks.find((c) => c.ann)!.text).toBe('𠮷')
    // a UTF-16 slice of the same offsets would leave a lone surrogate in the tail
    expect(chunks.some((c) => /[\uD800-\uDBFF](?![\uDC00-\uDFFF])/.test(c.text))).toBe(false)
  })

  it('drops a stale span and logs once', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const zh = segText('s3', 'zh')
    const stale = { ...article.annotations[2], start: 0, end: 4 }
    const chunks = splitByAnnotations(zh, [stale])
    expect(chunks.every((c) => !c.ann)).toBe(true)
    expect(chunks.map((c) => c.text).join('')).toBe(zh)
    splitByAnnotations(zh, [stale])
    expect(warn).toHaveBeenCalledTimes(1)
  })

  it('drops overlapping spans, keeping the earlier / longer one', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const text = '示例实验室'
    const base = {
      layer: 'zh' as const,
      segment_id: 'sx',
      kind: 'term' as const,
      learning_only: false,
      uncertain: false,
      note: null,
      glossary: null,
      sense_id: null,
      entity: null,
    }
    const long = { ...base, id: 'ann_long', surface: '示例实验', start: 0, end: 4 }
    const short = { ...base, id: 'ann_short', surface: '例实', start: 1, end: 3 }
    const later = { ...base, id: 'ann_later', surface: '室', start: 4, end: 5 }
    const chunks = splitByAnnotations(text, [short, long, later])
    expect(chunks.filter((c) => c.ann).map((c) => c.ann!.id)).toEqual(['ann_long', 'ann_later'])
    expect(chunks.map((c) => c.text).join('')).toBe(text)
    expect(warn).toHaveBeenCalledTimes(1)
  })
})

describe('triggers (ANN-03, NFR-01)', () => {
  it('renders annotation surfaces as buttons with an accessible name, never nested links', () => {
    render(<Harness segmentId="s1" layer="en" />)
    const trigger = screen.getByRole('button', { name: '内卷' })
    expect(trigger.tagName).toBe('BUTTON')
    expect(trigger.getAttribute('type')).toBe('button')
    expect(trigger.getAttribute('aria-haspopup')).toBe('dialog')
    expect(trigger.getAttribute('aria-expanded')).toBe('false')
    expect(screen.getByRole('button', { name: 'Dr. Lin Yi' }).tagName).toBe('BUTTON')
    // the surrounding text stays plain, selectable text
    expect(segmentHost('s1')!.textContent).toContain('described the Chinese inference market as pure')
  })

  it('keeps learning_only vocabulary hidden until Mandarin highlights is on (VOC-05/06)', () => {
    const { rerender } = render(<Harness segmentId="s4" layer="en" learning={false} />)
    expect(screen.queryByRole('button', { name: '出海' })).toBeNull()
    expect(segmentHost('s4')!.textContent).toContain('出海')
    rerender(<Harness segmentId="s4" layer="en" learning={true} />)
    const trigger = screen.getByRole('button', { name: '出海' })
    // distinct affordance: a filled background + solid rule, not colour alone
    expect(trigger.getAttribute('class')).toContain('triggerLearning')
    expect(trigger.getAttribute('class')).toContain('trigger')
  })

  it('shows ruby pinyin on the zh layer only when the pinyin pref is on (VOC-07)', () => {
    const { rerender } = render(<Harness segmentId="s3" layer="zh" pinyin={true} />)
    const trigger = screen.getByRole('button', { name: /jí/ })
    expect(trigger.querySelector('ruby')).toBeTruthy()
    expect(trigger.querySelector('rt')!.textContent).toBe('jí')
    rerender(<Harness segmentId="s3" layer="zh" pinyin={false} />)
    expect(screen.getByRole('button', { name: '𠮷' }).querySelector('rt')).toBeNull()
  })

  it('does not leak annotations from another layer or segment', () => {
    render(<Harness segmentId="s2" layer="zh" />)
    expect(screen.queryAllByRole('button')).toHaveLength(0)
    expect(segmentHost('s2')!.textContent).toContain('瓶颈是显存带宽')
  })
})

describe('context card (ANN-04/06, AC-13)', () => {
  it('opens on click, closes on Escape, and returns focus to the trigger', async () => {
    const user = userEvent.setup()
    render(<Harness segmentId="s1" layer="en" />)
    const trigger = screen.getByRole('button', { name: '内卷' })
    await user.click(trigger)
    expect(trigger.getAttribute('aria-expanded')).toBe('true')

    const card = screen.getByRole('dialog')
    expect(card.getAttribute('aria-modal')).toBe('false')
    expect(card.getAttribute('aria-labelledby')).toBe('cain-card-heading-ann_sample_1')
    expect(document.activeElement).toBe(document.getElementById('cain-card-heading-ann_sample_1'))
    expect(trigger.getAttribute('aria-describedby')).toBe('cain-card-ann_sample_1')

    const body = within(card)
    expect(body.getByText('内卷')).toBeTruthy()
    expect(body.getByText('nèijuǎn')).toBeTruthy()
    expect(body.getByText(/self-defeating competition/)).toBeTruthy()
    // the D-033 term card: the passage sense, the generated note, no sense list, no example block
    expect(body.getByText('generated note')).toBeTruthy()
    expect(body.queryByText('used here')).toBeNull()
    expect(body.queryByText('Senses')).toBeNull()
    expect(body.getByText(/anthropology/)).toBeTruthy()
    expect(body.getByRole('link', { name: /Glossary entry/ }).getAttribute('href')).toBe('/glossary/gl_neijuan')
    expect(body.getByTestId('save-word').getAttribute('aria-pressed')).toBe('false')

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(document.activeElement).toBe(trigger))
  })

  it('opens with the keyboard, closes on an outside click and on Escape (ANN-06)', async () => {
    const user = userEvent.setup()
    render(
      <Harness segmentId="s1" layer="en">
        <p data-testid="outside">rest of the page</p>
      </Harness>,
    )
    screen.getByRole('button', { name: '内卷' }).focus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('dialog')).toBeTruthy()
    await user.click(screen.getByTestId('outside'))
    expect(screen.queryByRole('dialog')).toBeNull()

    await user.click(screen.getByRole('button', { name: '内卷' }))
    expect(screen.getByRole('dialog')).toBeTruthy()
    // a desktop card carries no ×: Escape and the outside click are the close controls
    expect(within(screen.getByRole('dialog')).queryByTestId('card-close')).toBeNull()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('keeps only one card open across segments', async () => {
    const user = userEvent.setup()
    render(
      <div>
        <Harness segmentId="s1" layer="en" />
        <Harness segmentId="s4" layer="en" learning={true} />
      </div>,
    )
    await user.click(screen.getByRole('button', { name: '内卷' }))
    expect(screen.getAllByRole('dialog')).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: '出海' }))
    expect(screen.getAllByRole('dialog')).toHaveLength(1)
    expect(screen.getByRole('dialog').getAttribute('aria-labelledby')).toBe('cain-card-heading-ann_sample_4')
  })

  it('renders a person card with profile info, no save control, and an unconfirmed identity', async () => {
    const user = userEvent.setup()
    render(<Harness segmentId="s1" layer="en" />)
    await user.click(screen.getByRole('button', { name: 'Dr. Lin Yi' }))
    const body = within(screen.getByRole('dialog'))
    expect(body.getByRole('heading').textContent).toBe('Dr. Lin Yi 林一')
    expect(body.getByText(/Example Lab engineer/)).toBeTruthy()
    expect(body.getByText(/as of 2026-11-28/)).toBeTruthy()
    expect(body.getByRole('link', { name: 'source' }).getAttribute('href')).toBe(
      'https://example.org/lab-blog/sample-interview',
    )
    expect(body.getByText('Profile not yet reviewed.')).toBeTruthy()
    expect(body.getByText(/we haven’t confirmed who this is beyond what the article says\./i)).toBeTruthy()
    expect(body.queryByTestId('save-word')).toBeNull()
    expect(body.queryByRole('link', { name: /Full profile/ })).toBeNull()
  })

  it('links to the full profile and hides review warnings only when the entity is reviewed', async () => {
    const user = userEvent.setup()
    const zh = segText('s2', 'zh')
    const target = '显存带宽'
    const cps = Array.from(zh)
    const width = Array.from(target).length
    const start = cps.findIndex((_, i) => cps.slice(i, i + width).join('') === target)
    expect(start).toBeGreaterThan(-1)
    const orgAnn = {
      ...article.annotations[1],
      id: 'ann_org',
      kind: 'organization' as const,
      layer: 'zh' as const,
      segment_id: 's2',
      note: null,
      surface: target,
      start,
      end: start + width,
      entity: article.entities[1],
    }
    render(
      <MemoryRouter>
        <AnnotationCardProvider>
          <AnnotatedText
            text={zh}
            annotations={[orgAnn]}
            layer="zh"
            learning={false}
            lang="zh-Hans"
            segmentId="s2"
          />
        </AnnotationCardProvider>
      </MemoryRouter>,
    )
    await user.click(screen.getByRole('button', { name: target }))
    const body = within(screen.getByRole('dialog'))
    expect(body.getByRole('heading').textContent).toBe('Example Lab 示例实验室')
    expect(body.queryByText('Profile not yet reviewed.')).toBeNull()
    expect(body.getByRole('link', { name: /Full profile/ }).getAttribute('href')).toBe('/people/ent_example_lab')
  })

  it('marks uncertainty and keeps the other reading apart from this one (AC-16 shape)', async () => {
    const user = userEvent.setup()
    render(<Harness segmentId="claim-1" layer="summary" />)
    await user.click(screen.getByRole('button', { name: 'open source' }))
    const body = within(screen.getByRole('dialog'))
    expect(body.getByText('Sense uncertain in this context.')).toBeTruthy()
    // the passage sense leads, the alternate reading is marked as “Also” (ANN-05)
    expect(body.getByText(/licence and development model/)).toBeTruthy()
    const other = within(body.getByTestId('term-other'))
    expect(other.getByText('Also')).toBeTruthy()
    expect(other.getByText(/weights are downloadable/)).toBeTruthy()
    expect(body.getByText('generated note')).toBeTruthy()
  })

  it('stays a small non-modal popover on phone widths and closes on outside click / Escape (NFR-02)', async () => {
    const user = userEvent.setup()
    asPhoneWidth()
    render(
      <Harness segmentId="s1" layer="en">
        <p data-testid="outside">rest of the page</p>
      </Harness>,
    )
    await user.click(screen.getByRole('button', { name: '内卷' }))

    const card = screen.getByRole('dialog')
    // not a modal bottom sheet any more: no aria-modal, no backdrop, no sheet handle
    expect(card.hasAttribute('aria-modal')).toBe(false)
    expect(card.getAttribute('data-phone')).toBe('true')
    expect(screen.queryByTestId('card-backdrop')).toBeNull()
    expect(card.querySelector('[data-testid="card-backdrop"]')).toBeNull()
    // sized for the narrow viewport: min(320px, 100vw - 24px) with an internal scroll (CSS)
    expect(card.style.width).toBe(`${Math.min(320, window.innerWidth - 24)}px`)
    expect(within(card).getByTestId('card-close')).toBeTruthy()

    // Escape closes and returns focus to the word
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(screen.getByRole('button', { name: '内卷' })).toBe(document.activeElement))

    // a tap outside closes it; the page was never blocked
    await user.click(screen.getByRole('button', { name: '内卷' }))
    expect(screen.getByRole('dialog')).toBeTruthy()
    await user.click(screen.getByTestId('outside'))
    expect(screen.queryByRole('dialog')).toBeNull()

    // tapping the same word again toggles it shut
    await user.click(screen.getByRole('button', { name: '内卷' }))
    expect(screen.getByRole('dialog')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: '内卷' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('closes the phone popover once the anchor word is scrolled off-screen (NFR-02)', async () => {
    const user = userEvent.setup()
    asPhoneWidth()
    render(<Harness segmentId="s1" layer="en" />)
    const trigger = screen.getByRole('button', { name: '内卷' })
    await user.click(trigger)
    expect(screen.getByRole('dialog')).toBeTruthy()

    trigger.getBoundingClientRect = () => rectAt(window.innerHeight + 80) // scrolled past the bottom edge
    fireEvent.scroll(window)
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('entity background in the card (ANN-04, D-031)', () => {
  const background = {
    text_en: 'Example Lab is a synthetic research organisation invented for this fixture; it describes no real lab.',
    source_title: 'Example Lab (sample)',
    source_url: 'https://example.org/wiki/example-lab-sample',
    source_lang: 'web' as const,
    summarized_by: 'qwen3-8-flash-next',
  }

  it('joins the intro, one sources line and the model attribution into a single block', async () => {
    const user = userEvent.setup()
    const joined = {
      ...background,
      sources: [
        { title: 'Example Lab - Wikipedia', url: 'https://en.wikipedia.org/wiki/Example_Lab_Sample' },
        { title: 'Example Lab blog', url: 'https://www.example.com/blog/sample' },
      ],
    }
    const surface = renderEntityCard(
      { ...article.entities[1], background: joined, context_note: 'Sample in-article note about the fixture lab.' },
      null,
    )
    await user.click(screen.getByRole('button', { name: surface }))
    const card = screen.getByRole('dialog')
    const body = within(card)

    // exactly one intro block, and it holds the text, the sources and the attribution
    const blocks = body.getAllByTestId('entity-background')
    expect(blocks).toHaveLength(1)
    const block = blocks[0]
    expect(within(block).getByText(joined.text_en)).toBeTruthy()

    const sources = within(block).getByTestId('entity-sources')
    expect(sources.textContent).toBe('Sources: Wikipedia ↗ · example.com ↗')
    const links = within(sources).getAllByRole('link')
    expect(links.map((l) => l.textContent)).toEqual(['Wikipedia ↗', 'example.com ↗'])
    expect(links[0].getAttribute('data-testid')).toBe('entity-source')
    expect(links[1].hasAttribute('data-testid')).toBe(false)
    expect(links[0].getAttribute('href')).toBe('https://en.wikipedia.org/wiki/Example_Lab_Sample')
    for (const link of links) {
      expect(link.getAttribute('target')).toBe('_blank')
      expect(link.getAttribute('rel')).toBe('noopener noreferrer')
    }
    expect(within(block).getByTestId('entity-attribution').textContent).toBe('Written by Qwen 3.8 Flash Next')

    // nothing is injected as HTML
    expect(block.querySelector('script, iframe, [srcdoc]')).toBeNull()
    expect(card.innerHTML).not.toContain('dangerously')

    // one joined block: the separate "In this article" note is gone
    expect(body.queryByText('In this article')).toBeNull()
    expect(body.queryByText('Context')).toBeNull()
    expect(body.queryByText('Sample in-article note about the fixture lab.')).toBeNull()
    expect(body.queryByText('generated note')).toBeNull()
  })

  it('falls back to the single source fields and labels a plain host by its hostname', async () => {
    const user = userEvent.setup()
    const single = { ...background, source_url: 'https://www.example.com/x' }
    const surface = renderEntityCard({ ...article.entities[1], background: single }, null)
    await user.click(screen.getByRole('button', { name: surface }))
    const block = within(screen.getByRole('dialog')).getByTestId('entity-background')
    const sources = within(block).getByTestId('entity-sources')
    expect(sources.textContent).toBe('Sources: example.com ↗')
    const link = within(block).getByTestId('entity-source')
    expect(link.getAttribute('href')).toBe('https://www.example.com/x')
  })

  it('links at most three sources', async () => {
    const user = userEvent.setup()
    const many = {
      ...background,
      sources: [
        { title: 'A - Wikipedia', url: 'https://en.m.wikipedia.org/wiki/A' },
        { title: 'B', url: 'https://www.example.com/b' },
        { title: 'C', url: 'https://sample-wire.org/c' },
        { title: 'D', url: 'https://fourth.example.net/d' },
      ],
    }
    const surface = renderEntityCard({ ...article.entities[1], background: many }, null)
    await user.click(screen.getByRole('button', { name: surface }))
    const block = within(screen.getByRole('dialog')).getByTestId('entity-background')
    expect(within(block).getByTestId('entity-sources').textContent).toBe(
      'Sources: Wikipedia ↗ · example.com ↗ · sample-wire.org ↗',
    )
    expect(within(block).getAllByRole('link')).toHaveLength(3)
  })

  it('still shows the article note block when there is no background', async () => {
    const user = userEvent.setup()
    const surface = renderEntityCard(
      { ...article.entities[1], background: null, context_note: 'Sample in-article note about the fixture lab.' },
      null,
    )
    await user.click(screen.getByRole('button', { name: surface }))
    const body = within(screen.getByRole('dialog'))
    expect(body.queryByTestId('entity-background')).toBeNull()
    expect(body.getByText('In this article')).toBeTruthy()
    expect(body.getByText('generated note')).toBeTruthy()
    expect(body.getByText('Sample in-article note about the fixture lab.')).toBeTruthy()
  })

  it('says no background is available when neither the summary nor a note exists', async () => {
    const user = userEvent.setup()
    const surface = renderEntityCard({ ...article.entities[1], background: null, context_note: null }, null)
    await user.click(screen.getByRole('button', { name: surface }))
    const body = within(screen.getByRole('dialog'))
    expect(body.getByText('No background available yet.')).toBeTruthy()
    expect(body.queryByTestId('entity-background')).toBeNull()
    expect(body.queryByText('In this article')).toBeNull()
    // the header still identifies the entity by both names
    expect(body.getByRole('heading').textContent).toBe('Example Lab 示例实验室')
  })

  it('falls back to the Chinese name when there is no English name', async () => {
    const user = userEvent.setup()
    const surface = renderEntityCard(
      { ...article.entities[1], name_en: null, background: null, context_note: null },
      'Fixture note only.',
    ) // no context_note: the annotation's own note keeps the 'Context' label
    await user.click(screen.getByRole('button', { name: surface }))
    const body = within(screen.getByRole('dialog'))
    expect(body.getByRole('heading').textContent).toBe('示例实验室')
    expect(body.getByText('Fixture note only.')).toBeTruthy()
    expect(body.queryByText('No background available yet.')).toBeNull()
  })
})

describe('save from a card (SAVE-01/03/05, AC-18)', () => {
  it('saves once, keeps every control in sync via the vocab event, and never duplicates', async () => {
    const user = userEvent.setup()
    const entry = article.annotations[0].glossary as GlossaryEntry
    // a second, independent control (the glossary page renders exactly this)
    render(<SaveWordButton entry={entry} />)
    const standalone = screen.getByTestId('save-word')
    expect(standalone.getAttribute('aria-pressed')).toBe('false')
    expect(standalone.textContent).toBe('Save word')

    render(<Harness segmentId="s1" layer="en" />)
    await user.click(screen.getByRole('button', { name: '内卷' }))
    const cardSave = within(screen.getByRole('dialog')).getByTestId('save-word')
    await user.click(cardSave)

    expect(cardSave.getAttribute('aria-pressed')).toBe('true')
    expect(isSaved(entry.id)).toBe(true)
    await waitFor(() => expect(standalone.getAttribute('aria-pressed')).toBe('true'))
    // the card shows the state on the control; the labelled control still says where it lives
    expect(standalone.textContent).toBe('Saved ✓')
    expect(within(standalone.parentElement!).getByText('Saved on this device only.')).toBeTruthy()

    // repeated taps / retries must not create duplicate rows (SAVE-01)
    await user.click(cardSave)
    await user.click(cardSave)
    expect(isSaved(entry.id)).toBe(true)
    expect(list()).toHaveLength(1)

    // unsave from the other view propagates back into the card (the tap outside also dismissed it, ANN-06)
    await user.click(standalone)
    expect(isSaved(entry.id)).toBe(false)
    expect(screen.queryByRole('dialog')).toBeNull()
    await user.click(screen.getByRole('button', { name: '内卷' }))
    const reopened = within(screen.getByRole('dialog')).getByTestId('save-word')
    await waitFor(() => expect(reopened.getAttribute('aria-pressed')).toBe('false'))
    expect(reopened.textContent).toBe('Save word')
  })

  it('stores the encounter context (sense + article) with the saved word (SAVE-01)', async () => {
    const user = userEvent.setup()
    render(<Harness segmentId="s1" layer="en" />)
    await user.click(screen.getByRole('button', { name: '内卷' }))
    await user.click(within(screen.getByRole('dialog')).getByTestId('save-word'))
    expect(list()[0]).toMatchObject({
      id: 'gl_neijuan',
      sense_id: 'gl_neijuan_s1',
      article_id: 'sample-2002',
      surface: '内卷',
      pinyin: 'nèijuǎn',
    })
  })

  it('says saving is unavailable when storage throws, without crashing (AC-18)', async () => {
    const user = userEvent.setup()
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('QuotaExceededError')
    })
    render(<Harness segmentId="s1" layer="en" />)
    await user.click(screen.getByRole('button', { name: '内卷' }))
    const card = screen.getByRole('dialog')
    const cardSave = within(card).getByTestId('save-word')
    expect(cardSave.hasAttribute('disabled')).toBe(true)
    expect(within(card).getByTestId('save-error').textContent).toBe(
      "Saving isn't available in this browser (private mode or storage blocked).",
    )
    expect(isSaved('gl_neijuan')).toBe(false)
    expect(localStorage.getItem(VOCAB_STORAGE_KEY)).toBeNull()
  })

  it('reports the limitation when a save attempt throws mid-flight', async () => {
    const user = userEvent.setup()
    render(<SaveWordButton entry={article.annotations[0].glossary as GlossaryEntry} />)
    const button = screen.getByTestId('save-word')
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    await user.click(button)
    expect(screen.getByTestId('save-error').textContent).toBe(
      "Saving isn't available in this browser (private mode or storage blocked).",
    )
    expect(button.getAttribute('aria-pressed')).toBe('false')
    spy.mockRestore()
  })
})

describe('reader toggles (VOC-05/07, AC-17)', () => {
  it('flips both switches and persists them', async () => {
    const user = userEvent.setup()
    render(
      <Harness segmentId="s1" layer="en">
        <ReadingToggles />
      </Harness>,
    )
    const learning = screen.getByRole('switch', { name: /Mandarin highlights/ })
    const pinyin = screen.getByRole('switch', { name: /Pinyin/ })
    expect(learning.getAttribute('aria-checked')).toBe('false')
    await user.click(learning)
    expect(learning.getAttribute('aria-checked')).toBe('true')
    await user.click(pinyin)
    expect(pinyin.getAttribute('aria-checked')).toBe('true')
    expect(JSON.parse(localStorage.getItem(PREFS_STORAGE_KEY)!)).toEqual({ learning: true, pinyin: true })
  })

  it('restores the reading position when a toggle changes the layout (VOC-06)', () => {
    const host = document.createElement('div')
    host.setAttribute('data-segment-id', 'shift-host')
    document.body.append(host)
    let top = 210
    const rect = (): DOMRect =>
      ({ top, bottom: top + 400, left: 0, right: 0, width: 0, height: 400, x: 0, y: top, toJSON: () => ({}) }) as DOMRect
    host.getBoundingClientRect = rect
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})

    const anchor = captureAnchor()
    expect(anchor).not.toBeNull()
    top = 60 // the highlights disappearing pulled the text up
    restoreAnchor(anchor)
    expect(scrollTo).toHaveBeenCalledWith(0, -150)

    host.remove()
    scrollTo.mockRestore()
  })

  it('scrolls back through the anchor after a toggle click', async () => {
    const user = userEvent.setup()
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const host = document.createElement('div')
    host.setAttribute('data-segment-id', 's1')
    document.body.append(host)
    let calls = 0
    host.getBoundingClientRect = () => {
      calls += 1
      const top = calls === 1 ? 210 : 90 // first read happens at capture time
      return { top, bottom: top + 400, left: 0, right: 0, width: 0, height: 400, x: 0, y: top, toJSON: () => ({}) } as DOMRect
    }
    render(<Harness segmentId="s1" layer="en" />)
    render(<ReadingToggles />)
    await user.click(screen.getByRole('switch', { name: /Mandarin highlights/ }))
    expect(scrollTo).toHaveBeenCalledWith(0, -120)
    host.remove()
    scrollTo.mockRestore()
  })
})
