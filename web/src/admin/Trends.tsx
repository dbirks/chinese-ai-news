// Trends (ADM-06): last snapshot items + merge/split/mark/pin (all cluster-scoped, reason-gated) and
// recompute. NOTE (see report NOTES): the admin API exposes no read endpoint for trend clusters — the
// only readable block is the public /api/trends, whose items carry the trend_item id (tri_), NOT the
// event_cluster id (clu_) that merge/split/mark/pin require. Each action therefore takes an editable
// cluster-id field so an operator can target the real cluster; recompute runs POST /trends/recompute.
import { useCallback, useEffect, useState } from 'react'
import { adminFetch, errorMessage } from './api'
import { PageTitle, Msg, Mono, Badge, ReasonForm, Field, fmt } from './adminShared'
import styles from './admin.module.css'

interface TrendArticle { id: string; title_en: string; source: string }
interface TrendItem { id: string; rank: number; kind: string; label: string; confirmation: string; title_en: string; independent_sources: number; total_mentions: number; last_seen_at: string | null; articles: TrendArticle[] }
interface TrendBlock { calculated_at: string | null; window_hours: number; status: string; stale: boolean; items: TrendItem[] }

export function Trends() {
  const [block, setBlock] = useState<TrendBlock | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    let cancelled = false
    setError(null)
    fetch('/api/trends?window=168', { headers: { accept: 'application/json' } })
      .then(async (res) => {
        const text = await res.text()
        if (!res.ok) throw new Error(`Trends feed failed (${res.status})`)
        return JSON.parse(text) as TrendBlock
      })
      .then((b) => { if (!cancelled) setBlock(b) })
      .catch((err: unknown) => { if (!cancelled) setError(errorMessage(err)) })
    return () => { cancelled = true }
  }, [tick])

  const recompute = useCallback(async () => {
    setBusy(true)
    setError(null)
    try {
      await adminFetch('/trends/recompute', { method: 'POST', body: {} })
      setTick((t) => t + 1)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }, [])

  return (
    <div>
      <PageTitle>Trends</PageTitle>
      <Msg error={error} />
      {block ? (
        <p className={styles.muted}>
          Snapshot <Mono>{fmt(block.calculated_at)}</Mono> · status <Badge tone={block.status === 'ok' ? 'ok' : block.status === 'never' ? undefined : 'warn'}>{block.status}</Badge>
          {block.stale ? ' · stale' : ''} · window {block.window_hours}h
          {' '}<button type="button" className={`${styles.btn} ${styles.btnSm}`} disabled={busy} onClick={() => void recompute()} data-testid="trends-recompute">{busy ? 'Recomputing…' : 'Recompute now'}</button>
        </p>
      ) : <p className={styles.notice}>Loading trends…</p>}

      {(block?.items ?? []).map((it) => <TrendCluster key={it.id} item={it} onDone={() => setTick((t) => t + 1)} />)}
      {block && block.items.length === 0 ? <p className={styles.muted}>No trend items in the last snapshot.</p> : null}
    </div>
  )
}

function TrendCluster({ item, onDone }: { item: TrendItem; onDone: () => void }) {
  // The public block only exposes the trend-item id; the admin actions require the cluster id.
  const [clusterId, setClusterId] = useState(item.id)
  const [into, setInto] = useState('')
  const [splitPicks, setSplitPicks] = useState<string[]>([])
  const [confirmation, setConfirmation] = useState('unconfirmed')

  const cid = encodeURIComponent(clusterId.trim())
  const toggleArticle = (aid: string) => setSplitPicks((p) => (p.includes(aid) ? p.filter((x) => x !== aid) : [...p, aid]))

  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>
        #{item.rank} {item.title_en} <Badge>{item.label}</Badge> <Badge tone={item.confirmation === 'independently_reported' || item.confirmation === 'primary_announcement' ? 'ok' : 'warn'}>{item.confirmation}</Badge>
      </h2>
      <p className={styles.muted}>item <Mono>{item.id}</Mono> · kind <Mono>{item.kind}</Mono> · {item.independent_sources} independent / {item.total_mentions} mentions · last seen <Mono>{fmt(item.last_seen_at)}</Mono></p>
      <ul className={styles.plain} style={{ paddingLeft: 'var(--s5)' }}>
        {item.articles.map((a) => (
          <li key={a.id}>
            <label>
              <input type="checkbox" checked={splitPicks.includes(a.id)} onChange={() => toggleArticle(a.id)} />{' '}
              <Mono>{a.id}</Mono> {a.title_en} <span className={styles.muted}>({a.source})</span>
            </label>
          </li>
        ))}
      </ul>

      <div className={styles.field} style={{ maxWidth: 360 }}>
        <label className={styles.label} htmlFor={`clu-${item.id}`}>Target event_cluster id (clu_… — actions below operate on this id)</label>
        <input id={`clu-${item.id}`} data-testid={`cluster-${item.id}`} className={styles.input} value={clusterId} onChange={(e) => setClusterId(e.target.value)} />
      </div>

      <div className={styles.grid2}>
        <ReasonForm testid={`merge-${item.id}`} label="Merge cluster into another" path={`/trends/clusters/${cid}/merge`}
          buildBody={() => ({ into: into.trim() })} submitLabel="Merge" danger onDone={onDone}
          fields={<Field id={`into-${item.id}`} label="into cluster id (clu_…)" value={into} onChange={(e) => setInto(e.target.value)} />} />

        <ReasonForm testid={`split-${item.id}`} label={`Split (${splitPicks.length} selected)`} path={`/trends/clusters/${cid}/split`}
          buildBody={() => ({ article_ids: splitPicks })} submitLabel="Split selected" onDone={onDone} />

        <ReasonForm testid={`mark-${item.id}`} label="Mark confirmation" path={`/trends/clusters/${cid}/mark`}
          buildBody={() => ({ confirmation })} submitLabel="Mark" onDone={onDone}
          fields={<ConfirmationField id={`conf-${item.id}`} value={confirmation} onChange={setConfirmation} />} />

        <ReasonForm testid={`pin-${item.id}`} label="Pin cluster to top" path={`/trends/clusters/${cid}/pin`}
          buildBody={() => ({ pinned: true })} submitLabel="Pin" onDone={onDone} />
      </div>
    </section>
  )
}

function ConfirmationField({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  return (
    <div className={styles.field}>
      <label className={styles.label} htmlFor={id}>confirmation</label>
      <select id={id} data-testid={id} className={styles.select} value={value} onChange={(e) => onChange(e.target.value)}>
        {['primary_announcement', 'independently_reported', 'unconfirmed', 'rumor', 'unknown'].map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    </div>
  )
}
