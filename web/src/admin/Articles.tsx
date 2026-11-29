// Articles list (ADM-03): filter by status/source, paginated, links to detail.
import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import { useAdmin, PageTitle, Msg, Mono, Badge, fmt } from './adminShared'
import styles from './admin.module.css'

interface ArticleRow {
  id: string; source_id: string; source_name: string; original_title: string; canonical_url: string
  status: string; status_reason: string | null; published_at: string | null; discovered_at: string
  suppressed: boolean; pinned_until: string | null; current_snapshot_id: string | null
}
interface ListResp { items: ArticleRow[]; next_cursor: string | null; count: number }

const STATUSES = ['', 'pending', 'processing', 'review_required', 'ready', 'published', 'withdrawn', 'rejected', 'failed']

export function Articles() {
  const [status, setStatus] = useState('')
  const [source, setSource] = useState('')
  const [cursorStack, setCursorStack] = useState<(string | null)[]>([null])

  const path = useMemo(() => {
    const p = new URLSearchParams()
    if (status) p.set('status', status)
    if (source.trim()) p.set('source', source.trim())
    const c = cursorStack[cursorStack.length - 1]
    if (c) p.set('cursor', c)
    p.set('limit', '25')
    return `/articles?${p.toString()}`
  }, [status, source, cursorStack])

  const { data, error, loading } = useAdmin<ListResp>(path)
  const rows = data?.items ?? []

  const applyFilter = () => setCursorStack([null])
  const page = (dir: 'next' | 'prev') => {
    if (dir === 'next' && data?.next_cursor) setCursorStack((s) => [...s, data.next_cursor])
    else if (dir === 'prev') setCursorStack((s) => (s.length > 1 ? s.slice(0, -1) : s))
  }

  return (
    <div>
      <PageTitle>Articles</PageTitle>
      <Msg error={error} />

      <div className={styles.toolbar}>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="art-status">Status</label>
          <select id="art-status" data-testid="article-status" className={styles.select} value={status} onChange={(e) => setStatus(e.target.value)}>
            {STATUSES.map((s) => <option key={s || 'any'} value={s}>{s || 'any'}</option>)}
          </select>
        </div>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="art-source">Source id</label>
          <input id="art-source" data-testid="article-source" className={styles.input} value={source} onChange={(e) => setSource(e.target.value)} placeholder="e.g. example-lab" />
        </div>
        <button type="button" className={styles.btn} onClick={applyFilter} data-testid="article-filter">Apply</button>
      </div>

      {loading && rows.length === 0 ? <p className={styles.notice}>Loading…</p> : null}

      <div className={styles.tableWrap}>
        <table className={styles.table} data-testid="articles-table">
          <thead>
            <tr><th>discovered</th><th>title</th><th>source</th><th>status</th><th>rights / flags</th></tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id} data-testid={`article-row-${a.id}`}>
                <td><Mono>{fmt(a.discovered_at)}</Mono></td>
                <td className={styles.ellipsis}>
                  <Link to={`/admin/articles/${encodeURIComponent(a.id)}`}>{a.original_title || a.id}</Link>
                </td>
                <td><Mono>{a.source_id}</Mono></td>
                <td><Badge tone={statusTone(a.status)}>{a.status}</Badge></td>
                <td className={styles.mono}>
                  {a.suppressed ? 'suppressed ' : ''}{a.pinned_until ? 'pinned ' : ''}{a.current_snapshot_id ? 'published' : ''}
                </td>
              </tr>
            ))}
            {rows.length === 0 && !loading ? <tr><td colSpan={5} className={styles.muted}>No articles match.</td></tr> : null}
          </tbody>
        </table>
      </div>

      <div className={styles.toolbar} style={{ marginTop: 'var(--s3)' }}>
        <button type="button" className={styles.btn} disabled={cursorStack.length <= 1} onClick={() => page('prev')} data-testid="articles-prev">← Prev</button>
        <span className={styles.muted}>page {cursorStack.length}</span>
        <button type="button" className={styles.btn} disabled={!data?.next_cursor} onClick={() => page('next')} data-testid="articles-next">Next →</button>
      </div>
    </div>
  )
}

function statusTone(status: string): 'ok' | 'warn' | 'bad' | undefined {
  if (status === 'published' || status === 'ready') return 'ok'
  if (status === 'review_required') return 'warn'
  if (status === 'withdrawn' || status === 'rejected' || status === 'failed') return 'bad'
  return undefined
}
