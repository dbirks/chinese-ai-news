// Admin overview (ADM-02): queue + budget + source health + article counts + trends/corrections +
// dead jobs with retry. Reads GET /api/admin/overview, plus public /api/health for the backlog alarm.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { fetchHealth, type PublicHealth } from './api'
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
  /** NFR-04: measured discovery → first publication, added alongside this screen. */
  lag?: Lag | null
  /** PIPE-08: what the last reconcile sweep found about reviews and spending. */
  pipeline_health?: PipelineHealth | null
  /** ED-06: the shape of what is published right now, descriptive only. */
  content_mix?: ContentMix | null
}

/** PIPE-08: either figure is null when the sweep that ran predates the check. */
interface PipelineHealth {
  measured: boolean
  checked_at: string | null
  stale_reviews?: StaleReviews | null
  spend?: Spend | null
}

interface StaleReviews {
  window_hours?: number
  summaries: number
  translations: number
  total: number
  oldest_age_hours: number | null
}

interface Spend {
  today_tokens: number
  avg_7d_tokens: number
  anomaly: boolean
  rule?: string
}

interface MixSlice {
  key: string
  name: string | null
  count: number
  share: number
}

interface ContentMix {
  total: number
  sections: MixSlice[]
  forms: MixSlice[]
  sources: MixSlice[]
  top_source: MixSlice | null
}

interface Lag {
  window_hours?: number
  p50_minutes: number | null
  p90_minutes: number | null
  n: number
  /** Separate from the pipeline's own delay: how late the feed learned about the piece. */
  source_delay?: { p50_minutes?: number | null; n?: number } | null
}

/** "48 min" / "2 h 05 min" / "—" for an unmeasured figure. */
function minutes(m: number | null | undefined): string {
  if (m === null || m === undefined || !Number.isFinite(m)) return '—'
  const whole = Math.round(m)
  if (whole < 60) return `${whole} min`
  return `${Math.floor(whole / 60)} h ${String(whole % 60).padStart(2, '0')} min`
}

/** "31 h" / "2 d 7 h" / "—" for a queue age measured in hours. */
function hours(h: number | null | undefined): string {
  if (h === null || h === undefined || !Number.isFinite(h)) return '—'
  const whole = Math.round(h)
  if (whole < 48) return `${whole} h`
  return `${Math.floor(whole / 24)} d ${whole % 24} h`
}

/** Share as a whole percentage; an empty mix says so instead of showing 0%. */
function share(pct: number | null | undefined, total: number): string {
  if (!total || pct === null || pct === undefined || !Number.isFinite(pct)) return '—'
  return `${Math.round(pct * 100)}%`
}

/** NFR-04: the publish-within-two-hours target, in minutes. */
const TARGET_MINUTES = 120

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

/** Public /api/health, loaded once alongside the overview; null when unreachable or not yet back. */
function useHealth(): PublicHealth | null {
  const [health, setHealth] = useState<PublicHealth | null>(null)
  useEffect(() => {
    const ac = new AbortController()
    let alive = true
    void fetchHealth(ac.signal).then((h) => {
      if (alive) setHealth(h)
    })
    return () => {
      alive = false
      ac.abort()
    }
  }, [])
  return health
}

/**
 * The backlog alarm (owner, 2026-12-01: ~150 screened stories sat waiting a day and nobody
 * noticed). `backlogged`/`backlog_jobs` come from health; the wait shown is the oldest queued job
 * the overview already measures, so it is labelled as that rather than as an enrichment-only age.
 */
function BacklogBanner({ health, oldestQueuedS }: { health: PublicHealth | null; oldestQueuedS: number | null }) {
  if (!health?.backlogged) return null
  const jobs = health.backlog_jobs ?? 0
  return (
    <p className={styles.warnBanner} role="alert" data-testid="overview-backlog">
      {`Backlog: ${jobs} pipeline jobs waiting`}
      {oldestQueuedS === null ? '' : `, oldest queued job ${age(oldestQueuedS)}`}. Check the reviewer&apos;s
      concurrency and the per-source cap.
    </p>
  )
}

