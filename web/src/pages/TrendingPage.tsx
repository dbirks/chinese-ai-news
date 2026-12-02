// /trending (D-036 handoff §5.2): the themes the pipeline found, as a list beside the one it is
// showing. There is no window selector any more — the API answers with a single snapshot (72 h
// clusters plus the 7-day theme pass) whatever window is asked for, so the pills would have been
// pretending. The selected item is carried in the URL (`?t=<item id>`), so a thread about one theme
// can be linked; the first item is the default, and the selected row is the black block. Below 900px
// the split goes away and a tapped row opens its detail in place, one at a time, in the same black
// panel as the row (TREND-01/06/07, AC-12).
import { useEffect, useState, useSyncExternalStore } from 'react'
import { useLocation, useSearchParams } from 'react-router'
import { getTrends } from '../api/glossary'
import type { TrendBlock, TrendItem } from '../api/types'
import { dateHHMM, hhmm, isoTitle } from '../lib/time'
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
              // the first trend loads selected, so its row is the black one, as on the loaded page
              <div className={`${styles.skeletonRow} ${row === 0 ? styles.skeletonRowOn : ''}`} key={row}>
                <SkeletonBar onDark={row === 0} width="88%" fontSize={15.5} lineHeight={1.35} />
                {row % 2 === 0 ? <SkeletonBar onDark={row === 0} width="52%" fontSize={15.5} lineHeight={1.35} /> : null}
                <SkeletonBar onDark={row === 0} width="58%" fontSize={12.5} lineHeight={1.5} />
              </div>
            ))}
          </div>
          <div className={styles.skeletonDetail}>
            <SkeletonBar width={200} fontSize={12} lineHeight={1.3} />
            <SkeletonBar width="82%" fontSize={34} lineHeight={1.12} />
            <SkeletonBar width="54%" fontSize={34} lineHeight={1.12} />
            <SkeletonBar width={170} fontSize={13} lineHeight={1.5} />
            <div>
              <SkeletonBar width="98%" fontSize={17} lineHeight={1.6} />
              <SkeletonBar width="94%" fontSize={17} lineHeight={1.6} />
              <SkeletonBar width="96%" fontSize={17} lineHeight={1.6} />
              <SkeletonBar width="61%" fontSize={17} lineHeight={1.6} />
            </div>
            <div className={styles.skeletonArticles}>
              <SkeletonBar width={150} fontSize={11} lineHeight={1.3} />
              {[0, 1, 2].map((row) => (
                <div className={styles.skeletonArticle} key={row}>
                  <SkeletonBar width={`${78 - row * 9}%`} fontSize={18} lineHeight={1.3} />
                  <SkeletonBar width={160} fontSize={12.5} lineHeight={1.5} />
                </div>
              ))}
            </div>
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
  // On phones the reader can close the row they opened; the URL only ever says which one is open.
  const [closedId, setClosedId] = useState<string | null>(null)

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

  // `?t=` wins, then a `#<item id>` link, then the first item (unless the reader just closed it).
  // An id that isn't in this snapshot any more falls back to the first item rather than an empty pane.
  const picked = searchParams.get('t')
  const hashId = location.hash === '' ? null : decodeURIComponent(location.hash.slice(1))
  const wanted = picked ?? (hashId && items.some((i) => i.id === hashId) ? hashId : null)
  const openId =
    wanted !== null && items.some((i) => i.id === wanted)
      ? wanted
      : closedId === null
        ? (items[0]?.id ?? null)
        : null
  const selected = items.find((i) => i.id === openId) ?? null

  const selectRow = (id: string) => {
    // A row that is already open closes only where it is an accordion (phones); on the split layout
    // the pane must keep something, so clicking the selected row there is a no-op.
    const opening = wide ? true : id !== openId
    setClosedId(opening ? null : id)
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
              {detail}
            </div>
          ) : null}
        </div>
      )}
    </div>
  )
}
