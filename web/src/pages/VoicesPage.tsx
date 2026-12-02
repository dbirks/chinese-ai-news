// /voices (OPN-01, D-033 §Voices "1a watermark"): a three-column wall of quote cards — a sentence in the
// author's own words, the huge faint ” behind it, then "— Author", their role and the title with a red arrow.
// Only a verbatim `pull_quote` may be drawn as a quote; without one the card shows the first summary bullet
// in the same italic voice but with no quote mark and no watermark, because a summary is not a quotation.
// Filters keep living in the URL exactly as on /latest and /top (UX-05); the card is one link to the article.
import { bylineName } from '../lib/byline'
import { Link, useSearchParams } from 'react-router'
import type { StoryCard } from '../api/types'
import { feedParams, filterQuery, getVoices, hasActiveFilters, useFeed } from '../api/feeds'
import { FeedState, LoadMore } from '../components/feed/LoadMore'
import { ArrowRight } from '../components/icons/ArrowRight'
import { PageBand } from '../components/PageBand'
import { SkeletonBar } from '../components/skeleton'
import styles from './VoicesPage.module.css'

const trim = (value: string | null | undefined): string | null => {
  const t = (value ?? '').trim()
  return t === '' ? null : t
}

/** The verbatim sentence we may present as a quotation (null until the pipeline made one). */
export function quoteText(story: StoryCard): string | null {
  return trim(story.pull_quote)
}

/** With no pull quote: the first TL;DR bullet, shown as a summary rather than a quotation. */
export function summaryText(story: StoryCard): string | null {
  return trim(story.teaser?.[0])
}

/** Attribution line "— Name"; an unattributed piece is credited to the source that published it. */
export function authorLine(story: StoryCard): string | null {
  const author = bylineName(story.author) ?? trim(story.source?.name)
  return author ? `— ${author}` : null
}

/** The role under the name: the article's own words when it states one, else the source name. */
export function roleLine(story: StoryCard): string | null {
  const role = trim(story.author_role)
  if (role) return role
  // With no stated role the source name is the honest label; when the source *is* the byline
  // (author absent) a second copy of its name would be noise.
  return bylineName(story.author) ? trim(story.source?.name) : null
}

/** One 1a card. The title carries the real link; a stretched pseudo-element makes the whole card clickable. */
function VoiceCard({ story }: { story: StoryCard }) {
  const quote = quoteText(story)
  const summary = quote === null ? summaryText(story) : null
  const author = authorLine(story)
  const role = roleLine(story)
  return (
    <article className={styles.card} data-testid={`voice-card-${story.id}`}>
      {quote !== null ? (
        <span className={styles.mark} data-testid={`voice-mark-${story.id}`} aria-hidden="true">
          &rdquo;
        </span>
      ) : null}
      {quote !== null ? (
        <p className={styles.quote} data-testid={`voice-quote-${story.id}`}>
          {quote}
        </p>
      ) : summary !== null ? (
        <>
          {/* the words from the reading page's TL;DR: this line is our summary, not the author's sentence */}
          <span className={styles.kindLabel}>In short</span>
          <p className={styles.quote} data-testid={`voice-summary-${story.id}`}>
            {summary}
          </p>
        </>
      ) : null}
      <span className={styles.spacer} />
      <div className={styles.byline}>
        {author !== null ? (
          <span className={styles.author} data-testid={`voice-author-${story.id}`}>
            {author}
          </span>
        ) : null}
        {role !== null ? <span className={styles.role}>{role}</span> : null}
        <h2 className={styles.title}>
          {/* A verbatim quote travels with the click as router state (never in the URL): the reading
              page pulses that sentence where it sits. A summary card hands over nothing. */}
          <Link
            to={`/a/${story.id}`}
            state={quote === null ? null : { highlightQuote: quote }}
            className={styles.titleLink}
            data-testid={`voice-link-${story.id}`}
          >
            {story.title_en}
            <ArrowRight className={styles.arrow} />
          </Link>
        </h2>
      </div>
    </article>
  )
}

const VOICE_SKELETON_QUOTES = [
  ['94%', '90%', '62%'],
  ['92%', '96%', '54%'],
  ['90%', '84%', '48%'],
  ['95%', '88%', '60%'],
  ['91%', '93%', '50%'],
  ['94%', '82%', '56%'],
]

function VoicesSkeleton() {
  return (
    <div className={styles.grid} data-testid="feed-loading" aria-busy="true">
      <span className="visually-hidden">Loading voices…</span>
      {VOICE_SKELETON_QUOTES.map((lines, i) => (
        <div className={styles.skeletonCard} key={i}>
          <div className={styles.skeletonLines}>
            {lines.map((w, j) => (
              <SkeletonBar key={j} width={w} fontSize={22} lineHeight={1.35} className={styles.skQuote} />
            ))}
          </div>
          <span className={styles.spacer} />
          <div className={styles.byline}>
            <SkeletonBar width="46%" fontSize={14} lineHeight={1.3} />
            <SkeletonBar width="58%" fontSize={13} lineHeight={1.3} />
            <div className={styles.skeletonTitle}>
              <SkeletonBar width="92%" fontSize={15} lineHeight={1.35} />
              <SkeletonBar width="64%" fontSize={15} lineHeight={1.35} />
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}

/**
 * /voices (OPN-01): essays, opinion, interviews and personal writing. Arguments stay attributed —
 * every card carries a byline, and nothing is drawn as a quotation unless the pipeline took the
 * sentence verbatim from the published translation.
 */
export function VoicesPage() {
  const [searchParams] = useSearchParams()
  const query = filterQuery(searchParams)
  const feed = useFeed((cursor) => getVoices({ ...feedParams(searchParams), cursor }), query)

  return (
    <div className={styles.page} data-testid="voices-page">
      <PageBand title="Voices" sub="Essays, opinion, interviews, and personal writing." />
      <div className={styles.body}>
        <FeedState loading={feed.loading} error={feed.error} onRetry={feed.retry} skeleton={<VoicesSkeleton />}>
          {feed.items.length === 0 ? (
            <p className={styles.empty} data-testid="feed-empty">
              {hasActiveFilters(searchParams)
                ? 'Nothing matches these filters.'
                : 'No new voices yet. Sources are checked about every hour.'}
            </p>
          ) : (
            <>
              <div className={styles.grid} data-testid="voice-grid">
                {feed.items.map((story) => (
                  <VoiceCard key={story.id} story={story} />
                ))}
              </div>
              <div className={styles.pager}>
                <LoadMore
                  cursor={feed.cursor}
                  loading={feed.settled?.status === 'loading'}
                  onLoadMore={feed.loadMore}
                />
              </div>
            </>
          )}
        </FeedState>
      </div>
    </div>
  )
}
