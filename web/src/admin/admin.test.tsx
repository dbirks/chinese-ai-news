// Admin UI behaviour (ADM-01/03/05, AC-24/25/26). No network: global fetch is mocked. Covers
// login posts the token, a 401 bounces to /admin/login, an action without a reason is blocked
// client-side, and withdraw posts the reason with the X-CSRF header.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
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

// ── entity registry (ENT-01/ADM-05), snapshot rollback (PROV-04), lag (NFR-04) ──

const entityFixture = (over: Record<string, unknown> = {}) => ({
  id: 'ent_1', kind: 'person', name_en: 'Sample Scientist', name_zh: '示例科学家',
  aliases: ['A. Sample'], disambiguation: 'Not the other sample scientist.', status: 'unreviewed',
  same_name: ['ent_9'],
  profile: { roles: [{ role: 'chief scientist', org: 'Example Lab', as_of: '2026-11-01', source_url: 'https://example.test/people' }] },
  ...over,
})

const detailWithSnapshots = {
  article: {
    id: 'art_1', source_id: 'example-lab', source_name: 'Example Lab', canonical_url: 'https://example.test/1',
    original_title: 'Sample article', status: 'published', status_reason: null, published_at: '2026-01-02T00:00:00Z',
    suppressed: false, pinned_until: null, current_snapshot_id: 'snap_2',
  },
  revisions: [], classifications: [], scores: [], summaries: [], translations: [], runs: [],
  snapshots: [
    { id: 'snap_1', mode: 'summary_only', mode_reason: null, published_at: '2026-01-01T00:00:00Z', withdrawn_at: null },
    { id: 'snap_2', mode: 'excerpt', mode_reason: null, published_at: '2026-01-02T00:00:00Z', withdrawn_at: null },
  ],
}

const overviewLag = {
  ...overviewFixture,
  lag: { window_hours: 24, p50_minutes: 47.2, p90_minutes: 210, n: 4, source_delay: { p50_minutes: 12.5, n: 4 } },
}

