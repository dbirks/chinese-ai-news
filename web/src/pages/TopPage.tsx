import { Link, useSearchParams } from 'react-router'
import { feedParams, filterQuery, getRanked, hasActiveFilters, useFeed } from '../api/feeds'
import { FeedFilters } from '../components/feed/FeedFilters'
import { StoryList } from '../components/feed/StoryList'
import { FeedState, LoadMore } from '../components/feed/LoadMore'
import { useSourceOptions } from '../components/feed/useSourceOptions'
import styles from '../components/feed/feed.module.css'
import pageStyles from './TopPage.module.css'

/**
 * /top (UX-02): the ranked view of the same feed — ordered by the editorial
 * score (depth, originality, relevance over the last week) rather than by time,
 * and each row says why it was selected when the pipeline recorded a reason.
 * Filters live in the URL exactly as on /latest (UX-05).
 */
export function TopPage() {
  const [searchParams] = useSearchParams()
  const query = filterQuery(searchParams)
  const sources = useSourceOptions()
  const feed = useFeed((cursor) => getRanked({ ...feedParams(searchParams), cursor }), query)

  return (
    <div className={`${styles.page} ${pageStyles.top}`} data-testid="top-page">
      <header className={styles.header}>
        <h1 className={styles.h1}>Top stories</h1>
        <p className={styles.description}>
          Ranked by depth, originality and relevance over the last week — not by popularity.
          Lower-ranked stories stay on <Link className={pageStyles.inlineLink} to="/latest">Latest</Link>.
        </p>
        <FeedFilters sources={sources} />
      </header>
      <FeedState loading={feed.loading} error={feed.error} onRetry={feed.retry}>
        {feed.items.length === 0 ? (
          <p className={styles.empty} data-testid="feed-empty">
            {hasActiveFilters(searchParams)
              ? 'Nothing matches these filters.'
              : 'Nothing has been ranked yet. Stories are scored as they are processed.'}
          </p>
        ) : (
          <>
            <StoryList stories={feed.items} showWhy />
            <LoadMore cursor={feed.cursor} loading={feed.settled?.status === 'loading'} onLoadMore={feed.loadMore} />
          </>
        )}
      </FeedState>
    </div>
  )
}
