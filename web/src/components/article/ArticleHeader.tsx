// Article masthead (READ-01.1–4, UX-04, PROV-03): titles, form/opinion labels, who/when,
// the original-source link, and the reading mode with the reason a fuller mode is unavailable.
import { Link } from 'react-router'
import type { ArticleView, Mode } from '../../api/types'
import { SECTION_NAMES } from '../../api/feeds'
import { dateHHMM, isoTitle, parseISO, shortDate } from '../../lib/time'
import styles from './article.module.css'

/** Reader-facing mode labels (READ-01.4); the badge never rests on colour alone. */
export const READING_MODE_LABELS: Record<Mode, string> = {
  link_only: 'Link only',
  summary_only: 'Summary only',
  excerpt: 'Excerpt + translation',
  full: 'Full translation',
}

const OPINION_FORMS = ['opinion', 'interview']

export function articleDomain(url: string | null): string {
  if (!url) return ''
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

function capitalize(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text
}

export interface ArticleHeaderProps {
  article: ArticleView
}

export function ArticleHeader({ article }: ArticleHeaderProps) {
  const forms = article.forms ?? []
  const opinionForms = forms.filter((form) => OPINION_FORMS.includes(form))
  const otherForms = forms.filter((form) => !OPINION_FORMS.includes(form))
  const sectionName = article.section ? SECTION_NAMES[article.section] ?? article.section : null
  const domain = articleDomain(article.original_url)

  const published = article.published_at
  const publishedYear = parseISO(published)?.getUTCFullYear() ?? null
  const publishedText = article.is_archival
    ? `Archive · first published ${publishedYear ?? 'year unknown'}`
    : `published ${published ? dateHHMM(published) : 'date unknown'}`

  const mode = article.reading?.mode ?? article.mode
  const reason = article.reading?.reason ?? ''
  const withheld = mode === 'link_only' || mode === 'summary_only'
  const reasonText = reason
    ? withheld
      ? `Why there is no more text here: ${capitalize(reason)}`
      : capitalize(reason).replace(/\.?\s*$/, '.')
    : null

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
        {otherForms.length > 0 ? <span className={styles.kickerForms}> · {otherForms.join(', ')}</span> : null}
        {opinionForms.map((form) => (
          <span className={styles.formChip} key={form} data-testid={`form-chip-${form}`}>
            {form}
          </span>
        ))}
      </p>

      <h1 className={styles.title} data-testid="article-title" id="article-title">
        {article.title_en}
      </h1>
      {article.title_zh ? (
        <p className={styles.titleZh} lang="zh-Hans">
          {article.title_zh}
        </p>
      ) : null}

      <p className={styles.meta} data-testid="article-meta">
        <span>{article.source?.name ?? 'Unknown source'}</span>
        <span aria-hidden="true">{' · '}</span>
        <span>{article.author ?? 'author unknown'}</span>
        <span aria-hidden="true">{' · '}</span>
        <span title={isoTitle(published)}>{publishedText}</span>
        <span aria-hidden="true">{' · '}</span>
        <span title={isoTitle(article.discovered_at)}>
          found {article.discovered_at ? shortDate(article.discovered_at) : 'date unknown'}
        </span>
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

      <p className={styles.modeLine} data-testid="mode-line">
        <span className={styles.badge} data-testid="mode-badge">
          {READING_MODE_LABELS[mode] ?? 'Unknown mode'}
        </span>
        {reasonText ? <span className={styles.reason}>{reasonText}</span> : null}
      </p>
    </header>
  )
}
