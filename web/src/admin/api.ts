// Admin API client (contract: server/src/cain/api/admin.py, docs/ARCHITECTURE.md §8 "Admin").
// All routes sit under /api/admin. Non-login routes need a `cain_admin` session cookie AND, on
// unsafe methods, the `X-CSRF: 1` header (AC-26). Errors come back as {error:{code,message}}.
//
// A 401 (missing/expired session) is handled centrally: adminFetch calls the redirect registered by
// AdminPage (react-router navigate to /admin/login) before throwing, so every screen bounces to the
// login form when the session dies. The login call itself never triggers that redirect (it is the
// login screen's own error path).

const BASE = '/api/admin'

/** Thrown for any non-2xx admin response; carries the HTTP status and the server's {error:{message}}. */
export class AdminError extends Error {
  readonly status: number
  readonly code: string
  readonly body: unknown

  constructor(status: number, body: unknown, message?: string, code?: string) {
    super(message ?? `Admin request failed (${status})`)
    this.name = 'AdminError'
    this.status = status
    this.body = body
    this.code = code ?? 'error'
  }
}

let redirect: ((to: string) => void) | null = null

/** Register the login redirect (AdminPage wires this to react-router's navigate). Returns a clear fn. */
export function setAdminRedirect(fn: (to: string) => void): () => void {
  redirect = fn
  return () => {
    if (redirect === fn) redirect = null
  }
}

export interface AdminFetchOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'
  body?: unknown
  /** Skip the automatic 401 → /admin/login redirect (used by the login screen). */
  noRedirect?: boolean
}

/**
 * Fetch a `/api/admin` route. Sends `credentials: 'same-origin'`, JSON headers, and the X-CSRF: 1
 * header on every non-GET (AC-26). Returns parsed JSON (typed loosely as `any` — this is a dense
 * admin surface, not the public typed client). Non-2xx throws AdminError; a 401 first fires the
 * login redirect unless `noRedirect` is set.
 */
export async function adminFetch<T = any>(path: string, opts: AdminFetchOptions = {}): Promise<T> {
  const method = opts.method ?? 'GET'
  const headers: Record<string, string> = { accept: 'application/json' }
  if (method !== 'GET') headers['content-type'] = 'application/json'
  if (method !== 'GET') headers['x-csrf'] = '1'

  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      credentials: 'same-origin',
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    })
  } catch (err) {
    throw new AdminError(0, null, `Network error: ${String((err as Error)?.message ?? err)}`, 'network')
  }

  const text = await res.text()
  let body: unknown = text
  if (text) {
    try {
      body = JSON.parse(text)
    } catch {
      /* keep raw text when the body is not JSON */
    }
  }

  if (!res.ok) {
    const err = errorFrom(res.status, body)
    if (res.status === 401 && !opts.noRedirect && redirect) redirect('/admin/login')
    throw err
  }
  return body as T
}

function errorFrom(status: number, body: unknown): AdminError {
  let message: string | undefined
  let code: string | undefined
  if (body && typeof body === 'object') {
    const errObj = (body as { error?: unknown }).error
    if (errObj && typeof errObj === 'object') {
      const e = errObj as { code?: unknown; message?: unknown }
      if (typeof e.message === 'string') message = e.message
      if (typeof e.code === 'string') code = e.code
    } else if (typeof errObj === 'string') {
      message = errObj
    }
  }
  return new AdminError(status, body, message, code)
}

// ── public health ──

/**
 * Shape of the public `GET /api/health` (contract: server/src/cain/api/schemas.py `Health`).
 * The admin overview reads it for the queue alarms; all fields other than the two alarm flags
 * are shown elsewhere or ignored.
 */
export interface PublicHealth {
  ok: boolean
  db: boolean
  last_poll_at?: string | null
  last_trend_at?: string | null
  last_published_at?: string | null
  /** Nothing published for [schedule] stall_alert_hours while the queue holds work. */
  publishing_stalled?: boolean
  /** An enrichment job has waited longer than [schedule] backlog_alert_hours (owner, 2026-12-01). */
  backlogged?: boolean
  /** Queued enrichment jobs (the stages between screening and publication). */
  backlog_jobs?: number
  queue?: Record<string, unknown>
}

/**
 * Fetch the public health endpoint (not under `/api/admin`, so plain fetch). Resolves to `null`
 * instead of rejecting: the overview must still render when health is unreachable or an older
 * server has no such route.
 */
export async function fetchHealth(signal?: AbortSignal): Promise<PublicHealth | null> {
  try {
    const res = await fetch('/api/health', { headers: { accept: 'application/json' }, signal })
    if (!res.ok) return null
    const text = await res.text()
    return text ? (JSON.parse(text) as PublicHealth) : null
  } catch {
    return null
  }
}

// ── tiny helpers shared by screens ──

/** Pull a human message out of any thrown value for inline error display. */
export function errorMessage(err: unknown): string {
  if (err instanceof AdminError) return err.message
  if (err instanceof Error) return err.message
  return String(err)
}

/** Require a non-blank reason before any write; returns trimmed reason or null. */
export function trimmed(value: string | null | undefined): string {
  return (value ?? '').trim()
}
