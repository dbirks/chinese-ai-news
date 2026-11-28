import { Link } from 'react-router'
import type { TrendBlock } from '../../api/types'
import { dateHHMM, hhmm, isoTitle } from '../../lib/time'
import styles from './TrendingStrip.module.css'

const CHIP: Record<string, string> = { emerging: 'emerging signal', single_source: 'single source' }

function statusLine(trends: TrendBlock): string {
  if (trends.status === 'never') return 'no trends yet'
  if (trends.status === 'empty') return 'quiet: nothing is trending in monitored sources'
  if (trends.status === 'stale' || trends.stale) return `stale · last updated ${dateHHMM(trends.calculated_at)}`
  if (trends.items.length === 0) return 'quiet: nothing is trending in monitored sources'
  return `monitored sources · updated ${hhmm(trends.calculated_at)}`
}

/** Trending band under the top pick (list style from design 6b). */
export function TrendingStrip({ trends }: { trends: TrendBlock }) {
  const items = trends.items ?? []
  const stale = trends.status === 'stale' || trends.stale
  return (
    <section className={styles.strip} data-testid="trending-strip">
      <div className={styles.head}>
        <h2 className={styles.title}>Trending</h2>
        <span
          className={`${styles.status} ${stale ? styles.statusWarn : ''}`}
          title={isoTitle(trends.calculated_at)}
        >
          {statusLine(trends)}
        </span>
      </div>
      {items.length > 0 && (
        <ul className={styles.items}>
          {items.map((item) => {
            const chip = CHIP[item.label]
            return (
              <li className={styles.item} key={item.id} data-testid="trending-item">
                <Link to={`/trending#${item.id}`} className={styles.itemTitle}>
                  {item.title_en}
                </Link>
                <span className={styles.itemMeta}>
                  <span>
                    {item.kind} · {item.independent_sources} independent source
                    {item.independent_sources === 1 ? '' : 's'}
                  </span>
                  {chip ? <span className={styles.chip}>{chip}</span> : null}
                </span>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
