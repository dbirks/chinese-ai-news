// Security regression tests for the reader client: the model/scraped URLs that reach the DOM, the
// URL fragment the address bar hands us, and the browser-local saved-word store.
//
// Threat model: article text, titles, source names, entity bios, glossary entries and summaries are
// model output produced from attacker-controlled pages, and they arrive as JSON. Anything of theirs
// that becomes an `href`/`src` is a stored-XSS path (`javascript:`, `data:text/html`), a crash path
// (a fragment that `decodeURIComponent` refuses, with no error boundary in this app), or a freeze
// path (a hand-edited localStorage document). Every fixture string below is obviously synthetic.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { EntityCard, Provenance } from './api/types'
import type { PersonProfile } from './api/feeds'
import personJson from './api/fixtures/person.json'
import trendsJson from './api/fixtures/trends.json'
import { AuthorBox } from './components/article/Rail'
import { HowThisWasMade } from './components/article/HowThisWasMade'
import { PeoplePage } from './pages/PeoplePage'
import { TrendingPage } from './pages/TrendingPage'
import { MemoryRouter, Route, Routes } from 'react-router'
import { decodeFragment, safeHref } from './lib/safe-url'
import { isSafeId, isSaved, list, remove, save, VOCAB_EVENT, VOCAB_STORAGE_KEY } from './lib/vocab'
import { WITHHELD_TITLE } from './components/SafeLink'

const feedsApi = vi.hoisted(() => ({ getPerson: vi.fn() }))
vi.mock('./api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api/feeds')>()),
  ...feedsApi,
}))

const glossaryApi = vi.hoisted(() => ({ getTrends: vi.fn() }))
vi.mock('./api/glossary', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api/glossary')>()),
  ...glossaryApi,
}))

/** Every source file in src/, as raw text, via Vite — so this test needs no Node types. */
const RAW_SOURCES = import.meta.glob<string>(['./**/*.ts', './**/*.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
})

function sourceEntries(): [string, string][] {
  return Object.entries(RAW_SOURCES).filter(
    ([path]) => !/\.test\.tsx?$/.test(path) && !path.includes('fixtures/') && !path.endsWith('.gen.ts'),
  )
}

afterEach(() => {
  cleanup()
  localStorage.clear()
  vi.clearAllMocks()
})

// ── 1. untrusted URLs ────────────────────────────────────────────────────────────────────────

