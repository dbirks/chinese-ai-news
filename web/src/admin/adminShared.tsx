// Shared admin primitives: the data hook, form fields, the reason-gated write form, badges and
// mono/format helpers. Imported by every screen. Contract: server/src/cain/api/admin.py — every
// non-GET carries a reason (AC-25/26) and the X-CSRF header (added by adminFetch).
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { AdminError, adminFetch, errorMessage, trimmed } from './api'
import styles from './admin.module.css'

// ── data hook ───────────────────────────────────────────────────────────────

export interface AdminData<T> {
  data: T | null
  error: string | null
  loading: boolean
  reload: () => void
}

/** GET a `/api/admin` path on mount (and on `path` change). A 401 redirects via adminFetch. */
export function useAdmin<T>(path: string | null): AdminData<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(path !== null)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    if (path === null) return
    let cancelled = false
    setLoading(true)
    setError(null)
    adminFetch<T>(path)
      .then((d) => {
        if (!cancelled) setData(d)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        if (err instanceof AdminError && err.status === 401) return // login redirect already fired
        setError(errorMessage(err))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [path, tick])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data, error, loading, reload }
}

// ── presentational bits ─────────────────────────────────────────────────────

export function Msg({ error, ok }: { error: string | null; ok?: string | null }) {
  return (
    <>
      {error ? <p className={styles.error} data-testid="form-error" role="alert">{error}</p> : null}
      {ok ? <p className={styles.ok} data-testid="form-ok">{ok}</p> : null}
    </>
  )
}

export function PageTitle({ children }: { children: ReactNode }) {
  return <h1 className={styles.pageH1}>{children}</h1>
}

export function Mono({ children }: { children: ReactNode }) {
  return <span className={styles.mono}>{children || children === 0 ? children : '—'}</span>
}

function pad(n: number): string {
  return n < 10 ? `0${n}` : String(n)
}
/** Compact UTC stamp for admin tables (raw string when unparseable). */
export function fmt(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}Z`
}

export function Badge({ tone, children }: { tone?: 'ok' | 'warn' | 'bad'; children: ReactNode }) {
  const cls = tone === 'ok' ? `${styles.badge} ${styles.okBadge}`
    : tone === 'warn' ? `${styles.badge} ${styles.warnBadge}`
      : tone === 'bad' ? `${styles.badge} ${styles.badBadge}`
        : styles.badge
  return <span className={cls}>{children}</span>
}

export function Collapsible({ summary, children, defaultOpen = false }: { summary: string; children: ReactNode; defaultOpen?: boolean }) {
  return (
    <details open={defaultOpen}>
      <summary className={styles.summary}>{summary}</summary>
      <div className={styles.plain}>{children}</div>
    </details>
  )
}

// ── form fields ─────────────────────────────────────────────────────────────

type InputEv = React.ChangeEvent<HTMLInputElement>
type SelectEv = React.ChangeEvent<HTMLSelectElement>

export function Field({ id, label, value, onChange, type = 'text' }: {
  id: string; label: string; value: string; onChange: (e: InputEv) => void; type?: string
}) {
  return (
    <div className={styles.field}>
      <label className={styles.label} htmlFor={id}>{label}</label>
      <input id={id} data-testid={id} className={styles.input} type={type} value={value} onChange={onChange} />
    </div>
  )
}

export function SelectField({ id, label, value, onChange, options }: {
  id: string; label: string; value: string; onChange: (e: SelectEv) => void; options: string[]
}) {
  return (
    <div className={styles.field}>
      <label className={styles.label} htmlFor={id}>{label}</label>
      <select id={id} data-testid={id} className={styles.select} value={value} onChange={onChange}>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </div>
  )
}

// ── the reason-gated write form (AC-25/26) ──────────────────────────────────

export interface ReasonFormProps {
  /** Stable id used for data-testid on the submit button, reason field and status line. */
  testid: string
  label: string
  path: string
  /** Merge extra body fields with the trimmed reason (which is always sent). */
  buildBody?: (reason: string) => Record<string, unknown>
  fields?: ReactNode
  method?: 'POST' | 'PATCH' | 'PUT'
  danger?: boolean
  submitLabel?: string
  onDone?: (result: unknown) => void
}

export function ReasonForm({ testid, label, path, buildBody, fields, method = 'POST', danger, submitLabel, onDone }: ReasonFormProps) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const submit = useCallback(async () => {
    const r = trimmed(reason)
    if (!r) {
      setError('A reason is required.') // client-side gate: block the request entirely
      setOk(null)
      return
    }
    setBusy(true)
    setError(null)
    setOk(null)
    try {
      const body = { ...(buildBody ? buildBody(r) : {}), reason: r }
      const result = await adminFetch(path, { method, body })
      setOk('Done.')
      setReason('')
      onDone?.(result)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }, [reason, path, method, buildBody, onDone])

  return (
    <form className={styles.form} onSubmit={(e) => { e.preventDefault(); void submit() }} data-testid={testid}>
      <div className={styles.label}>{label}</div>
      {fields}
      <div className={styles.field}>
        <label className={styles.label} htmlFor={`${testid}-reason`}>Reason (required)</label>
        <textarea
          id={`${testid}-reason`}
          data-testid={`${testid}-reason`}
          className={styles.textarea}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </div>
      <div data-testid={`${testid}-error`}>{error ? <p className={styles.error} role="alert">{error}</p> : null}</div>
      <div data-testid={`${testid}-ok`}>{ok ? <p className={styles.ok}>{ok}</p> : null}</div>
      <button type="submit" className={danger ? `${styles.btn} ${styles.btnDanger}` : `${styles.btn} ${styles.btnPrimary}`} disabled={busy} data-testid={`${testid}-submit`}>
        {busy ? 'Working…' : submitLabel ?? label}
      </button>
    </form>
  )
}

export { errorMessage, trimmed, adminFetch }
