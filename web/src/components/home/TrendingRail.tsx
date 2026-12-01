import { Link } from 'react-router'
import type { TrendBlock } from '../../api/types'
import { dateHHMM, hhmm, isoTitle } from '../../lib/time'
import styles from './TrendingRail.module.css'

/** Four on desktop and tablet; the phone CSS hides the fourth, so the column stays short (D-032 §3–4). */
const MAX_ITEMS = 4

/** What the block is, in one short line: fresh time, stale warning, or an honest "quiet". */
export function trendStatusLine(trends: TrendBlock): string {
  if (trends.status === 'never') return 'no trends yet'
  if (trends.status === 'empty') return 'quiet: nothing is trending in monitored sources'
  if (trends.status === 'stale' || trends.stale) return `stale · last updated ${dateHHMM(trends.calculated_at)}`
  if (trends.items.length === 0) return 'quiet: nothing is trending in monitored sources'
  return `updated ${hhmm(trends.calculated_at)}`
}

/**
 * Trending rail in the home page's right column (handoff D-032 §3): a mono header row with the
 * status on the same line, over a 2px rule, then up to four plain items. A count and a kind say what
 * the block is — no "single source" / "emerging signal" badges, which the owner took out.
 */
export function TrendingRail({ trends, className }: { trends: TrendBlock; className?: string }) {
  const items = (trends.items ?? []).slice(0, MAX_ITEMS)
  const stale = trends.status === 'stale' || trends.stale
  return (
    <section
      className={`${styles.rail} ${className ?? ''}`}
      data-testid="trending-rail"
      aria-labelledby="trending-rail-heading"
    >
      <div className={styles.head}>
        <h2 className={styles.title} id="trending-rail-heading">
          Trending
        </h2>
        <span className={`${styles.status} ${stale ? styles.statusWarn : ''}`} title={isoTitle(trends.calculated_at)}>
          {trendStatusLine(trends)}
        </span>
      </div>
      {items.length > 0 ? (
        <ul className={styles.items}>
          {items.map((item) => (
            <li className={styles.item} key={item.id} data-testid="trending-item">
              <Link to={`/trending#${item.id}`} className={styles.itemTitle}>
                {item.title_en}
              </Link>
              <span className={styles.itemMeta}>
                {item.independent_sources} source{item.independent_sources === 1 ? '' : 's'} · {item.kind}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}
