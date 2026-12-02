// TrendCard: the detail half of /trending, to the D-036 handoff §5.2 — a red kicker ("Established ·
// first seen 3 days ago") instead of the old boxed chips and evidence line, the big serif title with its
// Chinese line under it, one dot per independent source over the source count, the synthesis in full, the
// coverage timeline and the articles behind it (TREND-01/06/07, AC-12). Theme items (`cluster_id` null,
// which is everything the current snapshot carries) show the label word alone; an event cluster additionally
// says what kind it is and how far the confirmation got (TREND-05). The card carries the item id so
// `/trending#<id>` still lands, and the page renders it both in the split pane and inside an open phone row.
import { Link } from 'react-router'
import type { TrendItem } from '../../api/types'
import { isoTitle, parseISO, shortDate } from '../../lib/time'
import { TREND_LABELS } from '../home/TrendingRail'
import { CoverageTimeline } from './CoverageTimeline'
import styles from './trends.module.css'

const WEEKDAY = new Intl.DateTimeFormat(undefined, { weekday: 'short' })

/** One dot per independent source, six at most (the list and the home rail draw the same dots). */
const MAX_DOTS = 6

const KIND_LABEL: Record<string, string> = {
  event: 'Event',
  topic: 'Topic',
  discussion: 'Debate',
}

// The API keeps `confirmation` as free text on a rumor-shaped scale; known codes get words a
// reader can parse (TREND-05/06), anything else is printed verbatim rather than guessed at.
const CONFIRMATION_WORDS: Record<string, string> = {
  primary_announcement: 'Primary announcement',
  independently_reported: 'Independently reported',
  unconfirmed: 'Unconfirmed',
  rumor: 'Rumor',
  unknown: 'Confirmation unknown',
}

export function confirmationWords(confirmation: string): string {
  const known = CONFIRMATION_WORDS[confirmation]
  if (known) return known
  return confirmation.trim() === '' ? 'Confirmation unknown' : confirmation
}

/** "3 days ago" / "12 hours ago" in words (the design's kicker), a plain date once it is a week old. */
function ageInWords(iso: string, now: Date): string {
  const at = parseISO(iso)!
  const minutes = Math.max(0, Math.floor((now.getTime() - at.getTime()) / 60000))
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days} day${days === 1 ? '' : 's'} ago`
  return shortDate(iso, now)
}

/** "{Label} · first seen {age} ago" — the design's kicker. Drops the half it hasn't got. */
export function trendKicker(item: TrendItem, now: Date = new Date()): string {
  const bits: string[] = []
  const label = trendLabelWord(item.label)
  if (label) bits.push(label)
  if (parseISO(item.first_seen_at)) bits.push(`first seen ${ageInWords(item.first_seen_at!, now)}`)
  return bits.join(' · ')
}

/** The label word the kicker opens with; an unknown code stays readable, never dropped. */
export function trendLabelWord(label: TrendItem['label'] | string): string | null {
  const word = TREND_LABELS[label as TrendItem['label']] ?? String(label ?? '').replace(/_/g, ' ').trim()
  return word === '' ? null : word
}

/** "Sample Engineer Notes · Fri" — the source and the day it published, exact time in the tooltip. */
function articleMeta(article: TrendItem['articles'][number]): { text: string; title?: string } {
  const at = parseISO(article.published_at)
  const day = at ? ` · ${WEEKDAY.format(at)}` : ''
  return { text: `${article.source}${day}`, title: isoTitle(article.published_at) }
}

export function TrendCard({ item }: { item: TrendItem }) {
  // A theme (cluster_id null) is a generated synthesis over several sources: it has no event kind and
  // no confirmation state to print, so only the kicker shows (owner D-034).
  const theme = item.cluster_id == null
  const articles = item.articles ?? []
  const sources = item.independent_sources
  const kicker = trendKicker(item)

  return (
    <article className={styles.card} id={item.id} data-testid="trend-card" aria-labelledby={`trend-${item.id}`}>
      <div className={styles.head}>
        {kicker === '' ? null : (
          <span className={styles.kicker} data-testid={`trend-kicker-${item.id}`} title={isoTitle(item.first_seen_at)}>
            {kicker}
          </span>
        )}
        {theme ? null : (
          <span className={styles.clusterBits}>
            <span className={styles.kindChip} data-testid={`trend-kind-${item.id}`}>
              {KIND_LABEL[item.kind] ?? item.kind}
            </span>
            <span className={styles.confirmChip} data-testid={`trend-confirmation-${item.id}`}>
              {confirmationWords(item.confirmation)}
            </span>
          </span>
        )}
      </div>

      <h2 className={styles.title} id={`trend-${item.id}`}>
        <span className={styles.titleEn}>{item.title_en}</span>
        {item.title_zh ? (
          <span className={styles.titleZh} lang="zh-Hans">
            {item.title_zh}
          </span>
        ) : null}
      </h2>

      <span className={styles.sources} data-testid={`trend-sources-${item.id}`}>
        <span className={styles.dots} aria-hidden="true">
          {Array.from({ length: MAX_DOTS }, (_, i) => (
            <span key={i} className={`${styles.dot} ${i < sources ? styles.dotOn : ''}`} />
          ))}
        </span>
        <span className={styles.sourcesMeta}>
          {sources} independent source{sources === 1 ? '' : 's'}
        </span>
      </span>

      {item.synthesis ? (
        <p className={styles.synthesis}>{item.synthesis}</p>
      ) : (
        <p className={styles.noSynthesis} data-testid={`trend-no-synthesis-${item.id}`}>
          Summary unavailable — here are the sources.
        </p>
      )}

      <CoverageTimeline articles={articles} testId={`trend-timeline-${item.id}`} />

      {articles.length > 0 ? (
        <div className={styles.arts} data-testid={`trend-articles-${item.id}`}>
          <span className={styles.artsHead}>Articles in this trend</span>
          <ul className={styles.artList}>
            {articles.map((article) => {
              const meta = articleMeta(article)
              return (
                <li className={styles.art} key={`${item.id}-${article.id}`}>
                  <Link className={styles.artLink} to={`/a/${article.id}`}>
                    <span className={styles.artTitle}>{article.title_en}</span>
                    <span className={styles.artMeta} title={meta.title}>
                      {meta.text}
                    </span>
                  </Link>
                </li>
              )
            })}
          </ul>
        </div>
      ) : (
        <p className={styles.noArticles}>No eligible supporting articles are published for this trend yet.</p>
      )}
    </article>
  )
}
