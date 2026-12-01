import { useState } from 'react'
import { Link } from 'react-router'
import type { TrendBlock, TrendItem } from '../../api/types'
import { dateHHMM, hhmm, isoTitle, relativeAge } from '../../lib/time'
import { ChevronDown } from './Icons'
import styles from './TrendingRail.module.css'

/** Four items on desktop and phone alike (D-033 home, prototype `trends`). */
const MAX_ITEMS = 4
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

/** What the block is, in one short line: fresh time, stale warning, or an honest "quiet". */
export function trendStatusLine(trends: TrendBlock): string {
  if (trends.status === 'never') return 'no trends yet'
  if (trends.status === 'empty') return 'quiet: nothing is trending in monitored sources'
  if (trends.status === 'stale' || trends.stale) return `stale · last updated ${dateHHMM(trends.calculated_at)}`
  if (trends.items.length === 0) return 'quiet: nothing is trending in monitored sources'
  return `updated ${hhmm(trends.calculated_at)}`
}

/**
 * Trends in the home page's right column (D-033): a mono header row with the update time over a 2px
 * rule, then up to four items where exactly one is open. Clicking a closed row opens it and closes
 * the other; clicking the open one closes it; the first is open on load. The open item is a black box
 * that bleeds past the column: title, one dot per independent source, the synthesis (only when the
 * pipeline made one) and up to three articles. `/trending` stays an unlinked URL (DECISIONS D-033).
 */
export function TrendingRail({ trends, className }: { trends: TrendBlock; className?: string }) {
  const items = (trends.items ?? []).slice(0, MAX_ITEMS)
  const stale = trends.status === 'stale' || trends.stale
  // undefined = "untouched", which means the first item is open; null = the reader closed it.
  const [picked, setPicked] = useState<string | null | undefined>(undefined)
  const openId = picked === undefined ? (items[0]?.id ?? null) : picked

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
      {items.length > 0 ? (
        <ul className={styles.items}>
          {items.map((item) => {
            const open = item.id === openId
            const meta = trendMetaLine(item)
            const panelId = `trend-panel-${item.id}`
            return (
              <li className={styles.item} key={item.id} data-testid="trending-item" data-open={open || undefined}>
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
                      {item.synthesis ? (
                        <p className={styles.synthesis}>{item.synthesis}</p>
                      ) : null}
                      {(item.articles ?? []).slice(0, MAX_ARTICLES).map((art) => (
                        <Link to={`/a/${art.id}`} className={styles.article} key={`${item.id}-${art.id}`}>
                          <span className={styles.articleTitle}>{art.title_en}</span>
                          <span className={styles.articleSource}>{art.source}</span>
                        </Link>
                      ))}
                    </div>
                  </div>
                ) : (
                  <button
                    type="button"
                    className={styles.row}
                    aria-expanded="false"
                    onClick={() => setPicked(item.id)}
                  >
                    <span className={styles.rowText}>
                      <span className={styles.rowTitle}>{item.title_en}</span>
                      <span className={styles.rowMeta} title={isoTitle(item.first_seen_at)}>
                        {meta}
                      </span>
                    </span>
                    <ChevronDown className={styles.chev} />
                  </button>
                )}
              </li>
            )
          })}
        </ul>
      ) : null}
    </section>
  )
}
