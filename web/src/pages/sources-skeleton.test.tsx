// D-036 §4.6/§4.7 for /sources: the placeholder is the directory (6 columns, the method blocks as
// the static copy the page already ships, the band counts as dark bars), not the shared feed
// skeleton, and it only appears after 150ms.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import sourcesJson from '../api/fixtures/sources.json'
import type { SourcesResponse } from '../api/feeds'
import { SourcesPage } from './SourcesPage'

const data = sourcesJson as unknown as SourcesResponse

const api = vi.hoisted(() => ({ getSources: vi.fn() }))
vi.mock('../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/feeds')>()),
  getSources: api.getSources,
}))

const pending = () => new Promise<never>(() => {})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('sources loading skeleton (D-036 §4)', () => {
  it('shows the band at once and the directory skeleton only after 150ms', () => {
    vi.useFakeTimers()
    api.getSources.mockImplementation(pending)
    render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )

    expect(screen.getByTestId('sources-page')).toBeTruthy()
    expect(screen.queryByTestId('sources-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(149)
    })
    expect(screen.queryByTestId('sources-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(1)
    })
    expect(screen.getByTestId('sources-loading')).toBeTruthy()
    // the feed skeleton is gone: this page loads as a table, not as a list of stories
    expect(screen.queryByTestId('feed-loading')).toBeNull()
  })

  it('is a 6-column table of bars with the method blocks as real static copy', () => {
    vi.useFakeTimers()
    api.getSources.mockImplementation(pending)
    const { container } = render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    act(() => {
      vi.advanceTimersByTime(150)
    })
    const sk = screen.getByTestId('sources-loading')

    // the four method blocks render with their real heading text and static body copy
    const headings = methodHeadings(sk)
    expect(headings).toEqual(['What we monitor', 'How items are selected', 'Summaries and translations', 'Known limits'])
    expect(sk.textContent).toMatch(/machine-generated/)

    // a real table: six headings, eight rows of bars, the same widths as the loaded page
    const headCells = sk.querySelectorAll('thead th')
    expect(headCells).toHaveLength(6)
    expect(Array.from(headCells).map((th) => th.textContent)).toEqual([
      'Source',
      'Type',
      'Topics',
      'We publish',
      'Status',
      'Checked',
    ])
    const rows = sk.querySelectorAll('tbody tr')
    expect(rows).toHaveLength(8)
    for (const row of rows) expect(row.querySelectorAll('td')).toHaveLength(6)
    expect(container.querySelectorAll('[data-testid="sources-loading"] tbody [class*="_bar_"]')).toHaveLength(8 * 6)
    // no invented health numbers, rights chips or status dots while the list is unknown
    expect(sk.querySelector('[class*="_dot_"]')).toBeNull()
    expect(sk.textContent).not.toMatch(/Active|Paused|Having trouble|Full translation/)
    expect(container.querySelector('[data-testid="source-counts"]')).toBeNull()
    expect(screen.getByTestId('source-counts-loading').querySelectorAll('[class*="_bar_"]')).toHaveLength(6)
    // the placeholder is aria-hidden chrome around an honest busy state
    expect(sk.getAttribute('aria-busy')).toBe('true')
    expect(sk.textContent).toContain('Loading sources…')
  })

  it('replaces the placeholder with the real table and drops the band bars', async () => {
    api.getSources.mockResolvedValue(data)
    render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    await screen.findByTestId('sources-table')
    expect(screen.queryByTestId('sources-loading')).toBeNull()
    expect(screen.queryByTestId('source-counts-loading')).toBeNull()
    expect(screen.getByTestId('source-counts').textContent).toBe('2active1having trouble1paused')
  })

  it('keeps the error state honest after the skeleton', async () => {
    api.getSources.mockRejectedValue(new Error('boom'))
    render(
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>,
    )
    await screen.findByTestId('feed-error')
    expect(screen.queryByTestId('sources-loading')).toBeNull()
  })
})

function methodHeadings(scope: HTMLElement): string[] {
  return Array.from(scope.querySelectorAll('h2')).map((h) => h.textContent ?? '')
}
