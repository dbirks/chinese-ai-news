import { useSearchParams } from 'react-router'
import { feedParams, filterQuery, getVoices, hasActiveFilters, useFeed } from '../api/feeds'
import { FeedFilters } from '../components/feed/FeedFilters'
import { StoryList } from '../components/feed/StoryList'
import { FeedState, LoadMore } from '../components/feed/LoadMore'
import { useSourceOptions } from '../components/feed/useSourceOptions'
import styles from '../components/feed/feed.module.css'
import pageStyles from './VoicesPage.module.css'

/**
 * /voices (OPN-01): essays, opinion and interviews with the author shown
 * prominently on every row — arguments stay attributed.
 */
export function VoicesPage() {
  const [searchParams] = useSearchParams()
  const query = filterQuery(searchParams)
  const sources = useSourceOptions()
  const feed = useFeed((cursor) => getVoices({ ...feedParams(searchParams), cursor }), query)

  return (
    <div className={`${styles.page} ${pageStyles.voices}`} data-testid="voices-page">
      <header className={styles.header}>
        <h1 className={styles.h1}>Voices</h1>
        <p className={styles.description}>
          Essays, opinion, interviews and personal writing — in the authors&apos; own words.
          Summaries attribute every argument to its author.
        </p>
        <FeedFilters sources={sources} />
      </header>
      <FeedState loading={feed.loading} error={feed.error} onRetry={feed.retry}>
        {feed.items.length === 0 ? (
          <p className={styles.empty} data-testid="feed-empty">
            {hasActiveFilters(searchParams)
              ? 'Nothing matches these filters.'
              : 'No new voices yet. Sources are checked about every hour.'}
          </p>
        ) : (
          <>
            <StoryList stories={feed.items} showAuthor />
            <LoadMore cursor={feed.cursor} loading={feed.settled?.status === 'loading'} onLoadMore={feed.loadMore} />
          </>
        )}
      </FeedState>
    </div>
  )
}