/** Fetch spy for the registry/rollback/lag screens; unknown routes 404 like an older server. */
function mockRegistryFetch(opts: {
  entities?: unknown; entitiesStatus?: number; overview?: unknown; detail?: unknown; rollbackStatus?: number
} = {}) {
  const notFound = () => json(404, { error: { code: 'not_found', message: 'no such route' } })
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    if (method === 'GET' && url.startsWith('/api/admin/entities')) {
      return opts.entitiesStatus === 404 ? notFound()
        : json(200, opts.entities ?? { count: 1, entities: [entityFixture()] })
    }
    if (method === 'POST' && url === '/api/admin/entities') return json(200, { entity_id: 'ent_new', created: true, same_name: [] })
    if (method === 'PATCH' && url === '/api/admin/entities/ent_1') return json(200, { entity_id: 'ent_1', changed: true, same_name: [] })
    if (method === 'POST' && url === '/api/admin/entities/ent_1/approve') return json(200, { entity_id: 'ent_1', status: 'approved', same_name: ['ent_9'] })
    if (method === 'POST' && url === '/api/admin/entities/ent_1/retire') return json(200, { entity_id: 'ent_1', status: 'retired' })
    if (method === 'POST' && url === '/api/admin/articles/art_1/rollback') {
      return opts.rollbackStatus === 404 ? notFound() : json(200, { current_snapshot_id: 'snap_1' })
    }
    if (url === '/api/admin/overview') return json(200, opts.overview ?? overviewLag)
    if (url === '/api/admin/articles/art_1') return json(200, opts.detail ?? detailWithSnapshots)
    return notFound()
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

const sentBody = (fn: ReturnType<typeof mockRegistryFetch>, url: string, method = 'POST') => {
  const call = fn.mock.calls.find(([input, init]) => String(input) === url && (init?.method ?? 'GET').toUpperCase() === method)
  return call ? JSON.parse(String(call[1]?.body)) : null
}

describe('entity registry (ENT-01/ADM-05)', () => {
  it('searches the registry and shows dated roles and name collisions', async () => {
    const fn = mockRegistryFetch()
    renderAdmin('/admin/entities')
    await userEvent.click(screen.getByTestId('entities-search-btn'))

    const row = await screen.findByTestId('entity-row-ent_1')
    expect(row.textContent).toContain('Sample Scientist')
    expect(row.textContent).toContain('chief scientist · Example Lab · as of 2026-11-01')
    expect(row.textContent).toContain('shares a name with ent_9')
    expect(String(fn.mock.calls[0]?.[0])).toContain('/api/admin/entities?')
  })

  it('creates an entity from a reason-gated form with a dated, sourced role', async () => {
    const fn = mockRegistryFetch()
    renderAdmin('/admin/entities')
    await userEvent.click(screen.getByTestId('entities-new'))
    await screen.findByTestId('entity-form')

    await userEvent.type(screen.getByTestId('entity-name-en'), 'Example Lab')
    await userEvent.type(screen.getByTestId('entity-aliases'), 'EL, 示例实验室')
    await userEvent.click(screen.getByTestId('entity-role-add'))
    await userEvent.type(screen.getByTestId('entity-role-role-0'), 'publisher')
    await userEvent.type(screen.getByTestId('entity-role-as-of-0'), '2026-11-01')
    await userEvent.type(screen.getByTestId('entity-role-url-0'), 'https://example.test/about')

    // no reason yet: the write is blocked client-side (AC-25)
    await userEvent.click(screen.getByTestId('entity-save'))
    expect(within(screen.getByTestId('entity-form')).getByRole('alert').textContent).toContain('A reason is required')
    expect(sentBody(fn, '/api/admin/entities')).toBeNull()

    await userEvent.type(screen.getByTestId('entity-reason'), 'adding a source organisation')
    await userEvent.click(screen.getByTestId('entity-save'))
    await waitFor(() => expect(sentBody(fn, '/api/admin/entities')).toMatchObject({
      reason: 'adding a source organisation',
      kind: 'person',
      name_en: 'Example Lab',
      aliases: ['EL', '示例实验室'],
      profile: { roles: [{ role: 'publisher', org: null, as_of: '2026-11-01', source_url: 'https://example.test/about' }] },
    }))
  }, 15000)

  it('refuses a role without a date or an https source before writing', async () => {
    mockRegistryFetch()
    renderAdmin('/admin/entities')
    await userEvent.click(screen.getByTestId('entities-new'))
    await userEvent.type(screen.getByTestId('entity-name-zh'), '示例实验室')
    await userEvent.click(screen.getByTestId('entity-role-add'))
    await userEvent.type(screen.getByTestId('entity-role-role-0'), 'publisher')
    await userEvent.type(screen.getByTestId('entity-reason'), 'trying')
    await userEvent.click(screen.getByTestId('entity-save'))
    expect(within(screen.getByTestId('entity-form')).getByRole('alert').textContent)
      .toContain('needs as_of as an ISO date')
  })

  it('approves only when a role carries evidence, and posts the approve action', async () => {
    const fn = mockRegistryFetch()
    renderAdmin('/admin/entities')
    await userEvent.click(screen.getByTestId('entities-search-btn'))
    await userEvent.click(await screen.findByTestId('entity-edit-ent_1'))
    await screen.findByTestId('entity-form')

    await userEvent.type(screen.getByTestId('entity-reason'), 'checked the lab staff page')
    await userEvent.click(screen.getByTestId('entity-approve'))
    await waitFor(() => expect(sentBody(fn, '/api/admin/entities/ent_1/approve')).toEqual({ reason: 'checked the lab staff page' }))
  })

  it('disables approval for a profile with no sourced role', async () => {
    mockRegistryFetch({
      entities: { count: 1, entities: [entityFixture({ profile: { roles: [{ role: 'quoted researcher', org: null, as_of: '2026-11-01', source_url: null }] } })] },
    })
    renderAdmin('/admin/entities')
    await userEvent.click(screen.getByTestId('entities-search-btn'))
    await userEvent.click(await screen.findByTestId('entity-edit-ent_1'))

    expect((screen.getByTestId('entity-approve') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('entity-no-evidence').textContent).toContain('https source')
  })

  it('says plainly when the registry endpoints are not on this server', async () => {
    mockRegistryFetch({ entitiesStatus: 404 })
    renderAdmin('/admin/entities')
    await userEvent.click(screen.getByTestId('entities-search-btn'))
    expect((await screen.findByTestId('form-error')).textContent).toContain('Not available on this server')
  })
})

describe('publication snapshot rollback (PROV-04)', () => {
  it('offers rollback only for a version that is not current, and posts id + reason', async () => {
    const fn = mockRegistryFetch()
    renderAdmin('/admin/articles/art_1')
    await screen.findByTestId('snapshot-table')

    expect(screen.queryByTestId('rollback-open-snap_2')).toBeNull() // the current pointer
    await userEvent.click(screen.getByTestId('rollback-open-snap_1'))

    await userEvent.click(screen.getByTestId('rollback-submit-snap_1'))
    expect(callsTo(fn, 'POST', '/api/admin/articles/art_1/rollback').length).toBe(0)

    await userEvent.type(screen.getByTestId('rollback-reason-snap_1'), 'excerpt rights withdrawn')
    await userEvent.click(screen.getByTestId('rollback-submit-snap_1'))
    await waitFor(() =>
      expect(sentBody(fn, '/api/admin/articles/art_1/rollback')).toEqual({
        snapshot_id: 'snap_1', reason: 'excerpt rights withdrawn',
      }),
    )
  }, 15000)

  it('reports an unavailable rollback route as unavailable', async () => {
    mockRegistryFetch({ rollbackStatus: 404 })
    renderAdmin('/admin/articles/art_1')
    await screen.findByTestId('snapshot-table')

    await userEvent.click(screen.getByTestId('rollback-open-snap_1'))
    await userEvent.type(screen.getByTestId('rollback-reason-snap_1'), 'try it')
    await userEvent.click(screen.getByTestId('rollback-submit-snap_1'))
    await waitFor(() =>
      expect(within(screen.getByTestId('rollback-form-snap_1')).getByRole('alert').textContent)
        .toContain('Not available on this server'),
    )
  }, 15000)
})

describe('publish lag (NFR-04)', () => {
  it('shows the measured lag against the two-hour target', async () => {
    mockRegistryFetch()
    renderAdmin('/admin')
    const card = await screen.findByTestId('overview-lag-card')
    expect(card.textContent).toContain('47 min')
    expect(card.textContent).toContain('3 h 30 min')
    expect(card.textContent).toContain('median inside 2 h, but the tail misses it')
    expect(card.textContent).toContain('13 min') // source delay p50, rounded
    expect(card.textContent).toContain('Over the last 24 hours')
  })

  it('says when the server reports no lag at all', async () => {
    mockRegistryFetch({ overview: overviewFixture })
    renderAdmin('/admin')
    await screen.findByTestId('overview-lag-card')
    expect(screen.getByTestId('overview-lag-missing').textContent).toContain('Not reported by this server')
  })
})
