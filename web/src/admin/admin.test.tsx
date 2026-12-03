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
    { id: 'snap_1', mode: 'full', mode_reason: null, published_at: '2026-01-01T00:00:00Z', withdrawn_at: null },
    { id: 'snap_2', mode: 'full', mode_reason: null, published_at: '2026-01-02T00:00:00Z', withdrawn_at: null },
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

    await userEvent.type(screen.getByTestId('rollback-reason-snap_1'), 'rights withdrawn')
    await userEvent.click(screen.getByTestId('rollback-submit-snap_1'))
    await waitFor(() =>
      expect(sentBody(fn, '/api/admin/articles/art_1/rollback')).toEqual({
        snapshot_id: 'snap_1', reason: 'rights withdrawn',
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

// ── pipeline health (PIPE-08), content mix (ED-06), annotation review (ANN-07), rights basis ──

const healthFixture = {
  measured: true,
  checked_at: '2026-01-02T03:00:00Z',
  stale_reviews: { window_hours: 24, summaries: 3, translations: 1, total: 4, oldest_age_hours: 61.5 },
  spend: { today_tokens: 4_200_000, avg_7d_tokens: 300_000, anomaly: true, rule: 'today > 3× the previous 7-day average and > 1,000,000 tokens' },
}

const mixFixture = {
  total: 4,
  sections: [
    { key: 'models_research', name: null, count: 2, share: 0.5 },
    { key: 'open_source', name: null, count: 1, share: 0.25 },
    { key: 'voices', name: null, count: 1, share: 0.25 },
  ],
  forms: [
    { key: 'news', name: null, count: 2, share: 0.5 },
    { key: 'tutorial', name: null, count: 1, share: 0.25 },
    { key: 'opinion', name: null, count: 1, share: 0.25 },
  ],
  sources: [
    { key: 'src_lab', name: 'Example Lab', count: 3, share: 0.75 },
    { key: 'src_weekly', name: 'Sample Weekly', count: 1, share: 0.25 },
  ],
  top_source: { key: 'src_lab', name: 'Example Lab', count: 3, share: 0.75 },
}

const annotationsFixture = {
  article_id: 'art_1',
  count: 2,
  valid_count: 1,
  items: [
    { id: 'ann_1', revision_id: 'rev_1', revision_ordinal: 1, artifact_type: 'summary', artifact_id: 'sum_1', segment_id: 'c0', start_cp: 0, end_cp: 11, surface: 'Example Lab', kind: 'contested', note: 'The annotator guessed at this one.', uncertain: false, learning_only: false, valid: true, glossary_entry_id: null, sense_id: null, entity_id: null, created_at: '2026-01-02T00:00:00Z' },
    { id: 'ann_2', revision_id: 'rev_1', revision_ordinal: 1, artifact_type: 'summary', artifact_id: 'sum_1', segment_id: 'c0', start_cp: 40, end_cp: 55, surface: 'sample model', kind: 'term', note: 'Sample glossary note.', uncertain: true, learning_only: false, valid: false, glossary_entry_id: null, sense_id: null, entity_id: null, created_at: '2026-01-02T00:00:00Z' },
  ],
}

const sourceFixture = {
  id: 'src_lab', name: 'Example Lab', name_zh: null, homepage: 'https://example.test', adapter: 'rss',
  source_type: 'independent_blog', section_hint: null, rights_mode: 'full', rights_basis: 'owner_accepted',
  enabled: true, poll_interval_s: 900, priority: 50, max_excerpt_chars: 0, allow_model_processing: true,
  last_attempt_at: null, last_success_at: null, consecutive_errors: 0, last_error: null,
  next_due_at: null, backoff_until: null, adapter_config: {}, recent_polls: [],
}

/** Fetch spy for the health/mix/annotation/rights screens; unknown routes 404 like an older server. */
function mockGapFetch(opts: {
  overview?: unknown; annotations?: unknown; annotationsStatus?: number; sources?: unknown
} = {}) {
  const notFound = () => json(404, { error: { code: 'not_found', message: 'no such route' } })
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    if (url === '/api/admin/overview') {
      return json(200, opts.overview ?? { ...overviewLag, pipeline_health: healthFixture, content_mix: mixFixture })
    }
    if (url === '/api/admin/articles/art_1') return json(200, detailWithSnapshots)
    if (url === '/api/admin/articles/art_1/annotations') {
      return opts.annotationsStatus === 404 ? notFound() : json(200, opts.annotations ?? annotationsFixture)
    }
    if (url === '/api/admin/sources') return json(200, opts.sources ?? { sources: [sourceFixture], count: 1 })
    if (method === 'POST' && url === '/api/admin/annotations/ann_1/suppress') {
      return json(200, { annotation_id: 'ann_1', article_id: 'art_1', valid: false })
    }
    return notFound()
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

describe('pipeline health (PIPE-08)', () => {
  it('shows the stalled reviews and the spending verdict from the last sweep', async () => {
    mockGapFetch()
    renderAdmin('/admin')
    const card = await screen.findByTestId('overview-pipeline-card')
    expect(card.textContent).toContain('reviews over 24 h')
    expect(card.textContent).toContain('stalled translations')
    expect(card.textContent).toContain('2 d 14 h') // 61.5 h, rounded
    expect(card.textContent).toContain('4,200,000')
    expect(card.textContent).toContain('300,000')
    expect(screen.getByTestId('overview-spend-note').textContent).toContain('spend anomaly')
    expect(card.textContent).toContain('2026-01-02 03:00Z')
    expect(card.textContent).toContain('1,000,000')
  })

  it('says a quiet sweep was quiet, and an unrun sweep is not a zero', async () => {
    mockGapFetch({
      overview: {
        ...overviewFixture,
        pipeline_health: {
          measured: true, checked_at: '2026-01-02T03:00:00Z',
          stale_reviews: { window_hours: 24, summaries: 0, translations: 0, total: 0, oldest_age_hours: null },
          spend: { today_tokens: 40_000, avg_7d_tokens: 300_000, anomaly: false, rule: 'today > 3× the average' },
        },
      },
    })
    renderAdmin('/admin')
    const card = await screen.findByTestId('overview-pipeline-card')
    expect(screen.getByTestId('overview-spend-note').textContent).toContain('spend normal')
    expect(card.textContent).toContain('—') // an unmeasured wait is never drawn as 0 h
  })

  it('says when no sweep has run, and when a sweep predates one of the two checks', async () => {
    mockGapFetch({ overview: { ...overviewFixture, pipeline_health: { measured: false, checked_at: null, stale_reviews: null, spend: null } } })
    renderAdmin('/admin')
    expect((await screen.findByTestId('overview-pipeline-missing')).textContent).toContain('has not run')

    mockGapFetch({ overview: { ...overviewFixture, pipeline_health: { measured: true, checked_at: '2026-01-02T03:00:00Z', stale_reviews: null, spend: null } } })
    renderAdmin('/admin/overview')
    await screen.findByTestId('overview-pipeline-card')
    expect(screen.getByTestId('overview-stale-missing').textContent).toContain('Stale reviews not reported')
    expect(screen.getByTestId('overview-spend-missing').textContent).toContain('Spend not reported')
  })
})

describe('content mix (ED-06)', () => {
  it('describes the published set: sections, top forms and source concentration', async () => {
    mockGapFetch()
    renderAdmin('/admin')
    const card = await screen.findByTestId('overview-mix-card')
    expect(card.textContent).toContain('published stories')
    const sections = screen.getByTestId('mix-sections')
    expect(sections.textContent).toContain('models_research')
    expect(sections.textContent).toContain('2 · 50%')
    expect(screen.getByTestId('mix-forms').textContent).toContain('opinion')
    expect(screen.getByTestId('mix-concentration').textContent).toContain('Example Lab')
    expect(screen.getByTestId('mix-concentration').textContent).toContain('3 of 4 (75%)')
    expect(card.textContent).toContain('no quotas')
    // descriptive only: nothing on this card can change what is published
    expect(card.querySelectorAll('button')).toHaveLength(0)
  })

  it('says so when nothing is published, or the server does not report it', async () => {
    mockGapFetch({ overview: { ...overviewFixture, content_mix: { total: 0, sections: [], forms: [], sources: [], top_source: null } } })
    renderAdmin('/admin')
    expect((await screen.findByTestId('overview-mix-empty')).textContent).toContain('Nothing is published')

    mockGapFetch({ overview: overviewFixture })
    renderAdmin('/admin/overview')
    await screen.findByTestId('overview-mix-card')
    expect(screen.getByTestId('overview-mix-missing').textContent).toContain('Not reported by this server')
  })
})

describe('annotation review (ANN-07)', () => {
  it('lists the article\'s notes with surface, kind and note, and keeps suppressed ones visible', async () => {
    mockGapFetch()
    renderAdmin('/admin/articles/art_1')
    const row = await screen.findByTestId('annotation-row-ann_1')
    expect(row.textContent).toContain('Example Lab')
    expect(row.textContent).toContain('contested')
    expect(row.textContent).toContain('The annotator guessed at this one.')
    expect(row.textContent).toContain('summary:c0')
    const suppressed = screen.getByTestId('annotation-row-ann_2')
    expect(suppressed.textContent).toContain('suppressed')
    expect(within(suppressed).queryByTestId('suppress-annotation-ann_2-submit')).toBeNull()
  })

  it('suppresses one note with a reason, and blocks the write without one', async () => {
    const fn = mockGapFetch()
    renderAdmin('/admin/articles/art_1')
    await screen.findByTestId('annotation-row-ann_1')

    await userEvent.click(screen.getByTestId('suppress-annotation-ann_1-submit'))
    expect(within(screen.getByTestId('suppress-annotation-ann_1')).getByRole('alert').textContent)
      .toContain('A reason is required')
    expect(callsTo(fn, 'POST', '/api/admin/annotations/ann_1/suppress').length).toBe(0)

    await userEvent.type(screen.getByTestId('suppress-annotation-ann_1-reason'), 'wrong entity')
    await userEvent.click(screen.getByTestId('suppress-annotation-ann_1-submit'))
    await waitFor(() =>
      expect(sentBody(fn, '/api/admin/annotations/ann_1/suppress')).toEqual({ reason: 'wrong entity' }),
    )
    const init = fn.mock.calls.find(([input]) => String(input) === '/api/admin/annotations/ann_1/suppress')?.[1]
    expect((init!.headers as Record<string, string>)['x-csrf']).toBe('1')
    expect(init!.credentials).toBe('same-origin')
    // the list is refetched after the write, so the table shows the new state
    await waitFor(() =>
      expect(fn.mock.calls.filter(([input]) => String(input) === '/api/admin/articles/art_1/annotations').length)
        .toBeGreaterThan(1),
    )
  }, 15000)

  it('says when this server has no annotation routes', async () => {
    mockGapFetch({ annotationsStatus: 404 })
    renderAdmin('/admin/articles/art_1')
    await screen.findByTestId('annotations-section')
    expect(screen.getByTestId('annotations-unavailable').textContent).toContain('unavailable on this server')
  })
})

describe('rights basis options (ADR 0005)', () => {
  it('offers owner_accepted as a rights basis, showing the current one', async () => {
    mockGapFetch()
    renderAdmin('/admin/sources/src_lab')
    await screen.findByTestId('rights-form')
    const basis = screen.getByTestId('rights-basis') as HTMLSelectElement
    const options = Array.from(basis.options).map((o) => o.value)
    expect(options).toContain('owner_accepted')
    expect(options).toEqual(['unknown', 'public_feed_summary', 'owned_fixture', 'owner_accepted'])
    // the current ceiling of this source is shown where the form is labelled
    expect(screen.getByTestId('rights-form').textContent).toContain('currently full')
  })
})

describe('rights mode options (D-038)', () => {
  it('offers exactly link_only and full on the source rights form', async () => {
    mockGapFetch()
    renderAdmin('/admin/sources/src_lab')
    await screen.findByTestId('rights-form')
    const mode = screen.getByTestId('rights-mode') as HTMLSelectElement
    expect(Array.from(mode.options).map((o) => o.value)).toEqual(['link_only', 'full'])
    // the source's own ceiling is still what it was
    expect(mode.value).toBe('full')
  })

  it('offers them on the new-source form too, defaulting to the safe link_only', async () => {
    mockGapFetch()
    renderAdmin('/admin/sources')
    await screen.findByTestId('sources-table')
    await userEvent.click(screen.getByTestId('add-source-toggle'))
    await screen.findByTestId('add-source-form')
    const mode = screen.getByTestId('as-rights') as HTMLSelectElement
    expect(Array.from(mode.options).map((o) => o.value)).toEqual(['link_only', 'full'])
    expect(mode.value).toBe('link_only')
  })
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

// ── backlog alarm (owner, 2026-12-01: ~150 screened stories waited a day and nobody noticed) ──

const healthBase = {
  ok: true, db: true, last_poll_at: null, last_trend_at: null, last_published_at: null,
  publishing_stalled: false, backlogged: false, backlog_jobs: 0, queue: {},
}

/** Serve the overview (with a 12 h old queued job) plus a chosen /api/health body. */
function mockHealthFetch(health: unknown, opts: { healthStatus?: number } = {}) {
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url === '/api/health') {
      return opts.healthStatus && opts.healthStatus !== 200
        ? json(opts.healthStatus, { error: { code: 'unavailable', message: 'no health' } })
        : json(200, health)
    }
    if (url === '/api/admin/overview') {
      return json(200, { ...overviewFixture, queue: { by_state: { queued: 42 }, oldest_queued_s: 12 * 3600 } })
    }
    return json(404, { error: { code: 'not_found', message: 'not found' } })
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

describe('backlog alarm (ADM-02 / pipeline_backlogged)', () => {
  it('warns at the top of the overview when health says the queue is backlogged', async () => {
    mockHealthFetch({ ...healthBase, backlogged: true, backlog_jobs: 42 })
    renderAdmin('/admin')
    const banner = await screen.findByTestId('overview-backlog')
    expect(banner.textContent).toContain("Backlog: 42 pipeline jobs waiting")
    expect(banner.textContent).toContain('oldest queued job 12h 0m')
    expect(banner.textContent).toContain("Check the reviewer's concurrency and the per-source cap.")
  })

  it('stays quiet when health reports no backlog', async () => {
    const fn = mockHealthFetch(healthBase)
    renderAdmin('/admin')
    await screen.findByTestId('overview-lag-card')
    await waitFor(() => expect(callsTo(fn, 'GET', '/api/health').length).toBe(1))
    expect(screen.queryByTestId('overview-backlog')).toBeNull()
  })

  it('stays quiet and still renders when the server has no /api/health', async () => {
    const fn = mockHealthFetch(null, { healthStatus: 404 })
    renderAdmin('/admin')
    await screen.findByTestId('overview-lag-card')
    await waitFor(() => expect(callsTo(fn, 'GET', '/api/health').length).toBe(1))
    expect(screen.queryByTestId('overview-backlog')).toBeNull()
  })
})
