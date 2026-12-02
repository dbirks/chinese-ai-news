import { useRef, useState, type RefObject } from 'react'
import { Link } from 'react-router'
import type { TrendBlock, TrendItem } from '../../api/types'
import { dateHHMM, hhmm, isoTitle, relativeAge } from '../../lib/time'
import { ArrowRight } from '../icons/ArrowRight'
import { useFitCount } from './useFitCount'
import { ChevronDown } from './Icons'
import styles from './TrendingRail.module.css'

/** Rows on the first paint, and on phones where the column is stacked (D-033 home, prototype `trends`). */
const MAX_ITEMS = 4
/** Never fewer than this many rows, even when the top pick is short (D-034 fit-to-content). */
const MIN_ITEMS = 2
/** One dot per independent source, six at most (prototype `dots`). */
const MAX_DOTS = 6
/** Articles listed inside an open trend (prototype `arts`). */
const MAX_ARTICLES = 3

/** The label word the reader sees for `TrendItem.label` (prototype meta line). */
export const TREND_LABELS: Record<TrendItem['label'], string> = {
  emerging: 'Emerging',
  established: 'Established',
  renewed_discussion: 'Discussion',
  single_source: 'Single source',
}

/** "{n} sources · {Label} · {age}" — the same line closed and open; age counts from first_seen_at. */
export function trendMetaLine(item: TrendItem): string {
  const n = item.independent_sources
  const bits: string[] = [`${n} source${n === 1 ? '' : 's'}`]
  // An unknown label (older payload) stays readable rather than disappearing.
  const label = TREND_LABELS[item.label] ?? String(item.label ?? '').replace(/_/g, ' ')
  if (label) bits.push(label)
  bits.push(relativeAge(item.first_seen_at))
  return bits.join(' · ')
}

/**
 * What the block is, in one short line: the fresh update time, or a stale warning. The rail only
 * renders when the API gave it items (D-034), so there is no "quiet" wording left to print here.
 */
export function trendStatusLine(trends: TrendBlock): string {
  if (trends.status === 'stale' || trends.stale) return `stale · last updated ${dateHHMM(trends.calculated_at)}`
  return `updated ${hhmm(trends.calculated_at)}`
}

/** One collapsed trend row; also what the hidden measuring copy renders, so the two never drift. */
function TrendRow({ item, onOpen }: { item: TrendItem; onOpen: () => void }) {
  return (
    <button type="button" className={styles.row} aria-expanded="false" onClick={onOpen}>
      <span className={styles.rowText}>
        <span className={styles.rowTitle}>{item.title_en}</span>
        <span className={styles.rowMeta} title={isoTitle(item.first_seen_at)}>
          {trendMetaLine(item)}
        </span>
      </span>
      <ChevronDown className={styles.chev} />
    </button>
  )
}

/**
 * Trends in the home page's right column (D-033 home, D-034 polish): a mono header row with the update
 * time over a 2px rule, then collapsed rows, then an "All trends" link to /trending. Nothing is open on
 * load (D-034): clicking a row opens it and closes the other; clicking the open one closes it. The open
 * item is a black panel that sits flush under the divider line above it and bleeds a little past the
 * column: title, one dot per independent source, the synthesis (only when the pipeline made one) and up
 * to three articles. How many collapsed rows there are is measured, not fixed (D-034): on desktop the
 * side column ends where the top pick ends, so the rail shows what fits (≥ MIN_ITEMS, never more than the
 * snapshot). Phones keep the plain four rows. When the API has no trends at all the rail is not rendered
 * — a heading over a "quiet" line was a box of nothing.
 */
