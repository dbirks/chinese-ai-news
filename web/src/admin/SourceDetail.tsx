// Source detail (ADM-04): fields, recent polls and the rights change form (RIGHTS-03/04).
import { Link, useParams } from 'react-router'
import { useState } from 'react'
import { useAdmin, PageTitle, Msg, Mono, Badge, ReasonForm, SelectField, fmt } from './adminShared'
import styles from './admin.module.css'

interface Poll { id: string; started_at: string; finished_at: string | null; outcome: string; http_status: number | null; discovered: number; new_items: number }
interface Source {
  id: string; name: string; name_zh: string | null; homepage: string; adapter: string; source_type: string
  section_hint: string | null; rights_mode: string; rights_basis: string; enabled: boolean
  poll_interval_s: number; priority: number; max_excerpt_chars: number; allow_model_processing: boolean
  last_attempt_at: string | null; last_success_at: string | null; consecutive_errors: number; last_error: string | null
  next_due_at: string | null; backoff_until: string | null; adapter_config: Record<string, unknown>
  recent_polls?: Poll[]
}
type ListResp = { sources: Source[]; count: number }

// D-038: a source is either off (`link_only`, nothing published) or on at full translation rights.
const RIGHTS = ['link_only', 'full']
// ADR 0005: `owner_accepted` records that the owner reviewed this source's terms and accepted full
// translation for it, so it is a real basis an editor must be able to record.
const BASIS = ['unknown', 'public_feed_summary', 'owned_fixture', 'owner_accepted']

export function SourceDetail() {
  const { id = '' } = useParams()
  // There is no GET /sources/{id}; the list endpoint already carries each source's recent polls.
  const { data, error, loading, reload } = useAdmin<ListResp>('/sources')

  if (loading && !data) return <p className={styles.notice}>Loading…</p>
  const s = data?.sources.find((row) => row.id === id)
  if (!s) return (<div><PageTitle>Source {id}</PageTitle><Msg error={error ?? 'Source not found.'} /><Link to="/admin/sources">Back to sources</Link></div>)

  return (
    <div>
      <PageTitle>Source: {s.name}</PageTitle>
      <Msg error={error} />
      <p className={styles.muted}><Link to="/admin/sources">← All sources</Link></p>

      <section className={styles.section}>
        <h2 className={styles.sectionH2}>Fields</h2>
        <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: 'var(--s1) var(--s4)', margin: 0 }}>
          <dt className={styles.kvK}>id</dt><dd className={styles.mono}>{s.id}</dd>
          <dt className={styles.kvK}>name_zh</dt><dd style={{ margin: 0 }}>{s.name_zh ?? '—'}</dd>
          <dt className={styles.kvK}>homepage</dt><dd style={{ margin: 0 }} className={styles.mono}>{s.homepage}</dd>
          <dt className={styles.kvK}>adapter</dt><dd className={styles.mono} style={{ margin: 0 }}>{s.adapter}</dd>
          <dt className={styles.kvK}>source_type</dt><dd className={styles.mono} style={{ margin: 0 }}>{s.source_type}</dd>
          <dt className={styles.kvK}>section_hint</dt><dd className={styles.mono} style={{ margin: 0 }}>{s.section_hint ?? '—'}</dd>
          <dt className={styles.kvK}>enabled</dt><dd style={{ margin: 0 }}>{s.enabled ? <Badge tone="ok">on</Badge> : <Badge>off</Badge>}</dd>
          <dt className={styles.kvK}>rights</dt><dd style={{ margin: 0 }}><Badge tone="warn">{s.rights_mode}</Badge> <span className={styles.muted}>({s.rights_basis})</span></dd>
          <dt className={styles.kvK}>poll interval</dt><dd className={styles.mono} style={{ margin: 0 }}>{s.poll_interval_s}s</dd>
          <dt className={styles.kvK}>priority</dt><dd className={styles.mono} style={{ margin: 0 }}>{s.priority}</dd>
          <dt className={styles.kvK}>max excerpt chars</dt><dd className={styles.mono} style={{ margin: 0 }}>{s.max_excerpt_chars}</dd>
          <dt className={styles.kvK}>model processing</dt><dd className={styles.mono} style={{ margin: 0 }}>{s.allow_model_processing ? 'allowed' : 'denied'}</dd>
          <dt className={styles.kvK}>last attempt / success</dt><dd className={styles.mono} style={{ margin: 0 }}>{fmt(s.last_attempt_at)} / {fmt(s.last_success_at)}</dd>
          <dt className={styles.kvK}>consecutive errors</dt><dd style={{ margin: 0 }}>{s.consecutive_errors > 0 ? <Badge tone="bad">{s.consecutive_errors}</Badge> : 0}</dd>
          <dt className={styles.kvK}>next due</dt><dd className={styles.mono} style={{ margin: 0 }}>{fmt(s.next_due_at)}</dd>
          <dt className={styles.kvK}>backoff until</dt><dd className={styles.mono} style={{ margin: 0 }}>{fmt(s.backoff_until)}</dd>
          <dt className={styles.kvK}>adapter_config</dt><dd className={styles.mono} style={{ margin: 0, whiteSpace: 'pre-wrap' }}>{JSON.stringify(s.adapter_config ?? {}, null, 1)}</dd>
        </dl>
      </section>

      {s.last_error ? <p className={styles.error}>Last error: {s.last_error}</p> : null}

      <RightsForm sourceId={s.id} current={s.rights_mode} onDone={reload} />

      <section className={styles.section}>
        <h2 className={styles.sectionH2}>Recent polls</h2>
        {(s.recent_polls ?? []).length === 0 ? <p className={styles.muted}>No polls recorded.</p> : (
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead><tr><th>started</th><th>finished</th><th>outcome</th><th>http</th><th>discovered</th><th>new</th></tr></thead>
              <tbody>
                {s.recent_polls!.map((p) => (
                  <tr key={p.id}>
                    <td><Mono>{fmt(p.started_at)}</Mono></td>
                    <td><Mono>{fmt(p.finished_at)}</Mono></td>
                    <td><Badge tone={p.outcome === 'ok' || p.outcome === 'not_modified' ? 'ok' : 'bad'}>{p.outcome}</Badge></td>
                    <td><Mono>{p.http_status ?? '—'}</Mono></td>
                    <td>{p.discovered}</td>
                    <td>{p.new_items}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

function RightsForm({ sourceId, current, onDone }: { sourceId: string; current: string; onDone: () => void }) {
  const [mode, setMode] = useState(current)
  const [basis, setBasis] = useState('unknown')
  return (
    <ReasonForm
      testid="rights-form"
      label={`Change rights ceiling (currently ${current})`}
      path={`/sources/${encodeURIComponent(sourceId)}/rights`}
      submitLabel="Apply rights change"
      danger
      buildBody={() => ({ rights_mode: mode, rights_basis: basis })}
      onDone={onDone}
      fields={
        <div className={styles.grid2}>
          <SelectField id="rights-mode" label="rights_mode" value={mode} onChange={(e) => setMode(e.target.value)} options={RIGHTS} />
          <SelectField id="rights-basis" label="rights_basis" value={basis} onChange={(e) => setBasis(e.target.value)} options={BASIS} />
        </div>
      }
    />
  )
}
