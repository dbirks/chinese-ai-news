// Admin sources list (ADM-04): table + enable/disable/poll-now + the "Add source" form.
// Reads GET /api/admin/sources; writes go through ReasonForm (every write carries a reason).
import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import { adminFetch, errorMessage, trimmed } from './api'
import { useAdmin, PageTitle, Msg, Mono, Badge, ReasonForm, Field, SelectField, fmt } from './adminShared'
import styles from './admin.module.css'

interface Source {
  id: string
  name: string
  adapter: string
  enabled: boolean
  source_type: string
  rights_mode: string
  last_success_at: string | null
  consecutive_errors: number
  next_due_at: string | null
}
interface SourcesResp { sources: Source[]; count: number }

export function Sources() {
  const { data, error, loading, reload } = useAdmin<SourcesResp>('/sources')
  const rows = useMemo(() => data?.sources ?? [], [data])

  return (
    <div>
      <PageTitle>Sources</PageTitle>
      <Msg error={error} />
      {loading && !data ? <p className={styles.notice}>Loading…</p> : null}

      <div className={styles.tableWrap}>
        <table className={styles.table} data-testid="sources-table">
          <thead>
            <tr>
              <th>id</th><th>name</th><th>adapter</th><th>enabled</th>
              <th>last success</th><th>errors</th><th>next due</th><th>rights</th><th>actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id} data-testid={`source-row-${s.id}`}>
                <td><Link to={`/admin/sources/${encodeURIComponent(s.id)}`}><Mono>{s.id}</Mono></Link></td>
                <td className={styles.ellipsis}>{s.name}</td>
                <td><Mono>{s.adapter}</Mono></td>
                <td>{s.enabled ? <Badge tone="ok">on</Badge> : <Badge>off</Badge>}</td>
                <td><Mono>{fmt(s.last_success_at)}</Mono></td>
                <td>{s.consecutive_errors > 0 ? <Badge tone="bad">{s.consecutive_errors}</Badge> : s.consecutive_errors}</td>
                <td><Mono>{fmt(s.next_due_at)}</Mono></td>
                <td><Mono>{s.rights_mode}</Mono></td>
                <td className={styles.rowActions}>
                  <SourceRowActions source={s} onDone={reload} />
                </td>
              </tr>
            ))}
            {rows.length === 0 && !loading ? <tr><td colSpan={9} className={styles.muted}>No sources yet — add one below.</td></tr> : null}
          </tbody>
        </table>
      </div>

      <AddSourceForm onDone={reload} />
    </div>
  )
}

/** Per-row enable/disable/poll actions. Each uses a reason-gated inline form (compact). */
function SourceRowActions({ source, onDone }: { source: Source; onDone: () => void }) {
  const [pollMsg, setPollMsg] = useState<string | null>(null)
  const poll = async () => {
    setPollMsg(null)
    try {
      const r = await adminFetch<{ enqueued: boolean; job_id: number | null }>(`/sources/${encodeURIComponent(source.id)}/poll`, { method: 'POST' })
      setPollMsg(r.enqueued ? `Poll enqueued (job #${r.job_id}).` : 'Already queued.')
      onDone()
    } catch (err) {
      setPollMsg(errorMessage(err))
    }
  }
  const verb = source.enabled ? 'Disable' : 'Enable'
  const togglePath = `/sources/${encodeURIComponent(source.id)}/${source.enabled ? 'disable' : 'enable'}`
  return (
    <>
      <ReasonForm testid={`toggle-${source.id}`} label={verb} path={togglePath} submitLabel={verb} onDone={onDone} />
      <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => void poll()} data-testid={`poll-${source.id}`}>Poll now</button>
      {pollMsg ? <span className={styles.muted}>{pollMsg}</span> : null}
    </>
  )
}

const RIGHTS = ['link_only', 'summary_only', 'excerpt', 'full']
const SOURCE_TYPES = ['independent_blog', 'community', 'journalism', 'lab', 'research', 'aggregator', 'other']
const ADAPTERS = ['rss', 'html_list']

