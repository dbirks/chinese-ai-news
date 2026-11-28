// TrendCard: one trend from the snapshot, with its evidence line and the articles behind it
// (TREND-01/07, AC-12). The card carries the item id so `/trending#<id>` from the home strip lands here.
import { Link } from 'react-router'
import type { TrendItem } from '../../api/types'
import { isoTitle, relativeAge, shortDate } from '../../lib/time'
import styles from './trends.module.css'

const KIND_LABEL: Record<string, string> = {
  event: 'Event',
  topic: 'Topic',
  discussion: 'Debate',
}

const LABEL_CHIP: Record<string, { text: string; className: string }> = {
  emerging: { text: 'Emerging signal', className: 'chipWarn' },
  single_source: { text: 'Single source', className: 'chipWarn' },
  renewed_discussion: { text: 'Renewed discussion', className: 'chipAlt' },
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

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

function ageOrUnknown(iso: string | null): string {
  const age = relativeAge(iso)
  return age === 'date unknown' ? 'unknown' : age
}

export function TrendCard({ item }: { item: TrendItem }) {
  const kind = KIND_LABEL[item.kind] ?? item.kind
  const label = LABEL_CHIP[item.label] ?? null
  const articles = item.articles ?? []

  return (
    <article className={styles.card} id={item.id} data-testid="trend-card" aria-labelledby={`trend-${item.id}`}>
      <div className={styles.rail}>
        <span className={styles.rank} aria-hidden="true">
          {String(item.rank).padStart(2, '0')}
        </span>
        <span className="visually-hidden">Rank {item.rank}</span>
      </div>

      <div className={styles.body}>
        <div className={styles.chips}>
          <span className={styles.kind} data-testid={`trend-kind-${item.id}`}>
            {kind}
          </span>
          {label ? (
            <span className={styles[label.className]} data-testid={`trend-label-${item.id}`}>
              {label.text}
            </span>
          ) : null}
          <span className={styles.confirm} data-testid={`trend-confirmation-${item.id}`}>
            {confirmationWords(item.confirmation)}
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

        <p className={styles.evidence} title={isoTitle(item.last_seen_at)}>
          {plural(item.independent_sources, 'independent source')} · {plural(item.total_mentions, 'mention')} · first
          seen {ageOrUnknown(item.first_seen_at)} · latest {ageOrUnknown(item.last_seen_at)}
        </p>

        {articles.length > 0 ? (
          <ul className={styles.articles} data-testid={`trend-articles-${item.id}`}>
            {articles.map((article) => (
              <li className={styles.article} key={`${item.id}-${article.id}`}>
                <Link className={styles.articleTitle} to={`/a/${article.id}`}>
                  {article.title_en}
                </Link>
                <span className={styles.articleMeta}>
                  {article.source} · {article.published_at ? shortDate(article.published_at) : 'unknown date'}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className={styles.noArticles}>No eligible supporting articles are published for this trend yet.</p>
        )}
      </div>
    </article>
  )
}