describe('safeHref: only http(s) reaches an href', () => {
  const REJECTED: [string, unknown][] = [
    ['javascript: with a payload', 'javascript:alert(document.domain)'],
    ['javascript: in upper case', 'JAVASCRIPT:alert(1)'],
    ['javascript: mixed case', 'JaVaScRiPt:alert(1)'],
    ['javascript: behind a tab', '\tjavascript:alert(1)'],
    ['javascript: behind a newline', '\njavascript:alert(1)'],
    ['javascript: with a break inside the scheme', 'java\nscript:alert(1)'],
    ['javascript: with a NUL in the scheme', 'javascript\u0000:alert(1)'],
    ['a mangled http: scheme (a fuzz case: parses differently per base)', 'HTTp:>&][Ab'],
    ['http: with no authority', 'http:example.org'],
    ['bare relative reference', 'glossary/gl_x'],
    ['query-only relative reference', '?t=evil'],
    ['fragment-only relative reference', '#frag'],
    ['data: html', 'data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg=='],
    ['data: svg', 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg"/>'],
    ['vbscript:', 'vbscript:msgbox(1)'],
    ['file:', 'file:///etc/passwd'],
    ['blob:', 'blob:https://example.org/1f0b'],
    ['about:', 'about:blank'],
    ['mailto:', 'mailto:reader@example.org'],
    ['tel:', 'tel:+123456'],
    ['empty', ''],
    ['only spaces', '   '],
    ['scheme with no host', 'http://'],
    ['null', null],
    ['undefined', undefined],
    ['number', 42],
    ['object', { href: 'https://example.org' }],
    ['array', ['https://example.org']],
    ['boolean', true],
  ]

  it.each(REJECTED)('refuses %s', (_label, value) => {
    expect(safeHref(value)).toBeUndefined()
  })

  const ACCEPTED: [string, string][] = [
    ['https', 'https://example.org/a?b=1'],
    ['http', 'http://example.org/a'],
    ['our own photo endpoint', '/api/people/ent_sample/photo'],
    ['a site path', '/glossary/gl_x'],
    ['protocol relative', '//example.org/a'],
  ]

  it.each(ACCEPTED)('keeps %s verbatim', (_label, value) => {
    expect(safeHref(value)).toBe(value)
  })

  it('never returns a string the browser could follow to another scheme', () => {
    // Whatever survives must be `scheme://…` or a root-relative path: no base-relative form, so the
    // decision cannot change with the page it happens to be rendered on.
    for (const value of ['https://example.org/a', '/api/people/x/photo', '//example.org/a', 'javascript:alert(1)', 'HTTp:>&', 'data:text/html,x']) {
      const kept = safeHref(value)
      if (kept === undefined) continue
      expect(kept.startsWith('/') || /^[a-z][a-z0-9+.-]*:\/\//i.test(kept)).toBe(true)
      expect(['http:', 'https:']).toContain(new URL(kept, 'https://chinese-ai.news/').protocol)
    }
  })
})

describe('decodeFragment: a bad escape opens nothing instead of throwing', () => {
  it.each([
    ['a lone percent', '#%'],
    ['a bad escape', '#%zz'],
    ['a truncated escape', '#%e2%8'],
    ['no hash at all', '%'],
    ['not a string', null],
  ])('returns an empty fragment for %s', (_label, value) => {
    expect(() => decodeFragment(value)).not.toThrow()
    expect(decodeFragment(value)).toBe('')
  })

  it('decodes an ordinary fragment', () => {
    expect(decodeFragment('#tr_t%201')).toBe('tr_t 1')
    expect(decodeFragment('#seg-s1')).toBe('seg-s1')
    expect(decodeFragment('')).toBe('')
  })
})

// ── 2. the render paths that used to take the string as it came ──────────────────────────────

const provenance: Provenance = {
  summary: null,
  translation: null,
  source_published_at: null,
  discovered_at: '2026-11-28T10:05:00Z',
  last_updated_at: '2026-11-28T10:05:00Z',
}

function entity(sources: { title: string; url: string }[], sourceUrl: string): EntityCard {
  return {
    id: 'ent_sample_lab',
    kind: 'organization',
    name_en: 'Sample Lab',
    name_zh: null,
    context_note: null,
    roles: [{ role: 'CEO', org: null, as_of: null, source_url: sourceUrl }],
    status: 'approved',
    background: {
      text_en: 'A synthetic organisation used only by these tests.',
      source_title: 'Sample source',
      source_url: sources[0]?.url ?? sourceUrl,
      source_lang: 'web',
      summarized_by: 'sample-model@1',
      sources,
    },
  }
}

describe('author box source links', () => {
  it('does not turn a javascript: citation into a link, but still shows the label', () => {
    render(
      <MemoryRouter>
        <AuthorBox
          article={{
            author: 'Sample Author',
            author_profile: entity(
              [{ title: 'Sample citation', url: 'javascript:alert(document.domain)' }],
              'javascript:alert(1)',
            ),
          }}
        />
      </MemoryRouter>,
    )
    const box = screen.getByTestId('author-sources')
    expect(box.querySelector('a')).toBeNull()
    expect(box.textContent).toContain('Sources:')
    expect(box.querySelector(`[title="${WITHHELD_TITLE}"]`)).toBeTruthy()
    // the payload is text to the reader, never an executable address
    expect(document.body.innerHTML).not.toContain('javascript:alert')
  })

  it('keeps an https citation as a link with noopener noreferrer', () => {
    render(
      <MemoryRouter>
        <AuthorBox
          article={{
            author: 'Sample Author',
            author_profile: entity(
              [{ title: 'Sample citation', url: 'https://example.org/a' }],
              'https://example.org/role',
            ),
          }}
        />
      </MemoryRouter>,
    )
    const link = screen.getByTestId('author-sources').querySelector('a')
    expect(link?.getAttribute('href')).toBe('https://example.org/a')
    expect(link?.getAttribute('rel')).toBe('noopener noreferrer')
    expect(link?.getAttribute('target')).toBe('_blank')
  })
})

describe('how this was made: the link out', () => {
  it('refuses a javascript: original_url', () => {
    render(<HowThisWasMade provenance={provenance} originalUrl="javascript:alert(document.domain)" />)
    const anchor = screen.getByTestId('original-link')
    expect(anchor.tagName).toBe('SPAN')
    expect(anchor.getAttribute('href')).toBeNull()
    expect(anchor.textContent).toContain('Original article')
  })

  it('refuses a data: original_url and shows the plain text', () => {
    render(<HowThisWasMade provenance={provenance} originalUrl="data:text/html,<script>alert(1)</script>" />)
    const anchor = screen.getByTestId('original-link')
    expect(anchor.tagName).toBe('SPAN')
    expect(document.body.innerHTML).not.toContain('<script>')
  })

  it('links an http(s) original and never leaks the opener', () => {
    render(<HowThisWasMade provenance={provenance} originalUrl="https://example.org/original" />)
    const anchor = screen.getByTestId('original-link')
    expect(anchor.tagName).toBe('A')
    expect(anchor.getAttribute('href')).toBe('https://example.org/original')
    expect(anchor.getAttribute('rel')).toContain('noopener')
    expect(anchor.getAttribute('rel')).toContain('noreferrer')
  })
})

function person(over: Partial<PersonProfile> = {}): PersonProfile {
  const base = JSON.parse(JSON.stringify(personJson)) as PersonProfile
  return { ...base, ...over }
}

function renderPerson() {
  return render(
    <MemoryRouter initialEntries={['/people/sample-person-1']}>
      <Routes>
        <Route path="/people/:id" element={<PeoplePage />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('/people profile: photo and source addresses', () => {
  beforeEach(() => {
    glossaryApi.getTrends.mockResolvedValue(trendsJson)
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  it('serves a same-origin photo path', async () => {
    feedsApi.getPerson.mockResolvedValue(person())
    renderPerson()
    const img = (await screen.findByTestId('person-photo')) as HTMLImageElement
    expect(img.getAttribute('src')).toBe('/api/people/sample-person-1/photo')
  })

  it('shows the initials block instead of putting a data: URI into img src', async () => {
    const poisoned = person()
    poisoned.photo = {
      url: 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
      license: 'CC BY-SA 4.0',
      credit: 'Sample',
      file_page_url: 'https://example.org/commons/File:Sample.png',
    }
    feedsApi.getPerson.mockResolvedValue(poisoned)
    renderPerson()
    await screen.findByTestId('person-name')
    expect(screen.queryByTestId('person-photo')).toBeNull()
    expect(screen.getByTestId('person-photo-placeholder')).toBeTruthy()
    expect(document.body.innerHTML).not.toContain('data:image/svg')
  })

  it('renders the photo credit as text when the file page is not a web address', async () => {
    const poisoned = person()
    poisoned.photo = {
      url: '/api/people/sample-person-1/photo',
      license: 'CC BY-SA 4.0',
      credit: 'Sample',
      file_page_url: 'javascript:alert(1)',
    }
    feedsApi.getPerson.mockResolvedValue(poisoned)
    renderPerson()
    const credit = await screen.findByTestId('person-photo-credit')
    expect(credit.tagName).toBe('SPAN')
    expect(credit.getAttribute('href')).toBeNull()
    expect(credit.textContent).toContain('Photo: Sample, CC BY-SA 4.0')
  })

  it('will not link a role source or an extra background source that is not http(s)', async () => {
    const poisoned = person()
    poisoned.roles = [{ role: 'CEO', org: null, as_of: null, source_url: 'javascript:alert(1)' }]
    if (poisoned.background) {
      poisoned.background.source_url = 'javascript:alert(2)'
      poisoned.background.sources = [{ title: 'Evil', url: 'vbscript:msgbox(1)' }]
    }
    feedsApi.getPerson.mockResolvedValue(poisoned)
    renderPerson()
    const roleSource = await screen.findByTestId('role-source-0')
    expect(roleSource.tagName).toBe('SPAN')
    const list = screen.getByTestId('person-bg-sources')
    expect(list.querySelector('a')).toBeNull()
    expect(list.querySelector('span[class*="bgLink"]')).toBeTruthy()
    expect(document.body.innerHTML).not.toContain('javascript:alert')
  })
})

// ── 3. the address bar ───────────────────────────────────────────────────────────────────────

describe('/trending with a hostile fragment', () => {
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  function renderAt(entry: string) {
    return render(
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/trending" element={<TrendingPage />} />
        </Routes>
      </MemoryRouter>,
    )
  }

  it('renders the page for a fragment decodeURIComponent would throw on', async () => {
    glossaryApi.getTrends.mockResolvedValue(trendsJson)
    renderAt('/trending#%zz')
    await screen.findByTestId('trending-list')
    expect(screen.getByTestId('trending-page')).toBeTruthy()
    // nothing opens: a broken fragment names no theme
    expect(screen.getAllByRole('button').every((b) => b.getAttribute('aria-expanded') === 'false')).toBe(true)
    expect(screen.getByTestId('trend-pane-hint')).toBeTruthy()
  })

  it('still opens the theme a well-formed fragment names', async () => {
    glossaryApi.getTrends.mockResolvedValue(trendsJson)
    const first = (trendsJson.items as { id: string }[])[0]
    renderAt(`/trending#${encodeURIComponent(first.id)}`)
    await screen.findByTestId('trending-list')
    expect(screen.getByTestId(`trend-row-${first.id}`).getAttribute('aria-expanded')).toBe('true')
    expect(screen.queryByTestId('trend-pane-hint')).toBeNull()
  })
})

// ── 4. the browser-local saved-word store ────────────────────────────────────────────────────

describe('saved words: a hostile localStorage document', () => {
  const PROTOTYPE_KEYS = Object.getOwnPropertyNames(Object.prototype)

  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
  })

  function put(doc: unknown) {
    localStorage.setItem(VOCAB_STORAGE_KEY, typeof doc === 'string' ? doc : JSON.stringify(doc))
  }

  it('refuses to save a word named after a prototype slot', () => {
    for (const id of ['__proto__', 'constructor', 'prototype']) {
      expect(isSafeId(id)).toBe(false)
      expect(() => save({ id, surface: '示例', pinyin: 'shì lì', english: 'sample' })).toThrow()
      expect(isSaved(id)).toBe(false)
      expect(() => remove(id)).not.toThrow()
    }
    // the decisive part: nothing landed on Object.prototype
    expect(Object.getOwnPropertyNames(Object.prototype)).toEqual(PROTOTYPE_KEYS)
    expect(({} as Record<string, unknown>).surface).toBeUndefined()
    expect(([] as unknown as Record<string, unknown>).saved_at).toBeUndefined()
  })

  it('ignores prototype-named keys in a stored document and keeps the rest', () => {
    put({
      version: 1,
      entries: {
        __proto__: { saved_at: '2026-01-01T00:00:00Z', surface: 'polluted' },
        constructor: { saved_at: '2026-01-01T00:00:00Z' },
        'gl_ok': { saved_at: '2026-01-02T00:00:00Z', surface: '示例' },
      },
    })
    const items = list()
    expect(items.map((i) => i.id)).toEqual(['gl_ok'])
    expect(Object.getOwnPropertyNames(Object.prototype)).toEqual(PROTOTYPE_KEYS)
  })

  it('drops fields and documents that are enormous or the wrong shape', () => {
    put({ version: 1, entries: { gl_big: { saved_at: 'x'.repeat(50_000) } } })
    expect(list()).toEqual([])
    put(JSON.stringify({ version: 1, entries: { gl_huge: { saved_at: '2026-01-01T00:00:00Z', english: 'e'.repeat(50_000) } } }))
    expect(list().map((i) => i.english)).toEqual([undefined])

    const many: Record<string, unknown> = {}
    for (let i = 0; i < 6000; i += 1) many[`gl_${i}`] = { saved_at: '2026-01-01T00:00:00Z' }
    put({ version: 1, entries: many })
    expect(list().length).toBeLessThanOrEqual(5000)

    for (const junk of ['not json', '{"entries":[]}', '{"entries":3}', '[1,2]', 'null', '"a"']) {
      put(junk)
      expect(() => list()).not.toThrow()
      expect(list()).toEqual([])
    }
  })

  it('still saves and reads an ordinary word (the guard is not a regression)', () => {
    save({ id: 'gl_tuili', surface: '推理', pinyin: 'tuī lǐ', english: 'reasoning', sense_id: 's1', article_id: 'a1' })
    window.dispatchEvent(new Event(VOCAB_EVENT))
    expect(isSaved('gl_tuili')).toBe(true)
    expect(list()[0].surface).toBe('推理')
    expect(Object.getOwnPropertyNames(Object.prototype)).toEqual(PROTOTYPE_KEYS)
    remove('gl_tuili')
    expect(isSaved('gl_tuili')).toBe(false)
  })
})

// ── 5. source-level invariants (kept honest by grep, not by trust) ───────────────────────────

describe('no HTML sinks and one external-link component', () => {
  const FORBIDDEN = [
    'dangerouslySetInnerHTML',
    'innerHTML',
    'outerHTML',
    'insertAdjacentHTML',
    'document.write',
    'createContextualFragment',
    'eval(',
    'new Function(',
  ]

  it.each(sourceEntries().map(([path, text]) => [path, text]))('%s has no HTML-injection sink', (_label, text) => {
    for (const needle of FORBIDDEN) expect(text).not.toContain(needle)
  })

  it('opens external links only through SafeLink', () => {
    const offenders = sourceEntries()
      .filter(([path, text]) => path !== './components/SafeLink.tsx' && text.includes('target="_blank"'))
      .map(([path]) => path)
    expect(offenders).toEqual([])
  })

  it('keeps the admin area out of Web Storage and cookies', () => {
    // ADM-01: the session cookie is the credential; a token in localStorage is readable by any XSS
    // on the origin and is sent by no request, so it must never appear there.
    const offenders = sourceEntries()
      .filter(([path, text]) => path.startsWith('./admin/') && /localStorage|sessionStorage|document\.cookie/.test(text))
      .map(([path]) => path)
    expect(offenders).toEqual([])
  })
})