function AddSourceForm({ onDone }: { onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const [f, setF] = useState({
    id: '', name: '', name_zh: '', homepage: '', source_type: 'other', section_hint: '',
    adapter: 'rss', feed_url: '', selectors: '', poll_interval_s: '3600', rights_mode: 'summary_only',
    reason: '',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setF((prev) => ({ ...prev, [k]: e.target.value }))

  const submit = async () => {
    setError(null)
    setOk(null)
    const reason = trimmed(f.reason)
    if (!reason) { setError('A reason is required.'); return }
    if (!trimmed(f.id) || !trimmed(f.name) || !trimmed(f.homepage) || !trimmed(f.adapter)) {
      setError('id, name, homepage and adapter are required.')
      return
    }
    // Build adapter_config: feed_url for rss, or parsed selectors JSON for html_list.
    const config: Record<string, unknown> = {}
    if (f.adapter === 'rss') {
      if (trimmed(f.feed_url)) config.feed_url = trimmed(f.feed_url)
    } else if (trimmed(f.selectors)) {
      try {
        Object.assign(config, JSON.parse(f.selectors))
      } catch {
        setError('Selectors must be a valid JSON object (e.g. {"list_url": "...", "item": "a"}).')
        return
      }
    }
    const body: Record<string, unknown> = {
      reason,
      id: trimmed(f.id),
      name: trimmed(f.name),
      homepage: trimmed(f.homepage),
      adapter: trimmed(f.adapter),
      source_type: f.source_type,
      rights_mode: f.rights_mode,
      adapter_config: config,
      enabled: false,
    }
    if (trimmed(f.name_zh)) body.name_zh = trimmed(f.name_zh)
    if (trimmed(f.section_hint)) body.section_hint = trimmed(f.section_hint)
    const interval = Number(f.poll_interval_s)
    if (Number.isFinite(interval) && interval > 0) body.poll_interval_s = Math.round(interval)

    setBusy(true)
    try {
      await adminFetch('/sources', { method: 'POST', body })
      setOk('Source created (disabled — enable it when ready).')
      onDone()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>
        <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => setOpen((o) => !o)} data-testid="add-source-toggle">
          {open ? 'Hide' : 'Add source'}
        </button>
      </h2>
      {open ? (
        <form className={styles.form} onSubmit={(e) => { e.preventDefault(); void submit() }} data-testid="add-source-form">
          <div className={styles.grid2}>
            <Field id="as-id" label="id (slug)" value={f.id} onChange={set('id')} />
            <Field id="as-name" label="Name" value={f.name} onChange={set('name')} />
            <Field id="as-namezh" label="Name (中文, optional)" value={f.name_zh} onChange={set('name_zh')} />
            <Field id="as-home" label="Homepage (https)" value={f.homepage} onChange={set('homepage')} />
            <SelectField id="as-type" label="source_type" value={f.source_type} onChange={set('source_type')} options={SOURCE_TYPES} />
            <Field id="as-section" label="section_hint (optional)" value={f.section_hint} onChange={set('section_hint')} />
            <SelectField id="as-adapter" label="adapter" value={f.adapter} onChange={set('adapter')} options={ADAPTERS} />
            {f.adapter === 'rss'
              ? <Field id="as-feed" label="feed_url" value={f.feed_url} onChange={set('feed_url')} />
              : null}
            <Field id="as-interval" label="poll interval (s)" value={f.poll_interval_s} onChange={set('poll_interval_s')} />
            <SelectField id="as-rights" label="rights_mode" value={f.rights_mode} onChange={set('rights_mode')} options={RIGHTS} />
          </div>
          {f.adapter === 'html_list' ? (
            <div className={styles.field}>
              <label className={styles.label} htmlFor="as-selectors">Selectors / adapter_config JSON</label>
              <textarea id="as-selectors" data-testid="as-selectors" className={styles.textarea} value={f.selectors} onChange={set('selectors')} placeholder='{"list_url":"https://…","item":".post a"}' />
            </div>
          ) : null}
          <div className={styles.field}>
            <label className={styles.label} htmlFor="as-reason">Reason (required)</label>
            <textarea id="as-reason" data-testid="add-source-reason" className={styles.textarea} value={f.reason} onChange={set('reason')} />
          </div>
          <Msg error={error} ok={ok} />
          <button type="submit" className={`${styles.btn} ${styles.btnPrimary}`} disabled={busy} data-testid="add-source-submit">
            {busy ? 'Creating…' : 'Create source'}
          </button>
        </form>
      ) : null}
    </section>
  )
}

