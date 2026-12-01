import { bylineName } from '../../lib/byline'
import { useEffect, useMemo } from 'react'
import { Link } from 'react-router'
import type { Mode, SectionKey, StoryCard } from '../../api/types'
import { MODE_LABELS, SECTION_NAMES, formLabel } from '../../api/feeds'
import { hhmm, isoTitle, relativeAge, shortDate, parseISO } from '../../lib/time'
import { observeTopics } from './FeedFilters'
import styles from './feed.module.css'

/** Module-load clock: ages are approximate anyway; pass `now` explicitly in tests. */
const DEFAULT_NOW = new Date()

/** "14:02" for today, "Mar 4" for older, "—" when there is no publication time. */
function timeColumn(iso: string | null, now: Date): string {
  const d = parseISO(iso)
  if (!d) return '—'
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  return sameDay ? hhmm(iso) : shortDate(iso, now)
}

function ageOrUnknown(iso: string | null, now: Date): string {
  const age = relativeAge(iso, now)
  return age === 'date unknown' ? 'unknown' : age
}

/**
 * One 6b-rail row: mono time column on the left; title, first
 * teaser bullet and the full mono meta line on the right. Both timestamps are
 * shown (ING-05); the section dot is decorative and the name is spelled out,
 * so colour is never the only signal. `showWhy` adds the editorial selection
 * note (UX-02 / ranked views only — Latest never claims a reason it doesn't have).
 */
export function StoryRow({
  story,
  now = DEFAULT_NOW,
  showAuthor = false,
  snippet = null,
  showWhy = false,
}: {
  story: StoryCard
  now?: Date
  showAuthor?: boolean
  snippet?: string | null
  showWhy?: boolean
}) {
  const sectionName = story.section ? SECTION_NAMES[story.section] ?? story.section : null
  const published = ageOrUnknown(story.published_at, now)
  const found = ageOrUnknown(story.discovered_at, now)
  const meta = [
    sectionName ?? 'Unfiled',
    ...(story.forms ?? []).map(formLabel),
    story.source?.name ?? 'Unknown source',
    `published ${published}`,
    `found ${found}`,
  ].join(' · ')
  return (
    <article className={styles.row} data-testid="story-row">
      <span className={styles.time} title={isoTitle(story.published_at)}>{timeColumn(story.published_at, now)}</span>
      <div className={styles.body}>
        <h2 className={styles.title}>
          <Link to={`/a/${story.id}`}>{story.title_en}</Link>
        </h2>
        {showAuthor ? (
          <p className={styles.author} data-testid="story-author">
            {bylineName(story.author) ?? 'Author unattributed'} in {story.source?.name ?? 'Unknown source'}
          </p>
        ) : null}
        {story.teaser?.[0] ? <p className={styles.teaser}>{story.teaser[0]}</p> : null}
        {snippet ? <p className={styles.snippet}>{snippet}</p> : null}
        {showWhy && story.why_selected ? (
          <p className={styles.why} data-testid="story-why">
            Why it&apos;s here: {story.why_selected}
          </p>
        ) : null}
        <p className={styles.metaRow}>
          <span className={styles.meta}>
            {story.section ? (
              // Inline with the text so a wrapping meta line never strands the dot on its own row.
              <span
                className={styles.dot}
                style={{ background: `var(--sec-${story.section})` }}
                aria-hidden="true"
              />
            ) : null}
            {meta}
          </span>
          {modeChip(story.mode)}
          {story.is_archival ? <span className={styles.chip} data-testid="archival-chip">archive</span> : null}
        </p>
      </div>
    </article>
  )
}

function modeChip(mode: Mode) {
  // Every published story is a full translation now (ADR 0005), so that chip would be noise.
  if (mode === 'full') return null
  if (mode === 'link_only') {
    return <span className={styles.chip} data-testid="mode-chip">link only</span>
  }
  return <span className={styles.chip} data-testid="mode-chip">{MODE_LABELS[mode] ?? 'summary'}</span>
}

/** The list itself: rows separated by 1px rules. */
export function StoryList({
  stories,
  showAuthor = false,
  withSnippets = false,
  showWhy = false,
}: {
  stories: StoryCard[]
  showAuthor?: boolean
  withSnippets?: boolean
  showWhy?: boolean
}) {
  const now = DEFAULT_NOW
  // The topic filter is built from what the reader can actually see on this page
  // (UX-02), so publish the tags of the loaded rows to the filter bar next to it.
  const topics = useMemo(() => stories.flatMap((s) => s.topics ?? []), [stories])
  useEffect(() => {
    observeTopics(topics)
    // Navigating away clears the options again: the next page publishes its own
    // tags (or shows none while it is loading) rather than stale ones.
    return () => observeTopics([])
  }, [topics])

  return (
    <div className={styles.list} data-testid="story-list">
      {stories.map((story) => (
        <StoryRow
          key={story.id}
          story={story}
          now={now}
          showAuthor={showAuthor}
          showWhy={showWhy}
          snippet={withSnippets ? ((story as StoryCard & { snippet?: string }).snippet ?? null) : null}
        />
      ))}
    </div>
  )
}

export type { SectionKey }
