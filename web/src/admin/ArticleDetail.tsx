// Article detail (ADM-03/05, AC-24/25): the full admin view — revisions/segments, classification +
// score breakdown, summaries and translations with review findings, the side-by-side translation
// with a per-segment correct editor, processing runs and snapshots — plus every reason-gated
// editorial action. Segment text is untrusted: rendered as plain text only, never HTML.
import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'
import { useAdmin, PageTitle, Msg, Mono, Badge, Collapsible, ReasonForm, SelectField, Field, fmt } from './adminShared'
import { AdminError, adminFetch, errorMessage, trimmed } from './api'
import styles from './admin.module.css'

interface Segment { id: string; ordinal: number; kind: string; text: string }
interface Revision { id: string; ordinal: number; rights_mode: string; created_at: string; segments: Segment[] }
interface Finding { severity?: string; explanation?: string; suggestion?: string; segment_ids?: string[]; translation_segment_ids?: string[] }
interface Review { id: string; reviewer_kind: string; reviewer: string; independent: boolean; scope: string; result: string; findings: Finding[]; created_at: string }
interface Summary { id: string; version: number; status: string; title_en: string; input_scope: string; data: Record<string, unknown>; reviews: Review[] }
interface TrnSegment { id: string; source_segment_ids?: string[]; text: string }
interface Translation { id: string; version: number; status: string; scope: string; segments: TrnSegment[]; complete: boolean; warnings: unknown[]; reviews: Review[] }
interface Run { id: string; stage: string; provider: string; requested_model: string; resolved_model: string | null; started_at: string; completed_at: string | null; outcome: string; error_class: string | null; prompt_tokens: number | null; completion_tokens: number | null; cost_estimate_usd: number | null }
interface Snapshot { id: string; mode: string; mode_reason: string | null; published_at: string | null; withdrawn_at: string | null }
interface Classification { id: string; forms: string[]; source_relationship: string | null; section: string | null; topics: string[]; relevant: boolean; spam: boolean; override: Record<string, unknown> | null }
interface Score { id: string; dimensions: Record<string, number | null>; score: number | null; rationale: string | null; policy_version: string }
interface ArticleHead {
  id: string; source_id: string; source_name: string; original_title: string; canonical_url: string
  status: string; status_reason: string | null; published_at: string | null; suppressed: boolean
  pinned_until: string | null; current_snapshot_id: string | null
}
interface Detail {
  article: ArticleHead; revisions: Revision[]; classifications: Classification[]; scores: Score[]
  summaries: Summary[]; translations: Translation[]; runs: Run[]; snapshots: Snapshot[]
}
// ANN-07: GET /api/admin/articles/{id}/annotations
interface Annotation {
  id: string; revision_ordinal: number; artifact_type: string; segment_id: string
  surface: string; kind: string; note: string | null; uncertain: boolean; learning_only: boolean
  valid: boolean
}
interface AnnotationList { article_id: string; items: Annotation[]; count: number; valid_count: number }

const STAGES = ['extract', 'screen', 'summarize', 'review_summary', 'translate', 'review_translation', 'annotate', 'publish']
const SECTIONS = ['', 'models_research', 'voices', 'open_source', 'industry_society']

