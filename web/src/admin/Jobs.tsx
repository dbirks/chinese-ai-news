// Jobs (ADM-02/05): filter by state/kind, show error_class/last_error, retry/cancel (reason-gated).
import { useMemo, useState } from 'react'
import { adminFetch, errorMessage } from './api'
import { useAdmin, PageTitle, Msg, Mono, Badge, ReasonForm, fmt } from './adminShared'
import styles from './admin.module.css'

interface Job { id: number; kind: string; state: string; priority: number; attempts: number; max_attempts: number; resource: string | null; last_error: string | null; error_class: string | null; created_at: string; updated_at: string }
interface JobsResp { jobs: Job[]; stats: { by_state: Record<string, number> }; count: number }

const STATES = ['', 'queued', 'running', 'succeeded', 'failed', 'dead', 'cancelled', 'paused']

export function Jobs() {
  const [state, setState] = useState('')
  const [kind, setKind] = useState('')
  const path = useMemo(() => {
    const p = new URLSearchParams({ limit: '100' })
    if (state) p.set('state', state)
    if (kind.trim()) p.set('kind', kind.trim())
    return `/jobs?${p.toString()}`
  }, [state, kind])
  const { data, error, loading, reload } = useAdmin<JobsResp>(path)
  const jobs = data?.jobs ?? []

  return (
    <div>
      <PageTitle>Jobs</PageTitle>
      <Msg error={error} />
      {data ? (
        <p className={styles.muted}>
          {Object.entries(data.stats.by_state).map(([k, v]) => <span key={k}><Mono>{k}</Mono>: {v} </span>)}
        </p>
      ) : null}

      <div className={styles.toolbar}>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="jobs-state">State</label>
          <select id="jobs-state" data-testid="job-state" className={styles.select} value={state} onChange={(e) => setState(e.target.value)}>
            {STATES.map((s) => <option key={s || 'any'} value={s}>{s || 'any'}</option>)}
          </select>
        </div>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="jobs-kind">Kind</label>
          <input id="jobs-kind" data-testid="job-kind" className={styles.input} value={kind} onChange={(e) => setKind(e.target.value)} placeholder="e.g. summarize" />
        </div>
      </div>

      {loading && jobs.length === 0 ? <p className={styles.notice}>Loading…</p> : null}
      <div className={styles.tableWrap}>
        <table className={styles.table} data-testid="jobs-table">
          <thead><tr><th>id</th><th>kind</th><th>state</th><th>attempt</th><th>error</th><th>updated</th><th>actions</th></tr></thead>
          <tbody>
            {jobs.map((j) => (
              <tr key={j.id} data-testid={`job-row-${j.id}`}>
                <td><Mono>#{j.id}</Mono></td>
                <td><Mono>{j.kind}</Mono></td>
                <td><Badge tone={j.state === 'succeeded' ? 'ok' : j.state === 'dead' || j.state === 'failed' ? 'bad' : j.state === 'running' ? 'warn' : undefined}>{j.state}</Badge></td>
                <td className={styles.mono}>{j.attempts}/{j.max_attempts}</td>
                <td className={styles.ellipsis}>
                  {j.error_class ? <Mono>{j.error_class}</Mono> : null}
                  {j.last_error ? <div className={styles.muted}>{j.last_error}</div> : null}
                </td>
                <td><Mono>{fmt(j.updated_at)}</Mono></td>
                <td className={styles.rowActions}><JobActions job={j} onDone={reload} /></td>
              </tr>
            ))}
            {jobs.length === 0 && !loading ? <tr><td colSpan={7} className={styles.muted}>No jobs match.</td></tr> : null}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function JobActions({ job, onDone }: { job: Job; onDone: () => void }) {
  const canRetry = job.state === 'dead' || job.state === 'failed'
  const canCancel = job.state === 'queued' || job.state === 'running'
  const [msg, setMsg] = useState<string | null>(null)
  const quickCancel = async () => {
    setMsg(null)
    try {
      await adminFetch(`/jobs/${job.id}/cancel`, { method: 'POST', body: { reason: 'cancelled from jobs view' } })
      setMsg('cancelled')
      onDone()
    } catch (err) {
      setMsg(errorMessage(err))
    }
  }
  return (
    <>
      {canRetry ? <ReasonForm testid={`retry-${job.id}`} label="Retry" path={`/jobs/${job.id}/retry`} submitLabel="Retry" onDone={onDone} /> : null}
      {canCancel ? <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => void quickCancel()} data-testid={`cancel-${job.id}`}>Cancel</button> : null}
      {msg ? <span className={styles.muted}>{msg}</span> : null}
    </>
  )
}
