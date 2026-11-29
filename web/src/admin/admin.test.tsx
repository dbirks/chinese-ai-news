// Admin UI behaviour (ADM-01/03/05, AC-24/25/26). No network: global fetch is mocked. Covers
// login posts the token, a 401 bounces to /admin/login, an action without a reason is blocked
// client-side, and withdraw posts the reason with the X-CSRF header.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { AdminPage } from '../pages/AdminPage'

function LocationProbe() {
  const loc = useLocation()
  return <div data-testid="location">{loc.pathname}</div>
}

/** Mount AdminPage the way routes.tsx does (a splat parent), so its nested relative routes resolve. */
function renderAdmin(entryPath: string) {
  return render(
    <MemoryRouter initialEntries={[entryPath]}>
      <Routes>
        <Route path="/admin/*" element={<AdminPage />} />
      </Routes>
      <LocationProbe />
    </MemoryRouter>,
  )
}

function json(status: number, obj: unknown) {
  return { ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(obj) } as Response
}

const overviewFixture = {
  generated_at: '2026-01-01T00:00:00Z',
  queue: { by_state: { queued: 1 }, oldest_queued_s: 60 },
  budget: { day: '2026-01-01', tokens_used: 100, daily_limit: 1000, paused: false, reason: 'ok' },
  sources: { total: 1, enabled: 1, disabled: 0, erroring: 0, backing_off: 0 },
  articles_by_status: { review_required: 2 },
  last_trend_snapshot: null,
  open_corrections: 0,
  recent_dead_jobs: [],
}

const articleFixture = {
  article: {
    id: 'art_1', source_id: 'example-lab', source_name: 'Example Lab', canonical_url: 'https://example.test/1',
    original_title: 'Sample article', status: 'review_required', status_reason: 'flags', published_at: null,
    suppressed: false, pinned_until: null, current_snapshot_id: null,
  },
  revisions: [], classifications: [], scores: [], summaries: [], translations: [], runs: [], snapshots: [],
}

/** A fetch spy that routes a couple of admin paths; other calls answer 404 with the error envelope. */
function mockFetch() {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    if (method === 'POST' && url === '/api/admin/login') return json(200, { ok: true, actor: 'admin' })
    if (url === '/api/admin/overview') return json(200, overviewFixture)
    if (url === '/api/admin/articles/art_1') return json(200, articleFixture)
    if (method === 'POST' && url === '/api/admin/articles/art_1/withdraw') return json(200, { withdrawn: true })
    return json(404, { error: { code: 'not_found', message: 'not found' } })
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

const callsTo = (fn: ReturnType<typeof mockFetch>, method: string, url: string) =>
  fn.mock.calls.filter(([input, init]) => String(input) === url && (init?.method ?? 'GET').toUpperCase() === method)

beforeEach(() => {
  window.localStorage.clear()
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('admin login (ADM-01)', () => {
  it('posts the token to /api/admin/login with credentials and the CSRF header', async () => {
    const fn = mockFetch()
    renderAdmin('/admin/login')
    await userEvent.type(screen.getByTestId('token-input'), 's3cr3t')
    await userEvent.click(screen.getByTestId('login-submit'))

    await waitFor(() => {
      const posts = callsTo(fn, 'POST', '/api/admin/login')
      expect(posts.length).toBe(1)
    })
    const call = fn.mock.calls.find(([input, i]) => String(input) === '/api/admin/login' && (i?.method ?? '') === 'POST')
    const init = call?.[1]
    expect(init).toBeDefined()
    expect(init!.credentials).toBe('same-origin')
    expect((init!.headers as Record<string, string>)['x-csrf']).toBe('1')
    expect(JSON.parse(String(init!.body))).toEqual({ token: 's3cr3t' })
  })

  it('shows the admin-disabled message on a 503', async () => {
    mockFetch()
    vi.stubGlobal('fetch', vi.fn(async () => json(503, { error: { code: 'admin_disabled', message: 'Admin access is disabled.' } })))
    renderAdmin('/admin/login')
    await userEvent.click(screen.getByTestId('login-submit'))
    const err = await screen.findByTestId('login-error')
    expect(err.textContent).toContain('Admin is disabled (no CAIN_ADMIN_TOKEN set).')
  })
})

describe('401 bounces to the login screen (ADM-01)', () => {
  it('redirects to /admin/login when a protected route returns 401', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(401, { error: { code: 'unauthorized', message: 'Admin authentication required.' } })))
    renderAdmin('/admin/articles/art_1')
    await waitFor(() => {
      expect(screen.getByTestId('location').textContent).toBe('/admin/login')
    })
  })
})

describe('reason-gated writes (AC-25/26)', () => {
  it('blocks a withdraw with no reason before any request goes out', async () => {
    const fn = mockFetch()
    renderAdmin('/admin/articles/art_1')
    await screen.findByTestId('action-withdraw') // detail loaded

    await userEvent.click(screen.getByTestId('action-withdraw-submit'))
    expect(await screen.findByTestId('action-withdraw-error')).toBeTruthy()
    expect(screen.getByTestId('action-withdraw-reason')).toBeTruthy()
    // No POST to withdraw was ever attempted.
    expect(callsTo(fn, 'POST', '/api/admin/articles/art_1/withdraw').length).toBe(0)
  })

  it('posts the withdraw with the reason and the X-CSRF header', async () => {
    const fn = mockFetch()
    renderAdmin('/admin/articles/art_1')
    await screen.findByTestId('action-withdraw')

    await userEvent.type(screen.getByTestId('action-withdraw-reason'), 'duplicate coverage')
    await userEvent.click(screen.getByTestId('action-withdraw-submit'))

    await waitFor(() => {
      expect(callsTo(fn, 'POST', '/api/admin/articles/art_1/withdraw').length).toBe(1)
    })
    const init = fn.mock.calls.find(([input, i]) => String(input) === '/api/admin/articles/art_1/withdraw' && (i?.method ?? '') === 'POST')![1]
    expect((init!.headers as Record<string, string>)['x-csrf']).toBe('1')
    expect(init!.credentials).toBe('same-origin')
    expect(JSON.parse(String(init!.body))).toMatchObject({ reason: 'duplicate coverage' })
  })
})
