import { Link, useSearchParams } from 'react-router'
import type { StoryCard } from '../api/types'
import { feedParams, filterQuery, formLabel, getRanked, hasActiveFilters, useFeed } from '../api/feeds'
import { StoryList } from '../components/feed/StoryList'
import { FeedSkeleton, FeedState, LoadMore } from '../components/feed/LoadMore'
import { PageBand } from '../components/PageBand'
import { storyAge } from '../lib/time'
import styles from './TopPage.module.css'

/** Tiles per the prototype (logic `tops`/`L` line 418): 1 black 2×2, 2–3 wide with a teaser, 4–7 plain. */
const TILE_SPOTS = [
  { cls: styles.tileLead, fs: styles.fsLead, tease: true },
  { cls: styles.tileWide, fs: styles.fsWide, tease: true },
  { cls: styles.tileWide, fs: styles.fsWide, tease: true },
  { cls: '', fs: styles.fsSmall, tease: false },
  { cls: '', fs: styles.fsSmall, tease: false },
  { cls: '', fs: styles.fsSmall, tease: false },
  { cls: '', fs: styles.fsSmall, tease: false },
]

/** The form word on the tile label: the story's first form (the pipeline's primary type). */
export function tileForm(story: StoryCard): string | null {
  const first = (story.forms ?? [])[0]
  return first ? formLabel(first) : null
}

/** Module-load clock: tile ages are approximate; tests pass their own story data. */
const NOW = new Date()

function Tile({ story, spot, index }: { story: StoryCard; spot: (typeof TILE_SPOTS)[number]; index: number }) {
  const form = tileForm(story)
  const source = story.source?.name ?? 'Unknown source'
  return (
    <article
      className={`${styles.tile} ${spot.cls} ${spot.tease ? '' : styles.tileCompact} ${index === 0 ? styles.tileBlack : ''}`}
      data-testid={`top-tile-${story.id}`}
    >
      <div className={styles.tileLabel}>
        <span
          className={styles.dot}
          style={{ background: story.section ? `var(--sec-${story.section})` : 'var(--muted)' }}
          aria-hidden="true"
        />
        <span className={styles.labelText}>
          {[form, source].filter(Boolean).join(' · ')}
        </span>
      </div>
      <h2 className={`${styles.tileTitle} ${spot.fs}`}>
        <Link to={`/a/${story.id}`}>{story.title_en}</Link>
      </h2>
      {spot.tease && story.teaser?.[0] ? <p className={styles.tileTease}>{story.teaser[0]}</p> : null}
      <span className={styles.tileSpacer} />
      <span className={styles.tileAge}>{storyAge(story, NOW)}</span>
    </article>
  )
}

/**
 * /top (UX-02, D-033 §Top): the ranked view as a wall of tiles sized by importance — biggest tile black,
 * no rank numbers, nothing implying popularity. Stories past the seven tiles stay readable in a plain list
 * below (with their selection reason when the pipeline recorded one), and the chronological view is /latest.
 * Filters keep living in the URL exactly as on /latest (UX-05).
 */
export function TopPage() {
  const [searchParams] = useSearchParams()
  const query = filterQuery(searchParams)
  const feed = useFeed((cursor) => getRanked({ ...feedParams(searchParams), cursor }), query)

  const tiles = feed.items.slice(0, TILE_SPOTS.length)
  const more = feed.items.slice(TILE_SPOTS.length)

  return (
    <div className={styles.page} data-testid="top-page">
      <PageBand title="Top stories" sub="The week’s most worthwhile reading." />
      <div className={styles.body}>
        <FeedState loading={feed.loading} error={feed.error} onRetry={feed.retry} skeleton={<FeedSkeleton flush />}>
          {feed.items.length === 0 ? (
            <p className={styles.empty} data-testid="feed-empty">
              {hasActiveFilters(searchParams)
                ? 'Nothing matches these filters.'
                : 'Nothing has been ranked yet. Stories are scored as they are processed.'}
            </p>
          ) : (
            <>
              <div className={styles.grid} data-testid="top-tiles">
                {tiles.map((story, i) => (
                  <Tile key={story.id} story={story} spot={TILE_SPOTS[i]} index={i} />
                ))}
              </div>
              {more.length > 0 ? (
                <section className={styles.more} data-testid="more-this-week">
                  <h2 className={styles.moreHeading}>More this week</h2>
                  <StoryList stories={more} showWhy />
                </section>
              ) : null}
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