export function ArticleDetail() {
  const { id = '' } = useParams()
  const { data, error, loading, reload } = useAdmin<Detail>(`/articles/${encodeURIComponent(id)}`)
  // ANN-07 lives behind its own endpoint, so an older server without it only costs this section.
  const anns = useAdmin<AnnotationList>(`/articles/${encodeURIComponent(id)}/annotations`)

  if (loading && !data) return <p className={styles.notice}>Loading…</p>
  if (!data) return (<div><PageTitle>Article {id}</PageTitle><Msg error={error ?? 'Article not found.'} /><Link to="/admin/articles">Back</Link></div>)

  const a = data.article
  return (
    <div>
      <PageTitle>{a.original_title || a.id}</PageTitle>
      <Msg error={error} />
      <p className={styles.muted}><Link to="/admin/articles">← All articles</Link></p>

      <section className={styles.section}>
        <h2 className={styles.sectionH2}>Header</h2>
        <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: 'var(--s1) var(--s4)', margin: 0 }}>
          <dt className={styles.kvK}>id</dt><dd className={styles.mono} style={{ margin: 0 }}>{a.id}</dd>
          <dt className={styles.kvK}>source</dt><dd style={{ margin: 0 }}>{a.source_name} <Mono>({a.source_id})</Mono></dd>
          <dt className={styles.kvK}>url</dt><dd className={styles.mono} style={{ margin: 0, wordBreak: 'break-all' }}>{a.canonical_url}</dd>
          <dt className={styles.kvK}>status</dt><dd style={{ margin: 0 }}><Badge tone={statusTone(a.status)}>{a.status}</Badge> {a.status_reason ? <span className={styles.muted}>{a.status_reason}</span> : null}</dd>
          <dt className={styles.kvK}>published</dt><dd className={styles.mono} style={{ margin: 0 }}>{fmt(a.published_at)}</dd>
          <dt className={styles.kvK}>flags</dt><dd className={styles.mono} style={{ margin: 0 }}>{a.suppressed ? 'suppressed ' : ''}{a.pinned_until ? `pinned→${fmt(a.pinned_until)} ` : ''}{a.current_snapshot_id ? 'published-snapshot' : ''}</dd>
        </dl>
      </section>

      <Revisions revisions={data.revisions} />
      <ClassificationBlock classifications={data.classifications} scores={data.scores} />
      <Summaries summaries={data.summaries} articleId={a.id} onDone={reload} />
      <Annotations anns={anns} />
      {data.translations.map((t) => <TranslationBlock key={t.id} trn={t} revisions={data.revisions} articleId={a.id} onDone={reload} />)}
      <Runs runs={data.runs} />
      <Snapshots snapshots={data.snapshots} articleId={a.id} currentSnapshotId={a.current_snapshot_id} onDone={reload} />
      <Actions articleId={a.id} data={data} onDone={reload} />
    </div>
  )
}

function Revisions({ revisions }: { revisions: Revision[] }) {
  if (revisions.length === 0) return null
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Revisions &amp; segments</h2>
      {revisions.map((r) => (
        <Collapsible key={r.id} summary={`revision #${r.ordinal} · ${r.id} · ${r.rights_mode} · ${r.segments.length} segments`}>
          <ol style={{ paddingLeft: 'var(--s5)' }}>
            {r.segments.map((s) => (
              <li key={s.id} style={{ marginBottom: 'var(--s2)' }}>
                <Mono>{s.id}</Mono> <Badge>{s.kind}</Badge>
                <p className={styles.plain} style={{ margin: 'var(--s1) 0' }}>{s.text}</p>
              </li>
            ))}
            {r.segments.length === 0 ? <li className={styles.muted}>no segments</li> : null}
          </ol>
        </Collapsible>
      ))}
    </section>
  )
}

function ClassificationBlock({ classifications, scores }: { classifications: Classification[]; scores: Score[] }) {
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Classification &amp; scoring</h2>
      {classifications.length === 0 ? <p className={styles.muted}>No classification.</p> : classifications.map((cl) => (
        <div key={cl.id} style={{ marginBottom: 'var(--s3)' }}>
          <div className={styles.rowActions}>
            <span>forms:</span>{cl.forms.map((f) => <Badge key={f}>{f}</Badge>)}
            <span>section:</span><Mono>{cl.section ?? '—'}</Mono>
            <span>rel:</span><Mono>{cl.source_relationship ?? '—'}</Mono>
            {cl.relevant ? <Badge tone="ok">relevant</Badge> : <Badge tone="bad">irrelevant</Badge>}
            {cl.spam ? <Badge tone="bad">spam</Badge> : null}
          </div>
          {cl.override ? <p className={styles.muted}>editor override: {JSON.stringify(cl.override)}</p> : null}
        </div>
      ))}
      {scores.length === 0 ? <p className={styles.muted}>No scores.</p> : scores.map((sc) => (
        <div key={sc.id} style={{ marginBottom: 'var(--s2)' }}>
          <span>score: <Mono>{sc.score === null ? 'insufficient' : sc.score.toFixed(3)}</Mono></span>
          <div className={styles.rowActions} style={{ marginTop: 'var(--s1)' }}>
            {Object.entries(sc.dimensions).map(([dim, val]) => (
              <span key={dim} className={styles.muted}>{dim}=<Mono>{val === null ? '∅' : val}</Mono></span>
            ))}
          </div>
          {sc.rationale ? <p className={styles.plain} style={{ fontSize: 12 }}>{sc.rationale}</p> : null}
        </div>
      ))}
    </section>
  )
}

