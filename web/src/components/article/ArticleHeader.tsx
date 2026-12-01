// The article header band (D-033; READ-01, OPN-02, UX-04): a full-width black band, headline left,
// "In short" right. The kicker names the section and the form; the Chinese title underneath is the
// model's word split (`title_gloss`), hoverable word by word, and the byline is author · source ·
// published time. Right column: the TL;DR claims as a list plus the author's own caveat, and one
// mono line built only from real fields — reading mode, review result and word count.
// No reading-mode badge, no invented bio, no invented translation of the headline.
import { bylineName } from '../../lib/byline'
import type { ArticleView, Mode } from '../../api/types'
import { SECTION_NAMES } from '../../api/feeds'
import { hhmm, isoTitle, shortDate } from '../../lib/time'
import { Tldr } from './Tldr'
import { TitleGloss } from './TitleGloss'
import styles from './article.module.css'

const MODE_LABELS: Record<Mode, string> = {
  full: 'Full translation',
  excerpt: 'Excerpt',
  summary_only: 'Summary only',
  link_only: 'Link only',
}

/** Steady reading pace for English prose; rounded down to a whole minute, never below one. */
const WORDS_PER_MINUTE = 220

export function articleDomain(url: string | null): string {
  if (!url) return ''
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

/** Words of published English text — the only basis for a "min read" figure. */
export function readingMinutes(article: ArticleView): number | null {
  const words = (article.reading?.segments ?? []).reduce((total, segment) => {
    const text = (segment.en ?? '').trim()
    return total + (text ? text.split(/\s+/).length : 0)
  }, 0)
  if (words < 60) return null // shorter than a minute of reading: no number to show
  return Math.max(1, Math.round(words / WORDS_PER_MINUTE))
}

/** "Full translation · reviewed · 6 min read" — only the parts the record actually supports. */
export function readingFacts(article: ArticleView): string {
  const parts: string[] = []
  const mode = article.reading?.mode ?? article.mode
  const modeLabel = MODE_LABELS[mode] ?? MODE_LABELS.link_only
  parts.push(modeLabel)
  const review = article.provenance?.translation?.review ?? null
  if (review) parts.push(review.reviewer_kind === 'human' ? 'checked by an editor' : 'reviewed')
  const minutes = readingMinutes(article)
  if (minutes) parts.push(`${minutes} min read`)
  return parts.join(' · ')
}

/**
 * Byline date: the source's own publication time when the record has one. An article that arrived
 * without one is introduced as "found …" — the page never prints "unknown".
 */
export function bylineDate(article: ArticleView): { text: string; stamp: string | null } {
  const published = article.published_at
  const year = published ? new Date(published).getUTCFullYear() : null
  if (article.is_archival) {
    return { text: `Archive · first published ${year ?? 'year not given'}`, stamp: published }
  }
  if (published) {
    const time = hhmm(published)
    return { text: time ? `${shortDate(published)} · ${time}` : shortDate(published), stamp: published }
  }
  return { text: `found ${shortDate(article.discovered_at)}`, stamp: article.discovered_at }
}

export interface ArticleHeaderProps {
  article: ArticleView
}

export function ArticleHeader({ article }: ArticleHeaderProps) {
  const sectionName = article.section ? SECTION_NAMES[article.section] ?? article.section : null
  const form = article.forms?.[0] ? article.forms[0].charAt(0).toUpperCase() + article.forms[0].slice(1) : null
  const byline = bylineDate(article)
  const facts = readingFacts(article)

  return (
    <header className={styles.band} data-testid="article-header">
      <div className={styles.bandInner}>
        <div className={styles.headMain}>
          <p className={styles.kicker} data-testid="article-kicker">
            {sectionName ?? article.topics?.[0]?.replace(/_/g, ' ') ?? 'Article'}
            {form ? (
              <>
                <span aria-hidden="true">{' · '}</span>
                <span data-testid={`form-label-${article.forms[0]}`}>{form}</span>
              </>
            ) : null}
          </p>

          <h1 className={styles.title} data-testid="article-title" id="article-title">
            {article.title_en}
          </h1>

          <TitleGloss gloss={article.title_gloss} titleZh={article.title_zh} />

          <p className={styles.meta} data-testid="article-meta">
            {bylineName(article.author) ? (
              <>
                <span>{bylineName(article.author)}</span>
                <span aria-hidden="true">{' · '}</span>
              </>
            ) : null}
            <span>{article.source?.name ?? 'Unknown source'}</span>
            <span aria-hidden="true">{' · '}</span>
            <span title={isoTitle(byline.stamp)}>{byline.text}</span>
          </p>
        </div>

        <div className={styles.headAside}>
          <Tldr
            tldr={article.tldr}
            annotations={article.annotations ?? []}
            articleId={article.id}
          />
          {facts ? (
            <p className={styles.facts} data-testid="reading-facts">
              {facts}
            </p>
          ) : null}
        </div>
      </div>
    </header>
  )
}