export function Overview() {
  const navigate = useNavigate()
  const { data, error, loading, reload } = useAdmin<Overview>('/overview')
  const health = useHealth()

  if (loading && !data) return <p className={styles.notice} data-testid="overview-loading">Loading…</p>
  if (!data) return <Msg error={error ?? 'No data.'} />

  const o = data
  const used = o.budget.tokens_used
  const limit = o.budget.daily_limit
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : null

  return (
    <div>
      <PageTitle>Overview</PageTitle>
      <BacklogBanner health={health} oldestQueuedS={data.queue.oldest_queued_s} />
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

        <section className={styles.card} data-testid="overview-lag-card">
          <h2 className={styles.cardTitle}>Publish lag (24h)</h2>
          <LagCard lag={o.lag} />
        </section>

        <section className={styles.card} data-testid="overview-pipeline-card">
          <h2 className={styles.cardTitle}>Pipeline health</h2>
          <PipelineHealthCard health={o.pipeline_health} />
        </section>

        <section className={styles.card} data-testid="overview-mix-card">
          <h2 className={styles.cardTitle}>Content mix (published)</h2>
          <ContentMixCard mix={o.content_mix} />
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

/**
 * NFR-04 freshness: how long discovery → first publication took over the last
 * day, against the two-hour target. Honest about not measuring: a server that
 * doesn't report lag says so, and an empty day is stated as empty rather than
 * shown as a zero-minute lag.
 */
function LagCard({ lag }: { lag: Lag | null | undefined }) {
  if (!lag) {
    return <p className={styles.muted} data-testid="overview-lag-missing">Not reported by this server.</p>
  }
  const n = lag.n ?? 0
  const p50 = lag.p50_minutes
  const p90 = lag.p90_minutes
  const delay = lag.source_delay ?? null
  const verdict = lagVerdict(p50, p90)
  return (
    <>
      {kv([
        ['p50 found → published', minutes(p50)],
        ['p90', minutes(p90)],
        ['published in window', n],
        ['source delay p50', minutes(delay?.p50_minutes)],
        ['items with a source delay', delay?.n ?? 0],
      ])}
      <p style={{ marginTop: 'var(--s2)' }} data-testid="overview-lag-note">
        {n === 0 ? (
          <span className={styles.muted}>Nothing was published in this window.</span>
        ) : (
          <Badge tone={verdict.tone}>{verdict.text}</Badge>
        )}
      </p>
      <p className={styles.muted} style={{ fontSize: 12, marginTop: 'var(--s1)' }}>
        Over the last {lag.window_hours ?? 24} hours. Target: publish eligible items within 2 hours
        of discovery. Source delay is the authors&apos; side: how long the original took to appear
        in a feed we could see.
      </p>
    </>
  )
}

/**
 * PIPE-08: the two things the nightly reconcile sweep checks that the queue cannot show —
 * artefacts nobody has reviewed in over a day, and today's token spend against its own week.
 * A server that has never run the sweep says so; a sweep from before a check existed says so per
 * figure. Neither is drawn as a zero, because a zero would read as "checked and clean".
 */
function PipelineHealthCard({ health }: { health: PipelineHealth | null | undefined }) {
  if (!health || !health.measured) {
    return <p className={styles.muted} data-testid="overview-pipeline-missing">Not measured yet — the reconcile sweep has not run on this server.</p>
  }
  const stale = health.stale_reviews ?? null
  const spend = health.spend ?? null
  return (
    <>
      {stale ? kv([
        [`reviews over ${stale.window_hours ?? 24} h`, stale.total],
        ['stalled summaries', stale.summaries],
        ['stalled translations', stale.translations],
        ['oldest wait', hours(stale.oldest_age_hours)],
      ]) : <p className={styles.muted} data-testid="overview-stale-missing">Stale reviews not reported by this sweep.</p>}
      {spend ? kv([
        ['tokens today', spend.today_tokens.toLocaleString()],
        ['7-day average', spend.avg_7d_tokens.toLocaleString()],
      ]) : <p className={styles.muted} data-testid="overview-spend-missing">Spend not reported by this sweep.</p>}
      <p style={{ marginTop: 'var(--s2)' }} data-testid="overview-spend-note">
        {spend === null ? null : spend.anomaly
          ? <Badge tone="bad">spend anomaly</Badge>
          : <Badge tone="ok">spend normal</Badge>}
      </p>
      <p className={styles.muted} style={{ fontSize: 12, marginTop: 'var(--s1)' }}>
        From the last reconcile sweep ({fmt(health.checked_at)}). Anomaly rule:{' '}
        {spend?.rule ?? 'not reported'}.
      </p>
    </>
  )
}

/**
 * ED-06: how the published set is distributed. Reported as counts and shares only — there is no
 * target here, and nothing on this screen moves an article between sections.
 */
function ContentMixCard({ mix }: { mix: ContentMix | null | undefined }) {
  if (!mix) {
    return <p className={styles.muted} data-testid="overview-mix-missing">Not reported by this server.</p>
  }
  if (mix.total === 0) {
    return <p className={styles.muted} data-testid="overview-mix-empty">Nothing is published right now.</p>
  }
  return (
    <>
      {kv([
        ['published stories', mix.total],
        ['sections', mix.sections.length],
        ['sources', mix.sources.length],
      ])}
      <MixList label="by section" testid="mix-sections" rows={mix.sections} total={mix.total} />
      <MixList label="by top form" testid="mix-forms" rows={mix.forms} total={mix.total} />
      <p className={styles.muted} style={{ fontSize: 12, marginTop: 'var(--s1)' }} data-testid="mix-concentration">
        {mix.top_source
          ? <>
            Largest source: {mix.top_source.name ?? mix.top_source.key} —{' '}
            {mix.top_source.count} of {mix.total} ({share(mix.top_source.share, mix.total)})
          </>
          : 'No source attribution.'}
      </p>
      <p className={styles.muted} style={{ fontSize: 12 }}>
        Descriptive only: no quotas, no targets, nothing here changes what is published.
      </p>
    </>
  )
}

function MixList({ label, testid, rows, total }: { label: string; testid: string; rows: MixSlice[]; total: number }) {
  return (
    <div data-testid={testid}>
      <p className={styles.label}>{label}</p>
      {rows.length === 0 ? <p className={styles.muted}>none</p> : rows.map((r) => (
        <div className={styles.kv} key={r.key}>
          <span className={styles.kvK}><Mono>{r.key}</Mono></span>
          <span className={styles.kvV}>{r.count} · {share(r.share, total)}</span>
        </div>
      ))}
    </div>
  )
}

/**
 * The two-hour target is about individual items, so a good median with a bad tail
 * is not a pass: p50 over the bar fails outright, p90 over it says how many missed.
 */
function lagVerdict(p50: number | null, p90: number | null): { tone: 'ok' | 'warn' | 'bad'; text: string } {
  if (p50 === null) return { tone: 'warn', text: 'not measured' }
  if (p50 > TARGET_MINUTES) return { tone: 'bad', text: 'over the 2 h target' }
  if (p90 !== null && p90 > TARGET_MINUTES) return { tone: 'warn', text: 'median inside 2 h, but the tail misses it' }
  return { tone: 'ok', text: 'within the 2 h target' }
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
