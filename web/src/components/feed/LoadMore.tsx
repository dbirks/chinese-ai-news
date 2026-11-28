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

/** Skeleton rows while a page is loading (paper bars, no spinner). */
export function FeedSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className={styles.skeleton} data-testid="feed-loading" aria-busy="true">
      <span className="visually-hidden">Loading stories…</span>
      {Array.from({ length: rows }, (_, i) => (
        <div className={styles.skeletonRow} key={i}>
          <div className={styles.skeletonTime} />
          <div className={styles.skeletonBody}>
            <div className={styles.bar} style={{ width: i % 2 ? '72%' : '88%' }} />
            <div className={styles.bar} style={{ width: i % 2 ? '40%' : '55%' }} />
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
 * Honest-state shell shared by the feed pages: skeleton while the first page
 * is in flight, error + Retry once it fails, children once data is ready.
 */
export function FeedState({
  loading,
  error,
  onRetry,
  children,
}: {
  loading: boolean
  error: boolean
  onRetry: () => void
  children: React.ReactNode
}) {
  if (loading) return <FeedSkeleton />
  if (error) return <FeedError onRetry={onRetry} />
  return <>{children}</>
}