export function TrendingRail({
  trends,
  className,
  boundRef,
}: {
  trends: TrendBlock
  className?: string
  /** Bottom edge the rail must stop at — the top-pick column (HomePage). Absent = no measuring. */
  boundRef?: RefObject<HTMLElement | null>
}) {
  const all = trends.items ?? []
  const stale = trends.status === 'stale' || trends.stale
  // D-034: every item starts collapsed; null = nothing open, an id = the reader opened that one.
  const [picked, setPicked] = useState<string | null>(null)
  const openId = picked

  const listRef = useRef<HTMLUListElement | null>(null)
  const measureRef = useRef<HTMLUListElement | null>(null)
  const footerRef = useRef<HTMLAnchorElement | null>(null)
  // While a row is open the count freezes, so the column may grow past the top pick without rows
  // disappearing under the reader's hands.
  const count = useFitCount({
    total: all.length,
    min: MIN_ITEMS,
    initial: MAX_ITEMS,
    listRef,
    measureRef,
    boundRef,
    footerRef,
    enabled: openId === null,
  })
  const items = all.slice(0, Math.min(count, all.length))

  if (items.length === 0) return null

  return (
    <section
      className={`${styles.rail} ${className ?? ''}`}
      data-testid="trending-rail"
      aria-labelledby="trending-rail-heading"
    >
      <div className={styles.head}>
        <h2 className={styles.title} id="trending-rail-heading">
          Trends
        </h2>
        <span className={`${styles.status} ${stale ? styles.statusWarn : ''}`} title={isoTitle(trends.calculated_at)}>
          {trendStatusLine(trends)}
        </span>
      </div>
      <ul ref={listRef} className={styles.items}>
        {items.map((item) => {
          const open = item.id === openId
          const meta = trendMetaLine(item)
          const panelId = `trend-panel-${item.id}`
          return (
            <li key={item.id} className={styles.item} data-testid="trending-item" data-open={open || undefined}>
              {open ? (
                <div className={styles.box} data-testid="trending-open">
                  <button
                    type="button"
                    className={styles.boxHead}
                    aria-expanded="true"
                    aria-controls={panelId}
                    onClick={() => setPicked(null)}
                  >
                    <span className={styles.boxTitle}>{item.title_en}</span>
                    <ChevronDown up className={styles.chevUp} />
                  </button>
                  <div id={panelId} className={styles.panel}>
                    <span className={styles.dotsRow}>
                      <span className={styles.dots} aria-hidden="true">
                        {Array.from({ length: MAX_DOTS }, (_, i) => (
                          <span
                            key={i}
                            data-testid="trend-dot"
                            data-on={i < item.independent_sources || undefined}
                            className={`${styles.dot} ${i < item.independent_sources ? styles.dotOn : ''}`}
                          />
                        ))}
                      </span>
                      <span className={styles.boxMeta} title={isoTitle(item.first_seen_at)}>
                        {meta}
                      </span>
                    </span>
                    {item.synthesis ? <p className={styles.synthesis}>{item.synthesis}</p> : null}
                    {(item.articles ?? []).slice(0, MAX_ARTICLES).map((art) => (
                      <Link to={`/a/${art.id}`} className={styles.article} key={`${item.id}-${art.id}`}>
                        <span className={styles.articleTitle}>{art.title_en}</span>
                        <span className={styles.articleSource}>{art.source}</span>
                      </Link>
                    ))}
                  </div>
                </div>
              ) : (
                <TrendRow item={item} onOpen={() => setPicked(item.id)} />
              )}
            </li>
          )
        })}
      </ul>
      {/* Hidden copy of every row, laid out at the rail's own width: useFitCount reads its heights so
          rows that are not rendered can still be measured. Invisible, out of the tab order, no test id. */}
      <ul ref={measureRef} className={styles.measure} aria-hidden="true">
        {all.map((item) => (
          <li key={`measure-${item.id}`} className={styles.item}>
            <TrendRow item={item} onOpen={() => undefined} />
          </li>
        ))}
      </ul>
      <Link ref={footerRef} to="/trending" className={styles.more} data-testid="trending-all">
        All trends
        <ArrowRight className={styles.moreIcon} />
      </Link>
    </section>
  )
}
