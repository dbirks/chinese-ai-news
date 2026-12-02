// /sources (D-033 §3): band health counts derived from the list, humanised types, rights chips, checked labels.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import sourcesJson from '../api/fixtures/sources.json'
import type { SourceInfo, SourcesResponse } from '../api/feeds'
import { SourcesPage } from './SourcesPage'
import {
  checkedLabel,
  humanizeSourceType,
  rightsLabel,
  sourceCounts,
  statusWord,
} from './SourcesPage'

const data = sourcesJson as unknown as SourcesResponse

const api = vi.hoisted(() => ({ getSources: vi.fn() }))
vi.mock('../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/feeds')>()),
  getSources: api.getSources,
}))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('source presentational helpers', () => {
  it('computes health counts from the list (not hard-coded)', () => {
    const counts = sourceCounts(data.sources)
    expect(counts).toEqual([
      { n: 2, l: 'active', key: 'active' },
      { n: 1, l: 'having trouble', key: 'trouble' },
      { n: 1, l: 'paused', key: 'paused' },
    ])
  })

  it('humanises source_type codes', () => {
    expect(humanizeSourceType('trade_press')).toBe('Trade press')
    expect(humanizeSourceType('research_blog')).toBe('Research blog')
    expect(humanizeSourceType('forum')).toBe('Forum')
    expect(humanizeSourceType('blog')).toBe('Blog')
  })

  it('labels rights modes for the chip', () => {
    expect(rightsLabel('full')).toBe('Full translation')
    expect(rightsLabel('excerpt')).toBe('Excerpt')
    expect(rightsLabel('summary_only')).toBe('Summary')
    expect(rightsLabel('link_only')).toBe('Not published')
  })

  it('words and colours statuses', () => {
    expect(statusWord('active')).toBe('Active')
    expect(statusWord('error')).toBe('Having trouble')
    expect(statusWord('paused')).toBe('Paused')
  })

  it('labels the checked time: HH:MM today, "N days ago" otherwise, "—" for none', () => {
    const now = new Date(2026, 10, 28, 21, 30) // local 28 Nov 2026
    expect(checkedLabel('2026-11-28T20:10:00', now)).toMatch(/20:10/)
    expect(checkedLabel('2026-11-20T08:00:00', now)).toBe('8 days ago')
    expect(checkedLabel('2026-11-27T08:00:00', now)).toBe('1 day ago')
    expect(checkedLabel(null, now)).toBe('—')
  })
})

describe('SourcesPage', () => {
  it('renders band counts, humanised types and rights chips from the API list', async () => {
    api.getSources.mockResolvedValue(data)
    render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByTestId('sources-table')).toBeTruthy())

    // Band aside shows "2 active / 1 having trouble / 1 paused".
    expect(screen.getByTestId('source-counts').textContent).toBe('2active1having trouble1paused')

    // Rights chips appear once in the desktop table and once in the phone cards.
    for (const label of ['Full translation', 'Excerpt', 'Summary', 'Not published']) {
      expect(screen.getAllByText(label).length).toBeGreaterThanOrEqual(2)
    }

    // Topic tags are shown as words, not slugs (D-036 review: the table printed "technology_culture").
    expect(screen.getAllByText('Inference, Attention, Evaluation').length).toBeGreaterThanOrEqual(1)
    // Humanised type strings (exact in the table cell; the phone card merges type · topics).
    expect(screen.getAllByText('Trade press').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Research blog').length).toBeGreaterThanOrEqual(1)
    // The merged card meta line still renders the humanised type for the phone layout.
    expect(screen.getAllByText(/^Trade press · /).length).toBeGreaterThanOrEqual(1)

    // Honest empty value for a source with no Chinese name (Sample Engineer Notes) still lists English name.
    expect(screen.getAllByText(/Sample Engineer Notes/).length).toBeGreaterThanOrEqual(2)
  })

  it('leads with the four method blocks in the design order, then the labelled directory (D-036 §7)', async () => {
    api.getSources.mockResolvedValue(data)
    const { container } = render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByTestId('sources-table')).toBeTruthy())

    const methods = screen.getByTestId('methodology')
    const blocks = within(methods).getAllByRole('heading', { level: 2 })
    expect(blocks.map((h) => h.textContent)).toEqual([
      'What we monitor',
      'How items are selected',
      'Summaries and translations',
      'Known limits',
    ])
    // text is the served methodology, rendered as plain text (no markdown syntax leaks)
    expect(within(methods).getAllByText(/Sample fixture text/).length).toBeGreaterThanOrEqual(4)
    expect(methods.textContent).not.toContain('##')

    // the blocks sit between the band and the table, and the table keeps its "Monitored sources" label
    const body = container.querySelector('[data-testid="sources-page"]')!
    const order = Array.from(body.querySelectorAll('[data-testid="methodology"], [data-testid="sources-dir-label"], [data-testid="sources-table"], [data-testid="sources-credit"]')).map(
      (n) => (n as HTMLElement).getAttribute('data-testid'),
    )
    expect(order).toEqual(['methodology', 'sources-dir-label', 'sources-table', 'sources-credit'])
    expect(screen.getByTestId('sources-dir-label').textContent).toBe('Monitored sources')

    // the old "Note" callout is gone (its caveat now lives in "Known limits")
    expect(screen.queryByTestId('sources-note')).toBeNull()
    // so is the Notices section (D-036 §7.3)
    expect(screen.queryByTestId('source-notices')).toBeNull()
    expect(screen.queryByRole('heading', { name: 'Notices' })).toBeNull()
  })

  it('falls back to the same four blocks in order when the API serves no methodology (no empty grid)', async () => {
    api.getSources.mockResolvedValue({ sources: data.sources, methodology_md: '' })
    render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    const methods = await waitFor(() => screen.getByTestId('methodology'))
    expect(within(methods).getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      'What we monitor',
      'How items are selected',
      'Summaries and translations',
      'Known limits',
    ])
    // the honest notices the sections now carry did not disappear with the served text
    expect(within(methods).getByText(/machine-generated/)).toBeTruthy()
    expect(within(methods).getByText(/not a representative sample/)).toBeTruthy()
  })

  it('credits the Chinese font, with its licence, in one line under the table (D-036 §7.3)', async () => {
    api.getSources.mockResolvedValue(data)
    render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    const credit = await waitFor(() => screen.getByTestId('sources-credit'))
    expect(credit.textContent).toContain('KingHwa OldSong')
    const licence = within(credit).getByRole('link', { name: 'free-use licence' })
    expect(licence.getAttribute('href')).toBe('/fonts/LICENSE-KingHwaOldSong.txt')
    expect(credit.querySelector('[lang="zh-Hant"]')?.textContent).toBe('京華老宋体')
  })

  it('keeps untrusted names as plain text (no raw HTML rendering)', async () => {
    const evil = {
      id: 'x',
      name: '<img src=x onerror=alert(1)>',
      name_zh: null,
      source_type: 'blog',
      homepage: 'https://example.org',
      topics: [],
      rights_mode: 'summary_only',
      region: null,
      affiliation: null,
      last_success_at: null,
      status: 'active',
    } satisfies SourceInfo
    api.getSources.mockResolvedValue({ sources: [evil], methodology_md: '' })
    const { container } = render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByTestId('sources-table')).toBeTruthy())
    expect(container.querySelector('img[src="x"]')).toBeNull()
    expect(screen.getAllByText('<img src=x onerror=alert(1)>').length).toBeGreaterThanOrEqual(2)
  })
})
