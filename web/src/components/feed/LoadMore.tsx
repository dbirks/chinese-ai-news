import { SkeletonBar, useDelayedFlag } from '../skeleton'
import styles from './feed.module.css'

/** Cursor-pagination footer: "Load more" while a next page exists, a quiet end note once there isn't. */
export function LoadMore({
  cursor,
  loading = false,
  onLoadMore,
}: {
  cursor: string | null
  loading?: boolean
  onLoadMore: () => void
}) {
  if (!cursor) {
    return <p className={styles.end} data-testid="feed-end">That&apos;s everything.</p>
  }
  return (
    <div className={styles.moreRow}>
      <button
        type="button"
        className={styles.more}
        data-testid="load-more"
        onClick={onLoadMore}
        disabled={loading}
        aria-busy={loading || undefined}
      >
        {loading ? 'Loading…' : 'Load more'}
      </button>
    </div>
  )
}

/** Skeleton rows matching StoryList while a feed page is loading. */
export function FeedSkeleton({ rows = 5, flush = false }: { rows?: number; flush?: boolean }) {
  return (
    <div
      className={`${styles.skeleton} ${flush ? styles.skeletonFlush : ''}`}
      data-testid="feed-loading"
      aria-busy="true"
    >
      <span className="visually-hidden">Loading stories…</span>
      {Array.from({ length: rows }, (_, i) => (
        <div className={styles.row} key={i}>
          <div className={styles.skeletonTimeCol}>
            <SkeletonBar width={40} fontSize={12} lineHeight={1.4} />
          </div>
          <div className={styles.body}>
            <div className={styles.skeletonLines}>
              <SkeletonBar width={i % 2 ? '78%' : '90%'} fontSize={18} lineHeight={1.25} />
              <SkeletonBar width={i % 2 ? '46%' : '58%'} fontSize={18} lineHeight={1.25} />
            </div>
            <div className={styles.skeletonLines}>
              <SkeletonBar width="96%" fontSize={14} lineHeight={1.45} />
              <SkeletonBar width={i % 2 ? '68%' : '54%'} fontSize={14} lineHeight={1.45} />
            </div>
            <SkeletonBar width={i % 2 ? '48%' : '42%'} fontSize={11.5} lineHeight={1.4} />
          </div>
        </div>
      ))}
    </div>
  )
}

export function FeedEmpty({ quiet = false }: { quiet?: boolean }) {
  return (
    <p className={styles.empty} data-testid="feed-empty">
      {quiet
        ? 'No new stories yet. Sources are checked about every hour.'
        : 'Nothing matches these filters.'}
    </p>
  )
}

export function FeedError({ onRetry }: { onRetry: () => void }) {
  return (
    <div className={styles.error} data-testid="feed-error" role="alert">
      <p className={styles.errorText}>The list couldn&apos;t load. The site may be updating — try again in a minute.</p>
      <button type="button" className={styles.more} data-testid="feed-retry" onClick={onRetry}>
        Retry
      </button>
    </div>
  )
}

/**
 * Honest-state shell shared by the feed pages: skeleton after 150ms while the first page
 * is in flight (nothing before 150ms so fast loads don't flash), error + Retry once it fails,
 * children once data is ready.
 */
export function FeedState({
  loading,
  error,
  onRetry,
  skeleton,
  children,
}: {
  loading: boolean
  error: boolean
  onRetry: () => void
  skeleton?: React.ReactNode
  children: React.ReactNode
}) {
  const showSkeleton = useDelayedFlag(loading, 150)
  if (loading) return showSkeleton ? <>{skeleton ?? <FeedSkeleton />}</> : null
  if (error) return <FeedError onRetry={onRetry} />
  return <>{children}</>
}
