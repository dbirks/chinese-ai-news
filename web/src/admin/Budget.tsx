// Budget (ADM-02, PIPE-09): last-N-days token usage broken down by stage and model.
// NOTE (report NOTES): budget_usage returns by_day = list(dict.values()), which drops the `day` key,
// so each day's ledger date is not available to the UI — rows are shown newest-first without a date.
import { useMemo, useState } from 'react'
import { useAdmin, PageTitle, Msg, Mono, Badge } from './adminShared'
import styles from './admin.module.css'

interface DayRow { tokens_used: number; daily_limit: number; stages: Record<string, number>; models: Record<string, number>; cost_usd?: number }
interface BudgetResp { days: number; daily_limit: number; by_day: DayRow[] }

const WINDOWS = [7, 14, 30, 60, 90]

export function Budget() {
  const [days, setDays] = useState(14)
  const path = useMemo(() => `/budget?days=${days}`, [days])
  const { data, error, loading } = useAdmin<BudgetResp>(path)
  const rows = data?.by_day ?? []

  return (
    <div>
      <PageTitle>Budget</PageTitle>
      <Msg error={error} />
      <div className={styles.toolbar}>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="budget-days">Window</label>
          <select id="budget-days" data-testid="budget-days" className={styles.select} value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {WINDOWS.map((w) => <option key={w} value={w}>last {w} days</option>)}
          </select>
        </div>
        {data ? <p className={styles.muted}>daily limit: <Mono>{data.daily_limit > 0 ? data.daily_limit.toLocaleString() : 'none'}</Mono></p> : null}
      </div>

      {loading && rows.length === 0 ? <p className={styles.notice}>Loading…</p> : null}
      <div className={styles.tableWrap}>
        <table className={styles.table} data-testid="budget-table">
          <thead><tr><th>#</th><th>tokens used</th><th>vs limit</th><th>by stage</th><th>by model</th><th>est. cost</th></tr></thead>
          <tbody>
            {rows.map((row, i) => {
              const pct = row.daily_limit > 0 ? Math.min(100, Math.round((row.tokens_used / row.daily_limit) * 100)) : null
              return (
                <tr key={i} data-testid={`budget-row-${i}`}>
                  <td className={styles.mono}>{i === 0 ? 'latest' : `−${i}d`}</td>
                  <td className={styles.mono}>{row.tokens_used.toLocaleString()}</td>
                  <td>{pct === null ? <Mono>—</Mono> : <Badge tone={pct >= 100 ? 'bad' : pct >= 80 ? 'warn' : 'ok'}>{pct}%</Badge>}</td>
                  <td>{Object.entries(row.stages).sort((a, b) => b[1] - a[1]).map(([s, t]) => <div key={s} className={styles.muted}><Mono>{s}</Mono> {t.toLocaleString()}</div>)}</td>
                  <td>{Object.entries(row.models).sort((a, b) => b[1] - a[1]).map(([m, t]) => <div key={m} className={styles.muted}><Mono>{m}</Mono> {t.toLocaleString()}</div>)}</td>
                  <td className={styles.mono}>{row.cost_usd != null ? `$${row.cost_usd.toFixed(4)}` : '—'}</td>
                </tr>
              )
            })}
            {rows.length === 0 && !loading ? <tr><td colSpan={6} className={styles.muted}>No ledger entries in this window.</td></tr> : null}
          </tbody>
        </table>
      </div>
    </div>
  )
}
