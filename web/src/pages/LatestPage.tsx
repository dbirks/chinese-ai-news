import { Link, useSearchParams } from 'react-router'
import { feedParams, filterQuery, getLatest, hasActiveFilters, useFeed } from '../api/feeds'
import { FeedFilters } from '../components/feed/FeedFilters'
import { StoryList } from '../components/feed/StoryList'
import { FeedState, LoadMore } from '../components/feed/LoadMore'
import { useSourceOptions } from '../components/feed/useSourceOptions'
import styles from '../components/feed/feed.module.css'
import pageStyles from './LatestPage.module.css'

/**
 * /latest (UX-01): everything published, newest first, ordered by original
 * publication time; filters (section/form/source) live in the URL (UX-05).
 */
export function LatestPage() {
  const [searchParams] = useSearchParams()
  const query = filterQuery(searchParams)
  const sources = useSourceOptions()
  const feed = useFeed((cursor) => getLatest({ ...feedParams(searchParams), cursor }), query)

  return (
    <div className={`${styles.page} ${pageStyles.latest}`} data-testid="latest-page">
      <header className={styles.header}>
        <h1 className={styles.h1}>Latest</h1>
        <p className={styles.description}>
          Everything we&apos;ve published, newest first. Ordered by original publication time.{' '}
          <Link to="/top" className={pageStyles.rankedLink} data-testid="ranked-link">See the ranked list</Link>.
        </p>
        <FeedFilters sources={sources} />
      </header>
      <FeedState loading={feed.loading} error={feed.error} onRetry={feed.retry}>
        {feed.items.length === 0 ? (
          <p className={styles.empty} data-testid="feed-empty">
            {hasActiveFilters(searchParams)
              ? 'Nothing matches these filters.'
              : 'No new stories yet. Sources are checked about every hour.'}
          </p>
        ) : (
          <>
            <StoryList stories={feed.items} />
            <LoadMore cursor={feed.cursor} loading={feed.settled?.status === 'loading'} onLoadMore={feed.loadMore} />
          </>
        )}
      </FeedState>
    </div>
  )
}
