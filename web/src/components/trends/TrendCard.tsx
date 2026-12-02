// TrendCard: the detail for ONE trend, as drawn in the D-034 "Stories · A" prototype — the label box
// and the evidence line, the big serif title with its Chinese line under it, the synthesis in full, a
// coverage timeline and the articles behind it (TREND-01/06/07, AC-12). Theme items (`cluster_id` null,
// which is everything the 72 h + 7-day snapshot carries) show only the label the pipeline gave them;
// an event cluster additionally says what kind it is and how far the confirmation got (TREND-05).
// The card carries the item id so `/trending#<id>` still lands.
import { Link } from 'react-router'
import type { TrendItem } from '../../api/types'
import { isoTitle, parseISO, relativeAge } from '../../lib/time'
import { TREND_LABELS } from '../home/TrendingRail'
import { CoverageTimeline } from './CoverageTimeline'
import styles from './trends.module.css'

const WEEKDAY = new Intl.DateTimeFormat(undefined, { weekday: 'short' })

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

/** The one-line evidence the design prints after the label box. */
export function trendEvidenceLine(item: TrendItem): string {
  const sources = item.independent_sources
  const articles = (item.articles ?? []).length
  return (
    `first seen ${relativeAge(item.first_seen_at)} · ` +
    `${sources} independent source${sources === 1 ? '' : 's'} · ` +
    `${articles} article${articles === 1 ? '' : 's'}`
  )
}

/** The label word in the design's boxed mono type; an unknown code stays readable, never dropped. */
export function trendLabelWord(label: TrendItem['label'] | string): string | null {
  const word = TREND_LABELS[label as TrendItem['label']] ?? String(label ?? '').replace(/_/g, ' ').trim()
  return word === '' ? null : word
}

/** "Lab blog · Fri" — the source and the day it published, exact time in the tooltip. */
function articleMeta(article: TrendItem['articles'][number]): { text: string; title?: string } {
  const at = parseISO(article.published_at)
  const day = at ? ` · ${WEEKDAY.format(at)}` : ''
  return { text: `${article.source}${day}`, title: isoTitle(article.published_at) }
}

export function TrendCard({ item }: { item: TrendItem }) {
  // A theme (cluster_id null) is a generated synthesis over several sources: it has no event kind and
  // no confirmation state to print, so only the label box shows (owner D-034).
  const theme = item.cluster_id == null
  const label = trendLabelWord(item.label)
  const articles = item.articles ?? []

  return (
    <article className={styles.card} id={item.id} data-testid="trend-card" aria-labelledby={`trend-${item.id}`}>
      <div className={styles.head}>
        {label ? (
          <span className={styles.labelChip} data-testid={`trend-label-${item.id}`}>
            {label}
          </span>
        ) : null}
        {theme ? null : (
          <>
            <span className={styles.kindChip} data-testid={`trend-kind-${item.id}`}>
              {KIND_LABEL[item.kind] ?? item.kind}
            </span>
            <span className={styles.confirmChip} data-testid={`trend-confirmation-${item.id}`}>
              {confirmationWords(item.confirmation)}
            </span>
          </>
        )}
        <span className={styles.evidence} title={isoTitle(item.first_seen_at)}>
          {trendEvidenceLine(item)}
        </span>
      </div>

      <h2 className={styles.title} id={`trend-${item.id}`}>
        <span className={styles.titleEn}>{item.title_en}</span>
        {item.title_zh ? (
          <span className={styles.titleZh} lang="zh-Hans">
            {item.title_zh}
          </span>
        ) : null}
      </h2>

      {item.synthesis ? (
        <p className={styles.synthesis}>{item.synthesis}</p>
      ) : (
        <p className={styles.noSynthesis} data-testid={`trend-no-synthesis-${item.id}`}>
          Summary unavailable — here are the sources.
        </p>
      )}

      <CoverageTimeline articles={articles} testId={`trend-timeline-${item.id}`} />

      {articles.length > 0 ? (
        <ul className={styles.articles} data-testid={`trend-articles-${item.id}`}>
          {articles.map((article) => {
            const meta = articleMeta(article)
            return (
              <li className={styles.article} key={`${item.id}-${article.id}`}>
                <Link className={styles.articleTitle} to={`/a/${article.id}`}>
                  {article.title_en}
                </Link>
                <span className={styles.articleMeta} title={meta.title}>
                  {meta.text}
                </span>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className={styles.noArticles}>No eligible supporting articles are published for this trend yet.</p>
      )}
    </article>
  )
}
