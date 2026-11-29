// Review queue (ADM-03): articles stuck in review_required, each linking to its detail where the
// specific summary/translation with findings is actioned. No dedicated admin endpoint exists for a
// per-artifact issues list, so this is the article-level queue (documented in the task's NOTES).
import { Link } from 'react-router'
import { useAdmin, PageTitle, Msg, Mono, Badge, fmt } from './adminShared'
import styles from './admin.module.css'

interface Row { id: string; source_id: string; source_name: string; original_title: string; status: string; status_reason: string | null; discovered_at: string }
interface ListResp { items: Row[]; next_cursor: string | null; count: number }

export function ReviewQueue() {
  const { data, error, loading } = useAdmin<ListResp>('/articles?status=review_required&limit=100')
  const rows = data?.items ?? []
  return (
    <div>
      <PageTitle>Review queue</PageTitle>
      <Msg error={error} />
      {loading && rows.length === 0 ? <p className={styles.notice}>Loading…</p> : null}
      <p className={styles.muted}>{rows.length} article(s) awaiting human review. Open one to action its summary/translation findings.</p>
      <div className={styles.tableWrap}>
        <table className={styles.table} data-testid="review-table">
          <thead><tr><th>discovered</th><th>title</th><th>source</th><th>status</th></tr></thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id} data-testid={`review-row-${a.id}`}>
                <td><Mono>{fmt(a.discovered_at)}</Mono></td>
                <td className={styles.ellipsis}><Link to={`/admin/articles/${encodeURIComponent(a.id)}`}>{a.original_title || a.id}</Link></td>
                <td><Mono>{a.source_id}</Mono></td>
                <td><Badge tone="warn">{a.status}</Badge>{a.status_reason ? <span className={styles.muted}> {a.status_reason}</span> : null}</td>
              </tr>
            ))}
            {rows.length === 0 && !loading ? <tr><td colSpan={4} className={styles.muted}>Queue is empty — nothing to review.</td></tr> : null}
          </tbody>
        </table>
      </div>
    </div>
  )
}
