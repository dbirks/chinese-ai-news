// /trending (D-036 handoff §5.2): the themes the pipeline found, as a list beside the one it is
// showing. There is no window selector any more — the API answers with a single snapshot (72 h
// clusters plus the 7-day theme pass) whatever window is asked for, so the pills would have been
// pretending. The selected item is carried in the URL (`?t=<item id>`), so a thread about one theme
// can be linked, and the selected row is the black block. Every theme loads collapsed (owner,
// 2026-12-02: nothing is opened for the reader); a click opens one and a second click closes it. Below
// 900px the split goes away and a tapped row opens its detail in place, one at a time, in the same
// black panel as the row (TREND-01/06/07, AC-12).
import { useEffect, useState, useSyncExternalStore } from 'react'
import { useLocation, useSearchParams } from 'react-router'
import { getTrends } from '../api/glossary'
import type { TrendBlock, TrendItem } from '../api/types'
import { dateHHMM, hhmm, isoTitle } from '../lib/time'
import { decodeFragment } from '../lib/safe-url'
import { PageBand } from '../components/PageBand'
import { TrendCard } from '../components/trends/TrendCard'
import { trendMetaLine } from '../components/home/TrendingRail'
import { SkeletonBar, useDelayedFlag } from '../components/skeleton'
import styles from './TrendingPage.module.css'

/** The window the snapshot request names; the server returns its one published snapshot regardless. */
const SNAPSHOT_WINDOW = 72
/** One dot per independent source, six at most (the front-page rail and the detail draw the same dots). */
const MAX_DOTS = 6
/** ≥ this width the list and the detail sit side by side. */
const SPLIT_QUERY = '(min-width: 900px)'

/** What the snapshot is, in one honest mono line (TREND-07). The front-page rail has its own copy. */
function statusLine(trends: TrendBlock): string {
  if (trends.status === 'never') return 'no trends yet'
  if (trends.status === 'stale' || trends.stale) return `stale · last updated ${dateHHMM(trends.calculated_at)}`
  if (trends.status === 'empty' || (trends.items ?? []).length === 0) return 'nothing trending right now'
  return `updated ${hhmm(trends.calculated_at)}`
}

function subscribeWide(onChange: () => void): () => void {
  if (typeof window.matchMedia !== 'function') return () => {}
  const mq = window.matchMedia(SPLIT_QUERY)
  mq.addEventListener('change', onChange)
  return () => mq.removeEventListener('change', onChange)
}

function readWide(): boolean {
  // No matchMedia (jsdom, non-browser shells): fall back to the viewport width.
  return typeof window.matchMedia === 'function'
    ? window.matchMedia(SPLIT_QUERY).matches
    : typeof window.innerWidth === 'number' && window.innerWidth >= 900
}

/** True from 900px up: the list and the detail pane; below it the rows expand in place. */
function useIsWide(): boolean {
  return useSyncExternalStore(subscribeWide, readWide, () => true)
}

type Result =
  | { attempt: number; status: 'ok'; block: TrendBlock }
  | { attempt: number; status: 'error' }

/**
 * D-036 §4: the loading state is the page's own layout with each text line replaced by a shimmer bar (shared
 * `SkeletonBar`, 0.7 × the replaced font size), shown only after 150ms so a fast load never flashes. The band above
 * is real; the list keeps its 2px top rule and row dividers, the detail keeps its rules.
 */
function LoadingSkeleton({ show }: { show: boolean }) {
  return (
    <div className={styles.skeleton} data-testid="trending-loading" aria-busy="true">
      {show ? (
        <>
          <div className={styles.skeletonList}>
            {[0, 1, 2, 3].map((row) => (
              // every trend loads collapsed, so no placeholder row is the black one either
              <div className={styles.skeletonRow} key={row}>
                <SkeletonBar width="88%" fontSize={15.5} lineHeight={1.35} />
                {row % 2 === 0 ? <SkeletonBar width="52%" fontSize={15.5} lineHeight={1.35} /> : null}
                <SkeletonBar width="58%" fontSize={12.5} lineHeight={1.5} />
              </div>
            ))}
          </div>
          <div className={styles.skeletonDetail}>
            {/* the loaded pane only holds the one-line "Choose a trend" hint until a row is picked */}
            <SkeletonBar width="70%" fontSize={15.5} lineHeight={1.5} />
          </div>
        </>
      ) : null}
      <span className="visually-hidden">Loading trends…</span>
    </div>
  )
}