function Findings({ findings }: { findings: Finding[] }) {
  if (!findings || findings.length === 0) return <span className={styles.muted}>no findings</span>
  return (
    <ul style={{ margin: 0, paddingLeft: 'var(--s4)' }}>
      {findings.map((f, i) => (
        <li key={i} style={{ marginBottom: 'var(--s1)' }}>
          <span className={`${styles.badge} ${(styles as Record<string, string>)[`sev_${f.severity ?? 'info'}`] ?? ''}`}>{f.severity ?? 'info'}</span>{' '}
          <span>{f.explanation ?? ''}</span>
          {f.suggestion ? <span className={styles.muted}> — {f.suggestion}</span> : null}
        </li>
      ))}
    </ul>
  )
}

function Summaries({ summaries, articleId, onDone }: { summaries: Summary[]; articleId: string; onDone: () => void }) {
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Summaries</h2>
      {summaries.length === 0 ? <p className={styles.muted}>No summaries.</p> : summaries.map((s) => (
        <Collapsible key={s.id} summary={`summary v${s.version} · ${s.status} · ${s.input_scope}`} defaultOpen>
          <p className={styles.plain}><strong>{s.title_en}</strong></p>
          <p className={styles.muted} style={{ fontSize: 12 }}>{renderSummaryData(s.data)}</p>
          <h4 className={styles.label}>Review findings</h4>
          {s.reviews.length === 0 ? <p className={styles.muted}>no reviews</p> : s.reviews.map((rv) => (
            <div key={rv.id} style={{ marginBottom: 'var(--s2)' }}>
              <span><Badge tone={rv.result === 'passed' ? 'ok' : rv.result === 'issues' || rv.result === 'failed' ? 'bad' : 'warn'}>{rv.result}</Badge> <Mono>{rv.reviewer_kind}:{rv.reviewer}</Mono> {rv.independent ? '· independent' : '· not independent'}</span>
              <Findings findings={rv.findings} />
            </div>
          ))}
          <ApproveTarget target={{ type: 'summary', id: s.id, label: `summary v${s.version}` }} articleId={articleId} onDone={onDone} />
        </Collapsible>
      ))}
    </section>
  )
}

/**
 * ANN-07: the annotation review surface. Every note the annotator attached, including the ones an
 * editor already suppressed, so the decision stays visible. Suppressing marks the occurrence
 * invalid and republishes the article, which is why the list is refetched after the write.
 */
