// Corrections (ADM-06): list by status, resolve with a status + resolution (and optional public note).
// Note: the server treats `resolution` as the reason (ResolveBody has no separate reason field).
import { useMemo, useState } from 'react'
import { adminFetch, errorMessage, trimmed } from './api'
import { useAdmin, PageTitle, Msg, Mono, Badge, SelectField, Field, fmt } from './adminShared'
import styles from './admin.module.css'

interface Correction { id: string; target_type: string; target_id: string; category: string; message: string; status: string; resolution: string | null; public_note: string | null; created_at: string; resolved_at: string | null }
interface ListResp { items: Correction[]; next_cursor: string | null; count: number }

const STATUSES = ['', 'open', 'accepted', 'rejected', 'fixed']

export function Corrections() {
  const [status, setStatus] = useState('')
  const path = useMemo(() => `/corrections?${new URLSearchParams(status ? { status, limit: '100' } : { limit: '100' }).toString()}`, [status])
  const { data, error, loading, reload } = useAdmin<ListResp>(path)
  const rows = data?.items ?? []

  return (
    <div>
      <PageTitle>Corrections</PageTitle>
      <Msg error={error} />
      <div className={styles.toolbar}>
        <SelectField id="corr-status" label="status" value={status} onChange={(e) => setStatus(e.target.value)} options={STATUSES} />
      </div>
      {loading && rows.length === 0 ? <p className={styles.notice}>Loading…</p> : null}
      <div className={styles.tableWrap}>
        <table className={styles.table} data-testid="corrections-table">
          <thead><tr><th>created</th><th>target</th><th>category</th><th>message</th><th>status</th><th>resolve</th></tr></thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id} data-testid={`correction-row-${c.id}`}>
                <td><Mono>{fmt(c.created_at)}</Mono></td>
                <td className={styles.mono}>{c.target_type}:{c.target_id}</td>
                <td><Mono>{c.category}</Mono></td>
                <td className={styles.plain} style={{ maxWidth: 360 }}>{c.message}</td>
                <td><Badge tone={c.status === 'open' ? 'warn' : c.status === 'fixed' ? 'ok' : undefined}>{c.status}</Badge>{c.resolution ? <div className={styles.muted}>→ {c.resolution}</div> : null}</td>
                <td>{c.status === 'open' ? <ResolveForm correction={c} onDone={reload} /> : <span className={styles.muted}>resolved</span>}</td>
              </tr>
            ))}
            {rows.length === 0 && !loading ? <tr><td colSpan={6} className={styles.muted}>No corrections.</td></tr> : null}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function ResolveForm({ correction, onDone }: { correction: Correction; onDone: () => void }) {
  const [status, setResolveStatus] = useState('fixed')
  const [resolution, setResolution] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const submit = async () => {
    setError(null); setOk(null)
    if (!trimmed(resolution)) { setError('A resolution (reason) is required.'); return } // client gate
    setBusy(true)
    try {
      await adminFetch(`/corrections/${encodeURIComponent(correction.id)}/resolve`, {
        method: 'POST',
        body: { status, resolution: resolution.trim(), ...(note.trim() ? { public_note: note.trim() } : {}) },
      })
      setOk('Resolved.')
      onDone()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className={styles.form} style={{ maxWidth: 420 }} onSubmit={(e) => { e.preventDefault(); void submit() }} data-testid={`resolve-${correction.id}`}>
      <SelectField id={`resolve-status-${correction.id}`} label="status" value={status} onChange={(e) => setResolveStatus(e.target.value)} options={['accepted', 'rejected', 'fixed']} />
      <div className={styles.field}>
        <label className={styles.label} htmlFor={`resolve-text-${correction.id}`}>Resolution (required)</label>
        <textarea id={`resolve-text-${correction.id}`} data-testid={`resolve-text-${correction.id}`} className={styles.textarea} value={resolution} onChange={(e) => setResolution(e.target.value)} />
      </div>
      <Field id={`resolve-note-${correction.id}`} label="public note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
      <Msg error={error} ok={ok} />
      <button type="submit" className={`${styles.btn} ${styles.btnPrimary}`} disabled={busy} data-testid={`resolve-submit-${correction.id}`}>{busy ? 'Saving…' : 'Resolve'}</button>
    </form>
  )
}
