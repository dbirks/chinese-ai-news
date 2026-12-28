// Coverage timeline for one trend (D-034 "Stories · A"): a horizontal track with one dot per article
// placed by its published time across the span from the first article to the latest, day dividers and
// day names underneath in the reader's own time zone. The drawing is decorative — the visually-hidden
// summary says what it shows, and every dot keeps the article's exact timestamp in its title=.
import type { TrendItem } from '../../api/types'
import { dateHHMM, isoTitle, parseISO } from '../../lib/time'
import styles from './trends.module.css'

/** One day of the span: where its label sits, and whether a divider is drawn there. */
interface DayMark {
  pct: number
  label: string
  divider: boolean
}

export interface Coverage {
  /** Dots in publication order, each with its 0–100 position on the track. */
  dots: { id: string; pct: number; title: string; iso: string | null }[]
  days: DayMark[]
  /** The honest sentence behind the drawing. */
  summary: string
}

const WEEKDAY = new Intl.DateTimeFormat(undefined, { weekday: 'short' })

/** The next local midnight after `time` (DST-safe: it moves the calendar day, not 24 fixed hours). */
function nextDayStart(time: number): number {
  const d = new Date(time)
  d.setHours(0, 0, 0, 0)
  d.setDate(d.getDate() + 1)
  return d.getTime()
}

/**
 * Lay `articles` out on the track: the domain is the first article's time to the latest one, the way
 * the design draws it, so four pieces published inside ninety minutes are spread over the whole line
 * instead of crowding its right edge. A day boundary crossed inside that span gets a divider and a
 * name; the first day is named where the span starts. Returns null when nothing has a published time
 * (or when there is a single article at a single instant and the line would say nothing).
 */
export function coverageOf(articles: TrendItem['articles']): Coverage | null {
  const placed = articles
    .map((article) => ({ article, at: parseISO(article.published_at) }))
    .filter((p): p is { article: TrendItem['articles'][number]; at: Date } => p.at !== null)
    .sort((a, b) => a.at.getTime() - b.at.getTime())
  if (placed.length === 0) return null

  const from = placed[0]!.at.getTime()
  const to = placed[placed.length - 1]!.at.getTime()
  // One article, or several stamped at the same instant: a single dot in the middle.
  const single = to - from <= 0

  // 12px dots stay fully inside the track.
  const pctOf = (time: number): number =>
    single ? 50 : Math.min(99, Math.max(1, ((time - from) / (to - from)) * 98))

  const days: DayMark[] = [{ pct: pctOf(from), label: WEEKDAY.format(new Date(from)), divider: false }]
  for (let day = nextDayStart(from); day <= to; day = nextDayStart(day)) {
    const pct = pctOf(day)
    const label = WEEKDAY.format(new Date(day))
    if (pct < 4) {
      // A midnight right after the first article: no divider hugging the start, and the start is named
      // after the day most of the span belongs to.
      days[days.length - 1] = { pct: days[days.length - 1]!.pct, label, divider: false }
      continue
    }
    // Labels closer than 10% of the track would overprint ("Mon" over "Tue"): the earlier one yields.
    const last = days[days.length - 1]!
    if (pct - last.pct < 10) days[days.length - 1] = { ...last, label: '' }
    days.push({ pct, label, divider: true })
  }

  return {
    dots: placed.map(({ article, at }) => ({
      id: article.id,
      pct: pctOf(at.getTime()),
      title: article.title_en,
      iso: article.published_at,
    })),
    days,
    summary:
      `${placed.length} article${placed.length === 1 ? '' : 's'} between ` +
      `${dateHHMM(placed[0]!.article.published_at)} and ${dateHHMM(placed[placed.length - 1]!.article.published_at)}`,
  }
}

/** The track, its day dividers and the article dots. */
export function CoverageTimeline({ articles, testId }: { articles: TrendItem['articles']; testId: string }) {
  const coverage = coverageOf(articles)
  if (!coverage) return null

  return (
    <div className={styles.timeline} data-testid={testId}>
      <div className={styles.track} aria-hidden="true">
        {coverage.days.map((day, i) =>
          day.divider ? (
            <span key={`d${i}-${day.label}`} className={styles.divider} style={{ left: `${day.pct}%` }} />
          ) : null,
        )}
        <span className={styles.bar} />
        {coverage.dots.map((dot) => (
          <span
            key={dot.id}
            className={styles.tdot}
            style={{ left: `${dot.pct}%` }}
            title={`${dot.title} · ${isoTitle(dot.iso) ?? 'date unknown'}`}
          />
        ))}
      </div>
      <div className={styles.dayLabels} aria-hidden="true">
        {coverage.days.map((day, i) => (
          <span
            key={`l${i}-${day.label}`}
            style={day.pct > 85 ? { right: `${Math.max(0, 100 - day.pct)}%`, transform: 'none' } : { left: `${day.pct}%` }}
          >
            {day.label}
          </span>
        ))}
      </div>
      <span className="visually-hidden">{coverage.summary}.</span>
    </div>
  )
}