function Annotations({ anns }: { anns: { data: AnnotationList | null; error: string | null; loading: boolean; reload: () => void } }) {
  const rows = anns.data?.items ?? []
  return (
    <section className={styles.section} data-testid="annotations-section">
      <h2 className={styles.sectionH2}>Annotations &amp; notes</h2>
      {anns.data === null && anns.error ? (
        <p className={styles.muted} data-testid="annotations-unavailable">
          Annotation review is unavailable on this server: {anns.error}
        </p>
      ) : null}
      {rows.length === 0 ? <p className={styles.muted}>{anns.loading ? 'Loading…' : 'No annotations on this article.'}</p> : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead><tr><th>surface</th><th>kind</th><th>on</th><th>note</th><th></th></tr></thead>
            <tbody>
              {rows.map((an) => (
                <tr key={an.id} data-testid={`annotation-row-${an.id}`}>
                  <td className={styles.plain}>{an.surface}</td>
                  <td>
                    <Badge>{an.kind}</Badge>{' '}
                    {an.uncertain ? <Badge tone="warn">uncertain</Badge> : null}{' '}
                    {an.learning_only ? <span className={styles.muted}>learning-only</span> : null}
                  </td>
                  <td><Mono>{an.artifact_type}:{an.segment_id}</Mono></td>
                  <td className={styles.plain}>{an.note ?? '—'}</td>
                  <td>
                    {an.valid
                      ? <SuppressAnnotation annotationId={an.id} onDone={anns.reload} />
                      : <Badge tone="bad">suppressed</Badge>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function SuppressAnnotation({ annotationId, onDone }: { annotationId: string; onDone: () => void }) {
  return (
    <ReasonForm
      testid={`suppress-annotation-${annotationId}`}
      label="Suppress this note"
      path={`/annotations/${encodeURIComponent(annotationId)}/suppress`}
      submitLabel="Suppress"
      danger
      onDone={onDone}
    />
  )
}

function renderSummaryData(data: Record<string, unknown>): string {
  if (!data) return ''
  const points = Array.isArray(data.key_points) ? data.key_points : []
  const parts = [typeof data.tldr === 'string' ? data.tldr : '', ...(points as unknown[])].filter(Boolean)
  return parts.length ? parts.map((p) => String(typeof p === 'object' ? JSON.stringify(p) : p)).join(' • ') : JSON.stringify(data)
}

function TranslationBlock({ trn, revisions, articleId, onDone }: { trn: Translation; revisions: Revision[]; articleId: string; onDone: () => void }) {
  // Map source segment ids → text for the zh column of the side-by-side table.
  const zhById = useMemo(() => {
    const m = new Map<string, string>()
    for (const r of revisions) for (const s of r.segments) m.set(s.id, s.text)
    return m
  }, [revisions])
  // Latest review findings that reference a given translation segment.
  const findingsFor = (segId: string): Finding[] => {
    const out: Finding[] = []
    for (const rv of trn.reviews) for (const f of rv.findings ?? []) {
      if ((f.translation_segment_ids ?? []).includes(segId)) out.push(f)
    }
    return out
  }
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Translation v{trn.version} · <Badge tone={trn.status.startsWith('passed') || trn.status === 'human_corrected' ? 'ok' : 'warn'}>{trn.status}</Badge></h2>
      <div className={styles.tableWrap}>
        <table className={`${styles.table} ${styles.sbs}`} data-testid={`trn-${trn.id}`}>
          <thead><tr><th>zh (source)</th><th>en (translation)</th><th>findings</th></tr></thead>
          <tbody>
            {trn.segments.map((seg) => {
              const zh = (seg.source_segment_ids ?? []).map((sid) => zhById.get(sid) ?? '').join(' ')
              return (
                <tr key={seg.id}>
                  <td className={`${styles.sbsZh} ${styles.plain}`}>{zh || '—'}</td>
                  <td className={`${styles.sbsEn} ${styles.plain}`}>{seg.text}</td>
                  <td className={styles.sbsFindings}><Findings findings={findingsFor(seg.id)} /></td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <CorrectEditor trn={trn} onDone={onDone} />
      <ApproveTarget target={{ type: 'translation', id: trn.id, label: `translation v${trn.version}` }} articleId={articleId} onDone={onDone} />
    </section>
  )
}

function CorrectEditor({ trn, onDone }: { trn: Translation; onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const [edits, setEdits] = useState<Record<string, string>>(() => Object.fromEntries(trn.segments.map((s) => [s.id, s.text])))
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const submit = async () => {
    setError(null)
    setOk(null)
    const r = reason.trim()
    if (!r) { setError('A reason is required.'); return }
    // Only send changed segments (still at least one).
    const changed = trn.segments.filter((s) => (edits[s.id] ?? s.text) !== s.text).map((s) => ({ id: s.id, text: edits[s.id] ?? s.text }))
    if (changed.length === 0) { setError('No changed segments to correct.'); return }
    setBusy(true)
    try {
      await adminFetchCorrect(trn.id, changed, r)
      setOk('Correction saved.')
      setReason('')
      onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => setOpen((o) => !o)} data-testid={`correct-toggle-${trn.id}`}>Correct translation</button>
      {open ? (
        <form className={styles.form} onSubmit={(e) => { e.preventDefault(); void submit() }} data-testid={`correct-form-${trn.id}`}>
          <p className={styles.muted}>Edit the English for any segment; unchanged segments are ignored.</p>
          {trn.segments.map((s) => (
            <div className={styles.field} key={s.id}>
              <label className={styles.label}><Mono>{s.id}</Mono></label>
              <textarea className={styles.textarea} data-testid={`correct-seg-${s.id}`} value={edits[s.id] ?? s.text} onChange={(e) => setEdits((p) => ({ ...p, [s.id]: e.target.value }))} />
            </div>
          ))}
          <div className={styles.field}>
            <label className={styles.label} htmlFor={`correct-reason-${trn.id}`}>Reason (required)</label>
            <textarea id={`correct-reason-${trn.id}`} data-testid={`correct-reason-${trn.id}`} className={styles.textarea} value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
          <Msg error={error} ok={ok} />
          <button type="submit" className={`${styles.btn} ${styles.btnPrimary}`} disabled={busy} data-testid={`correct-submit-${trn.id}`}>{busy ? 'Saving…' : 'Save correction'}</button>
        </form>
      ) : null}
    </div>
  )
}

async function adminFetchCorrect(trnId: string, segments: { id: string; text: string }[], reason: string) {
  const { adminFetch } = await import('./api')
  return adminFetch(`/translations/${encodeURIComponent(trnId)}/correct`, { method: 'POST', body: { reason, segments } })
}

function ApproveTarget({ target, articleId, onDone }: { target: { type: string; id: string; label: string }; articleId: string; onDone: () => void }) {
  const build = (reason: string) => ({ target_type: target.type, target_id: target.id, reason })
  return (
    <ReasonForm
      testid={`approve-${target.id}`}
      label={`Approve ${target.label}`}
      path={`/articles/${encodeURIComponent(articleId)}/approve`}
      buildBody={build}
      submitLabel="Approve"
      onDone={onDone}
    />
  )
}

function Runs({ runs }: { runs: Run[] }) {
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Processing runs</h2>
      {runs.length === 0 ? <p className={styles.muted}>No runs.</p> : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead><tr><th>stage</th><th>model (req → resolved)</th><th>start</th><th>end</th><th>tokens</th><th>outcome</th></tr></thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td><Mono>{r.stage}</Mono></td>
                  <td className={styles.mono}>{r.requested_model} → {r.resolved_model ?? '—'}</td>
                  <td><Mono>{fmt(r.started_at)}</Mono></td>
                  <td><Mono>{fmt(r.completed_at)}</Mono></td>
                  <td className={styles.mono}>{r.prompt_tokens ?? 0}/{r.completion_tokens ?? 0}</td>
                  <td><Badge tone={r.outcome === 'ok' ? 'ok' : 'bad'}>{r.outcome}</Badge>{r.error_class ? <div className={styles.muted}>{r.error_class}</div> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function Snapshots({
  snapshots,
  articleId,
  currentSnapshotId,
  onDone,
}: {
  snapshots: Snapshot[]
  articleId: string
  currentSnapshotId: string | null
  onDone: () => void
}) {
  if (snapshots.length === 0) return null
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Publication snapshots</h2>
      <p className={styles.muted}>
        Snapshots are append-only (PROV-04). Rolling back moves the current pointer to an earlier
        version; it never rewrites history, and the gate re-checks the rights that version may
        still be published under.
      </p>
      <div className={styles.tableWrap}>
        <table className={styles.table} data-testid="snapshot-table">
          <thead><tr><th>id</th><th>mode</th><th>published</th><th>withdrawn</th><th></th></tr></thead>
          <tbody>
            {snapshots.map((s) => (
              <tr key={s.id} data-testid={`snapshot-row-${s.id}`}>
                <td><Mono>{s.id}</Mono>{s.id === currentSnapshotId ? <Badge tone="ok">current</Badge> : null}</td>
                <td><Mono>{s.mode}</Mono>{s.mode_reason ? <div className={styles.muted}>{s.mode_reason}</div> : null}</td>
                <td><Mono>{fmt(s.published_at)}</Mono></td>
                <td><Mono>{fmt(s.withdrawn_at)}</Mono></td>
                <td>{s.id === currentSnapshotId ? null : <RollbackForm articleId={articleId} snapshotId={s.id} onDone={onDone} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/**
 * PROV-04 rollback: POST /api/admin/articles/{id}/rollback {snapshot_id, reason}. The route
 * arrives with the same release as this form, so a 404 is reported as an unavailable feature,
 * not as a failed edit.
 */
function RollbackForm({ articleId, snapshotId, onDone }: { articleId: string; snapshotId: string; onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const submit = async () => {
    const r = trimmed(reason)
    if (!r) { setError('A reason is required.'); setOk(null); return }
    setBusy(true)
    setError(null)
    setOk(null)
    try {
      await adminFetch(`/articles/${encodeURIComponent(articleId)}/rollback`, {
        method: 'POST',
        body: { snapshot_id: snapshotId, reason: r },
      })
      setOk('Rolled back.')
      setReason('')
      setOpen(false)
      onDone()
    } catch (err) {
      setError(err instanceof AdminError && err.status === 404
        ? 'Not available on this server'
        : errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div data-testid={`rollback-${snapshotId}`}>
      <button
        type="button"
        className={`${styles.btn} ${styles.btnSm}`}
        onClick={() => setOpen((o) => !o)}
        data-testid={`rollback-open-${snapshotId}`}
      >
        Roll back to this version
      </button>
      {open ? (
        <form className={styles.form} onSubmit={(e) => { e.preventDefault(); void submit() }} data-testid={`rollback-form-${snapshotId}`}>
          <div className={styles.label}>Roll back to <Mono>{snapshotId}</Mono></div>
          <div className={styles.field}>
            <label className={styles.label} htmlFor={`rollback-reason-${snapshotId}`}>Reason (required)</label>
            <textarea
              id={`rollback-reason-${snapshotId}`}
              data-testid={`rollback-reason-${snapshotId}`}
              className={styles.textarea}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </div>
          <Msg error={error} ok={ok} />
          <button type="submit" className={`${styles.btn} ${styles.btnDanger}`} disabled={busy} data-testid={`rollback-submit-${snapshotId}`}>
            {busy ? 'Working…' : 'Roll back'}
          </button>
        </form>
      ) : null}
    </div>
  )
}

// ── article-level actions ─────────────────────────────────────────────────────
function Actions({ articleId, data, onDone }: { articleId: string; data: Detail; onDone: () => void }) {
  const [reviewTarget, setReviewTarget] = useState('')
  const enc = encodeURIComponent(articleId)
  const targets = useMemo(() => {
    const t: { type: string; id: string; label: string }[] = []
    for (const s of data.summaries) t.push({ type: 'summary', id: s.id, label: `summary v${s.version}` })
    for (const tr of data.translations) t.push({ type: 'translation', id: tr.id, label: `translation v${tr.version}` })
    return t
  }, [data])

  const reviewBody = (reason: string) => {
    const idx = Number(reviewTarget)
    const chosen = reviewTarget !== '' && Number.isInteger(idx) ? targets[idx] : undefined
    return chosen ? { reason, target_type: chosen.type, target_id: chosen.id } : { reason }
  }
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Editorial actions</h2>
      <p className={styles.muted}>Every action records the reason in the editorial audit trail.</p>

      <div className={styles.field}>
        <label className={styles.label} htmlFor="review-target">Review target (approve/hold/reject)</label>
        <select id="review-target" data-testid="review-target" className={styles.select} value={reviewTarget} onChange={(e) => setReviewTarget(e.target.value)}>
          <option value="">(article level)</option>
          {targets.map((t, i) => <option key={t.id} value={String(i)}>{t.label}</option>)}
        </select>
      </div>

      <ReasonForm testid="action-approve" label="Approve review" path={`/articles/${enc}/approve`} buildBody={reviewBody} submitLabel="Approve" onDone={onDone} />
      <ReasonForm testid="action-hold" label="Hold (keep in review)" path={`/articles/${enc}/hold`} buildBody={reviewBody} submitLabel="Hold" onDone={onDone} />
      <ReasonForm testid="action-reject" label="Reject review" danger path={`/articles/${enc}/reject`} buildBody={reviewBody} submitLabel="Reject" onDone={onDone} />

      <ReprocessForm articleId={articleId} onDone={onDone} />
      <ReasonForm testid="action-withdraw" label="Withdraw article" danger path={`/articles/${enc}/withdraw`} submitLabel="Withdraw" onDone={onDone} />
      <PinForm articleId={articleId} onDone={onDone} />
      <SuppressForm articleId={articleId} suppressed={data.article.suppressed} onDone={onDone} />
      <ReclassifyForm articleId={articleId} onDone={onDone} />
    </section>
  )
}

function ReprocessForm({ articleId, onDone }: { articleId: string; onDone: () => void }) {
  const [stage, setStage] = useState('summarize')
  return (
    <ReasonForm
      testid="action-reprocess"
      label="Reprocess a stage"
      path={`/articles/${encodeURIComponent(articleId)}/reprocess`}
      buildBody={() => ({ stage })}
      submitLabel="Reprocess"
      onDone={onDone}
      fields={<SelectField id="reprocess-stage" label="stage" value={stage} onChange={(e) => setStage(e.target.value)} options={STAGES} />}
    />
  )
}

function PinForm({ articleId, onDone }: { articleId: string; onDone: () => void }) {
  const [until, setUntil] = useState('')
  return (
    <ReasonForm
      testid="action-pin"
      label="Pin article"
      path={`/articles/${encodeURIComponent(articleId)}/pin`}
      buildBody={() => (until.trim() ? { until: until.trim() } : {})}
      submitLabel="Pin"
      onDone={onDone}
      fields={<Field id="pin-until" label="until (ISO, optional)" value={until} onChange={(e) => setUntil(e.target.value)} />}
    />
  )
}

function SuppressForm({ articleId, suppressed, onDone }: { articleId: string; suppressed: boolean; onDone: () => void }) {
  return (
    <ReasonForm
      testid="action-suppress"
      label={suppressed ? 'Unsuppress article' : 'Suppress article'}
      path={`/articles/${encodeURIComponent(articleId)}/suppress`}
      buildBody={() => ({ suppressed: !suppressed })}
      submitLabel={suppressed ? 'Unsuppress' : 'Suppress'}
      danger={!suppressed}
      onDone={onDone}
    />
  )
}

function ReclassifyForm({ articleId, onDone }: { articleId: string; onDone: () => void }) {
  const [section, setSection] = useState('')
  const [forms, setForms] = useState('')
  return (
    <ReasonForm
      testid="action-reclassify"
      label="Reclassify (editor override)"
      path={`/articles/${encodeURIComponent(articleId)}/reclassify`}
      buildBody={() => {
        const body: Record<string, unknown> = {}
        if (section) body.section = section
        const list = forms.split(',').map((f) => f.trim()).filter(Boolean)
        if (list.length) body.forms = list
        return body
      }}
      submitLabel="Reclassify"
      onDone={onDone}
      fields={
        <div className={styles.grid2}>
          <SelectField id="reclass-section" label="section" value={section} onChange={(e) => setSection(e.target.value)} options={SECTIONS} />
          <Field id="reclass-forms" label="forms (comma list, optional)" value={forms} onChange={(e) => setForms(e.target.value)} />
        </div>
      }
    />
  )
}

function statusTone(status: string): 'ok' | 'warn' | 'bad' | undefined {
  if (status === 'published' || status === 'ready') return 'ok'
  if (status === 'review_required') return 'warn'
  if (status === 'withdrawn' || status === 'rejected' || status === 'failed') return 'bad'
  return undefined
}
