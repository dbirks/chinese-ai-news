// Admin overview (ADM-02): queue + budget + source health + article counts + trends/corrections +
// dead jobs with retry. Reads GET /api/admin/overview.
import { useNavigate } from 'react-router'
import { useAdmin, PageTitle, Msg, Badge, Mono, ReasonForm, fmt } from './adminShared'
import styles from './admin.module.css'

interface Overview {
  generated_at: string
  queue: { by_state: Record<string, number>; oldest_queued_s: number | null }
  budget: { day: string; tokens_used: number; daily_limit: number; paused: boolean; reason: string }
  sources: { total: number; enabled: number; disabled: number; erroring: number; backing_off: number }
  articles_by_status: Record<string, number>
  last_trend_snapshot: { id: string; calculated_at: string; window_hours: number; status: string } | null
  open_corrections: number
  recent_dead_jobs: { id: number; kind: string; attempts: number; last_error: string | null; error_class: string | null; updated_at: string }[]
}

function age(sec: number | null): string {
  if (sec === null || !Number.isFinite(sec)) return '—'
  const m = Math.floor(sec / 60)
  if (m < 1) return `${Math.floor(sec)}s`
  if (m < 60) return `${m}m`
  return `${Math.floor(m / 60)}h ${m % 60}m`
}

function kv(pairs: [string, React.ReactNode][]) {
  return (
    <>
      {pairs.map(([k, v]) => (
        <div className={styles.kv} key={k}>
          <span className={styles.kvK}>{k}</span>
          <span className={styles.kvV}>{v}</span>
        </div>
      ))}
    </>
  )
}

export function Overview() {
  const navigate = useNavigate()
  const { data, error, loading, reload } = useAdmin<Overview>('/overview')

  if (loading && !data) return <p className={styles.notice} data-testid="overview-loading">Loading…</p>
  if (!data) return <Msg error={error ?? 'No data.'} />

  const o = data
  const used = o.budget.tokens_used
  const limit = o.budget.daily_limit
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : null

  return (
    <div>
      <PageTitle>Overview</PageTitle>
      <Msg error={error} />
      <p className={styles.muted}>Generated <Mono>{fmt(o.generated_at)}</Mono></p>

      <div className={styles.cards}>
        <section className={styles.card}>
          <h2 className={styles.cardTitle}>Queue</h2>
          {kv([
            ['queued', o.queue.by_state.queued ?? 0],
            ['running', o.queue.by_state.running ?? 0],
            ['failed', o.queue.by_state.failed ?? 0],
            ['dead', o.queue.by_state.dead ?? 0],
            ['oldest queued', age(o.queue.oldest_queued_s)],
          ])}
        </section>

        <section className={styles.card}>
          <h2 className={styles.cardTitle}>Budget (today)</h2>
          {kv([
            ['tokens used', used.toLocaleString()],
            ['daily limit', limit > 0 ? limit.toLocaleString() : 'none'],
            ['usage', pct === null ? '—' : `${pct}%`],
          ])}
          <p style={{ marginTop: 'var(--s2)' }}>
            {o.budget.paused
              ? <Badge tone="bad">paused: {o.budget.reason}</Badge>
              : <Badge tone="ok">{o.budget.reason}</Badge>}
          </p>
        </section>

        <section className={styles.card}>
          <h2 className={styles.cardTitle}>Sources</h2>
          {kv([
            ['active / paused', `${o.sources.enabled} / ${o.sources.disabled}`],
            ['erroring', o.sources.erroring],
            ['backing off', o.sources.backing_off],
            ['total', o.sources.total],
          ])}
          <p style={{ marginTop: 'var(--s2)' }}>
            <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => navigate('/admin/sources')} data-testid="overview-sources">
              Manage sources
            </button>
          </p>
        </section>

        <section className={styles.card}>
          <h2 className={styles.cardTitle}>Review & corrections</h2>
          {kv([
            ['review_required', o.articles_by_status.review_required ?? 0],
            ['open corrections', o.open_corrections],
            ['last trend', o.last_trend_snapshot ? fmt(o.last_trend_snapshot.calculated_at) : 'never'],
            ['trend status', o.last_trend_snapshot?.status ?? 'never'],
          ])}
          <p style={{ marginTop: 'var(--s2)' }}>
            <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => navigate('/admin/review')} data-testid="overview-review">
              Review queue
            </button>{' '}
            <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => navigate('/admin/corrections')} data-testid="overview-corrections">
              Corrections
            </button>
          </p>
        </section>
      </div>

      <section className={styles.section}>
        <h2 className={styles.sectionH2}>Articles by status</h2>
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <tbody>
              {Object.entries(o.articles_by_status).sort((a, b) => b[1] - a[1]).map(([status, n]) => (
                <tr key={status}>
                  <td><Mono>{status}</Mono></td>
                  <td style={{ textAlign: 'right' }}>{n}</td>
                </tr>
              ))}
              {Object.keys(o.articles_by_status).length === 0 ? (
                <tr><td className={styles.muted}>No articles yet.</td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      <section className={styles.section}>
        <h2 className={styles.sectionH2}>Recent dead jobs</h2>
        {o.recent_dead_jobs.length === 0 ? <p className={styles.muted}>No dead jobs.</p> : null}
        {o.recent_dead_jobs.map((j) => (
          <div key={j.id} className={styles.section} style={{ marginBottom: 'var(--s3)', background: 'var(--paper-2)' }}>
            <div className={styles.kv}>
              <span>
                job <Mono>#{j.id}</Mono> · <Mono>{j.kind}</Mono> · {j.attempts} attempts
              </span>
              <span className={styles.muted}>{fmt(j.updated_at)}</span>
            </div>
            {j.error_class ? <p className={styles.muted}><Mono>{j.error_class}</Mono></p> : null}
            {j.last_error ? <p className={styles.plain} style={{ fontSize: 12 }}>{j.last_error}</p> : null}
            <RetryJob jobId={j.id} onDone={reload} />
          </div>
        ))}
      </section>
    </div>
  )
}

function RetryJob({ jobId, onDone }: { jobId: number; onDone: () => void }) {
  return (
    <ReasonForm
      testid={`retry-job-${jobId}`}
      label={`Retry job #${jobId}`}
      path={`/jobs/${jobId}/retry`}
      submitLabel="Retry job"
      onDone={onDone}
    />
  )
}
