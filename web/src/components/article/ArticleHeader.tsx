// Article masthead (READ-01.1–4, UX-04, OPN-02): section kicker with the opinion/interview flag,
// the headline, who wrote it where and when, and the link to the original.
import { Link } from 'react-router'
import type { ArticleView } from '../../api/types'
import { SECTION_NAMES } from '../../api/feeds'
import { isoTitle, parseISO, shortDate } from '../../lib/time'
import styles from './article.module.css'

const OPINION_FORMS = ['opinion', 'interview']

export function articleDomain(url: string | null): string {
  if (!url) return ''
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

export interface ArticleHeaderProps {
  article: ArticleView
}

export function ArticleHeader({ article }: ArticleHeaderProps) {
  const opinionForms = (article.forms ?? []).filter((form) => OPINION_FORMS.includes(form))
  const sectionName = article.section ? SECTION_NAMES[article.section] ?? article.section : null
  const domain = articleDomain(article.original_url)

  const published = article.published_at
  const publishedYear = parseISO(published)?.getUTCFullYear() ?? null
  // A missing publication date is stated as "found …" — the record never claims "unknown".
  const publishedText = article.is_archival
    ? `Archive · first published ${publishedYear ?? 'year not given'}`
    : published
      ? `published ${shortDate(published)}`
      : `found ${shortDate(article.discovered_at)}`
  const stamp = published ?? article.discovered_at

  return (
    <header className={styles.header} data-testid="article-header">
      <p className={styles.kicker}>
        {sectionName ? (
          <Link to={`/latest?section=${article.section}`} className={styles.kickerLink}>
            {sectionName}
          </Link>
        ) : (
          <span>{article.topics?.[0]?.replace(/_/g, ' ') ?? 'Article'}</span>
        )}
        {opinionForms.map((form) => (
          <span className={styles.formChip} key={form} data-testid={`form-chip-${form}`}>
            {form}
          </span>
        ))}
      </p>

      <h1 className={styles.title} data-testid="article-title" id="article-title">
        {article.title_en}
      </h1>

      <p className={styles.meta} data-testid="article-meta">
        <span>{article.source?.name ?? 'Unknown source'}</span>
        {article.author ? (
          <>
            <span aria-hidden="true">{' · '}</span>
            <span>{article.author}</span>
          </>
        ) : null}
        <span aria-hidden="true">{' · '}</span>
        <span title={isoTitle(stamp)}>{publishedText}</span>
      </p>

      <p className={styles.originalRow}>
        <a
          className={styles.original}
          href={article.original_url}
          target="_blank"
          rel="noopener noreferrer"
          data-testid="original-link"
        >
          Read the original <span aria-hidden="true">↗</span>
        </a>
        {domain ? <span className={styles.originalHost}>{domain}</span> : null}
      </p>
    </header>
  )
}