/** One row of the list: title, the source dots and "N sources · Label · age"; the selected one is black. */
function TrendRow({
  item,
  open,
  panelId,
  onSelect,
}: {
  item: TrendItem
  open: boolean
  panelId: string
  onSelect: () => void
}) {
  const sources = item.independent_sources
  return (
    <button
      type="button"
      className={styles.row}
      data-testid={`trend-row-${item.id}`}
      data-selected={open || undefined}
      aria-expanded={open}
      aria-controls={open ? panelId : undefined}
      onClick={onSelect}
    >
      <span className={styles.rowTitle}>{item.title_en}</span>
      <span className={styles.rowInfo}>
        <span className={styles.dots} aria-hidden="true">
          {Array.from({ length: MAX_DOTS }, (_, i) => (
            <span key={i} className={`${styles.dot} ${i < sources ? styles.dotOn : ''}`} />
          ))}
        </span>
        <span className={styles.rowMeta} title={isoTitle(item.first_seen_at)}>
          {trendMetaLine(item)}
        </span>
      </span>
    </button>
  )
}

export function TrendingPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const location = useLocation()
  const wide = useIsWide()
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result | null>(null)
  useEffect(() => {
    let alive = true
    getTrends(SNAPSHOT_WINDOW).then(
      (block) => {
        if (alive) setResult({ attempt, status: 'ok', block })
      },
      () => {
        if (alive) setResult({ attempt, status: 'error' })
      },
    )
    return () => {
      alive = false
    }
  }, [attempt])

  const settled = result !== null && result.attempt === attempt ? result : null
  const block = settled?.status === 'ok' ? settled.block : null
  const showSkeleton = useDelayedFlag(settled === null, 150)
  const items = block?.items ?? []

  // `?t=` wins, then a `#<item id>` link; otherwise nothing is open (owner, 2026-12-02). An id that
  // isn't in this snapshot any more opens nothing either.
  const picked = searchParams.get('t')
  const hashFragment = decodeFragment(location.hash)
  const hashId = hashFragment === '' ? null : hashFragment
  const wanted = picked ?? hashId
  const openId = wanted !== null && items.some((i) => i.id === wanted) ? wanted : null
  const selected = items.find((i) => i.id === openId) ?? null

  const selectRow = (id: string) => {
    // The same click opens a theme and, on its open row, closes it again — on both layouts.
    const opening = id !== openId
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (opening) next.set('t', id)
        else next.delete('t')
        return next
      },
      { replace: true },
    )
  }

  const panelId = 'trend-detail'
  const detail = selected ? <TrendCard item={selected} /> : null

  return (
    <div className={styles.page} data-testid="trending-page">
      <PageBand
        title="Trends"
        sub="Themes that several independent sources are covering. Each one gathers the articles behind it."
        aside={
          block ? (
            <span
              className={`${styles.status} ${block.status === 'stale' || block.stale ? styles.statusWarn : ''}`}
              data-testid="trend-status"
              title={isoTitle(block.calculated_at)}
            >
              {statusLine(block)}
            </span>
          ) : null
        }
      />

      {!settled ? (
        <LoadingSkeleton show={showSkeleton} />
      ) : settled.status === 'error' ? (
        <div className={styles.state} data-testid="trending-error" role="alert">
          <p className={styles.stateBody}>
            The trends couldn&apos;t load — the site may be updating.
          </p>
          <p className={styles.stateBody}>
            <button type="button" className={styles.retry} data-testid="trending-retry" onClick={() => setAttempt((a) => a + 1)}>
              Retry
            </button>
          </p>
        </div>
      ) : items.length === 0 ? (
        <p className={styles.empty} data-testid="trending-empty">
          Nothing is trending across several sources right now.
          {block && (block.status === 'stale' || block.stale)
            ? ` The last calculation that finished was ${dateHHMM(block.calculated_at)}.`
            : ''}
        </p>
      ) : (
        <div className={styles.body}>
          <ul className={styles.list} data-testid="trending-list">
            {items.map((item) => {
              const open = item.id === openId
              return (
                <li key={item.id} className={styles.item} data-testid={`trend-item-${item.id}`} data-open={open || undefined}>
                  <TrendRow item={item} open={open} panelId={panelId} onSelect={() => selectRow(item.id)} />
                  {open && !wide ? (
                    <div className={styles.inline} id={panelId} data-inline-detail>
                      {detail}
                    </div>
                  ) : null}
                </li>
              )
            })}
          </ul>
          {wide ? (
            <div className={styles.pane} id={panelId}>
              {detail ?? (
                <p className={styles.paneHint} data-testid="trend-pane-hint">
                  Choose a trend to see what the sources are saying and the articles behind it.
                </p>
              )}
            </div>
          ) : null}
        </div>
      )}
    </div>
  )
}
