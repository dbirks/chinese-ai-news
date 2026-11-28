// /trending — the whole trend snapshot with its coverage limits stated up front
// (TREND-01/07/08 basic, AC-12). Window selection lives in the URL, so any window is shareable.
import { useEffect, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router'
import { getTrends } from '../api/glossary'
import type { TrendBlock } from '../api/types'
import { dateHHMM, hhmm, isoTitle } from '../lib/time'
import { TrendCard } from '../components/trends/TrendCard'
import styles from './TrendingPage.module.css'

const WINDOWS: { hours: number; label: string }[] = [
  { hours: 6, label: '6h' },
  { hours: 24, label: '24h' },
  { hours: 72, label: '3 days' },
  { hours: 168, label: '7 days' },
]
const DEFAULT_WINDOW = 72

/** Same wording the home strip uses, so the two views never disagree about what "stale" means. */
export function trendStatusLine(trends: TrendBlock): string {
  if (trends.status === 'never') return 'no trends yet'
  if (trends.status === 'empty') return 'quiet: nothing is trending in monitored sources'
  if (trends.status === 'stale' || trends.stale) return `stale · last updated ${dateHHMM(trends.calculated_at)}`
  if (trends.items.length === 0) return 'quiet: nothing is trending in monitored sources'
  return `monitored sources · updated ${hhmm(trends.calculated_at)}`
}

function windowFromParam(raw: string | null): number {
  const hours = Number(raw)
  return WINDOWS.some((w) => w.hours === hours) ? hours : DEFAULT_WINDOW
}

type Result =
  | { attempt: number; hours: number; status: 'ok'; block: TrendBlock }
  | { attempt: number; hours: number; status: 'error' }

function TrendingSkeleton() {
  return (
    <div className={styles.skeleton} data-testid="trending-loading" aria-busy="true">
      <span className="visually-hidden">Loading trends…</span>
      {[0, 1, 2].map((row) => (
        <div className={styles.skeletonCard} key={row}>
          <div className={styles.bar} style={{ width: 28 }} />
          <div className={styles.skeletonBody}>
            <div className={`${styles.bar} ${styles.barTitle}`} />
            <div className={styles.bar} style={{ width: '88%' }} />
            <div className={styles.bar} style={{ width: '46%' }} />
          </div>
        </div>
      ))}
    </div>
  )
}

/** One honest paragraph per non-ok status (TREND-07): we never fill the page with invented items. */
function TrendState({ block }: { block: TrendBlock }) {
  if (block.status === 'never') {
    return (
      <div className={styles.state} data-testid="trending-never">
        <h2 className={styles.stateTitle}>No trend snapshot yet</h2>
        <p className={styles.stateBody}>
          Trends are computed from the sources we monitor; the first calculation has not finished. Nothing here is
          invented to fill the space. <Link className={styles.stateLink} to="/latest">
            See the latest published articles
          </Link>
          .
        </p>
      </div>
    )
  }
  const quiet = (
    <div className={styles.state} data-testid="trending-empty">
      <h2 className={styles.stateTitle}>Quiet in this window</h2>
      <p className={styles.stateBody}>
        No topic cleared the bar in the monitored sources over the last {block.window_hours} hours. That can mean a
        genuinely quiet period, or coverage we have not caught up with — we do not label an item as trending without
        enough independent reporting behind it.
      </p>
    </div>
  )
  if (block.status === 'stale' || block.stale) {
    return (
      <div className={styles.state} data-testid="trending-stale-note">
        <h2 className={styles.stateTitle}>These trends are stale</h2>
        <p className={styles.stateBody}>
          The last successful calculation was {dateHHMM(block.calculated_at)}. The list below is that snapshot, not the
          present: refreshes have not completed since.{' '}
          {block.items.length === 0 ? 'No topic qualified even in that snapshot.' : ''}
        </p>
      </div>
    )
  }
  // 'ok' with items renders the cards only; the quiet block is for a genuinely empty window.
  return block.items.length === 0 ? quiet : null
}

export function TrendingPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const location = useLocation()
  const hours = windowFromParam(searchParams.get('window'))
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    let alive = true
    getTrends(hours)
      .then((block) => {
        if (alive) setResult({ attempt, hours, status: 'ok', block })
      })
      .catch(() => {
        if (alive) setResult({ attempt, hours, status: 'error' })
      })
    return () => {
      alive = false
    }
  }, [hours, attempt])

  // `/trending#sample-trend-2` from the home strip: scroll to the card once it exists.
  useEffect(() => {
    if (!result || result.status !== 'ok' || !location.hash) return
    const id = decodeURIComponent(location.hash.slice(1))
    const target = document.getElementById(id)
    // jsdom has no scrollIntoView; the anchor must never be the reason a page throws.
    if (typeof target?.scrollIntoView === 'function') target.scrollIntoView({ block: 'start' })
  }, [result, location.hash])

  const settled = result !== null && result.attempt === attempt && result.hours === hours ? result : null

  const setWindow = (next: number) => {
    setSearchParams((prev) => {
      const params = new URLSearchParams(prev)
      if (next === DEFAULT_WINDOW) params.delete('window')
      else params.set('window', String(next))
      return params
    })
  }

  return (
    <div className={styles.page} data-testid="trending-page">
      <header className={styles.header}>
        <h1 className={styles.h1}>Trending</h1>
        <p className={styles.explainer}>
          What&apos;s getting unusual attention in the sources we monitor right now — not the whole Chinese internet.
          Each topic links to the articles behind it.
        </p>
        <div className={styles.controls}>
          <div className={styles.windows} role="group" aria-label="Time window">
            {WINDOWS.map((w) => (
              <button
                key={w.hours}
                type="button"
                className={hours === w.hours ? styles.chipActive : styles.chipBtn}
                aria-pressed={hours === w.hours}
                data-testid={`trend-window-${w.hours}`}
                onClick={() => setWindow(w.hours)}
              >
                {w.label}
              </button>
            ))}
          </div>
          {settled?.status === 'ok' ? (
            <span
              className={`${styles.status} ${
                settled.block.status === 'stale' || settled.block.stale ? styles.statusWarn : ''
              }`}
              title={isoTitle(settled.block.calculated_at)}
              data-testid="trend-status"
            >
              {trendStatusLine(settled.block)}
            </span>
          ) : null}
        </div>
      </header>

      {!settled ? (
        <TrendingSkeleton />
      ) : settled.status === 'error' ? (
        <div className={styles.state} data-testid="trending-error" role="alert">
          <h2 className={styles.stateTitle}>Trends couldn&apos;t load</h2>
          <p className={styles.stateBody}>
            The snapshot request failed. The site may be updating — try again in a minute.
          </p>
          <p className={styles.stateBody}>
            <button
              type="button"
              className={styles.chipBtn}
              data-testid="trending-retry"
              onClick={() => setAttempt((a) => a + 1)}
            >
              Retry
            </button>
          </p>
        </div>
      ) : (
        <>
          <TrendState block={settled.block} />
          {settled.block.items.length > 0 ? (
            <div className={styles.list} data-testid="trending-list">
              {settled.block.items.map((item) => (
                <TrendCard item={item} key={item.id} />
              ))}
            </div>
          ) : null}
        </>
      )}
    </div>
  )
}
