// D-033 Latest sidebar counts (contract: docs/ARCHITECTURE.md §8.1):
// `GET /api/latest/counts` → FeedCounts {week_total, by_section, by_form} over the last 7 days.
// Fixture fallback derives the same totals from the /api/latest fixture so nothing is hard-coded.
import type { FeedCounts, Page, StoryCard } from './types'
import { ApiError, fixturesEnabled, getJSON } from './client'
import { parseISO } from '../lib/time'
import latestJson from './fixtures/latest.json'

const DAY_MS = 86_400_000
export const WEEK_MS = 7 * DAY_MS

/** The timestamp the pipeline sorts a story by: when it was published, else when we found it. */
function storyTimeMs(story: StoryCard): number | null {
  const d = parseISO(story.published_at ?? story.discovered_at)
  return d ? d.getTime() : null
}

/** Total plus per-section / per-form tallies for the stories inside the last `windowMs`. */
export function countsFromStories(
  items: StoryCard[],
  now: number = Date.now(),
  windowMs: number = WEEK_MS,
): FeedCounts {
  const counts: FeedCounts = { week_total: 0, by_section: {}, by_form: {} }
  for (const story of items) {
    const ts = storyTimeMs(story)
    if (ts === null || ts < now - windowMs || ts > now) continue
    counts.week_total += 1
    if (story.section) {
      counts.by_section[story.section] = (counts.by_section[story.section] ?? 0) + 1
    }
    for (const form of story.forms ?? []) {
      if (form) counts.by_form[form] = (counts.by_form[form] ?? 0) + 1
    }
  }
  return counts
}

/**
 * The sample feed fixture is stamped on one fixed day, so the window is measured from the newest
 * sample story rather than from the real clock: the numbers stay the fixture's own, just recent.
 */
export function latestCountsFixture(items: StoryCard[] = (latestJson as unknown as Page<StoryCard>).items): FeedCounts {
  const stamps = items.map(storyTimeMs).filter((t): t is number => t !== null)
  const newest = stamps.length ? Math.max(...stamps) : Date.now()
  return countsFromStories(items, newest)
}

/** Week counts for the Latest sidebar; rejects when the API is unreachable outside dev/fixture mode. */
export function getFeedCounts(): Promise<FeedCounts> {
  if (fixturesEnabled()) return Promise.resolve(latestCountsFixture())
  return getJSON<FeedCounts>('/api/latest/counts').catch((err: unknown) => {
    const missing =
      err instanceof ApiError && (err.status === 404 || err.status === 502 || err.status === 504)
    if (import.meta.env.DEV && (!(err instanceof ApiError) || missing)) return latestCountsFixture()
    throw err
  })
}
