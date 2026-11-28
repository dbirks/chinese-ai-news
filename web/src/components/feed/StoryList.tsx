import { Link } from 'react-router'
import type { Mode, SectionKey, StoryCard } from '../../api/types'
import { MODE_LABELS, SECTION_NAMES, formLabel } from '../../api/feeds'
import { hhmm, isoTitle, relativeAge, shortDate, parseISO } from '../../lib/time'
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
 * One 6b-rail row: mono time column on the left; title, Chinese title, first
 * teaser bullet and the full mono meta line on the right. Both timestamps are
 * shown (ING-05); the section dot is decorative and the name is spelled out,
 * so colour is never the only signal.
 */
export function StoryRow({
  story,
  now = DEFAULT_NOW,
  showAuthor = false,
  snippet = null,
}: {
  story: StoryCard
  now?: Date
  showAuthor?: boolean
  snippet?: string | null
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
        {story.title_zh ? (
          <p className={styles.titleZh} lang="zh-Hans">{story.title_zh}</p>
        ) : null}
        {showAuthor ? (
          <p className={styles.author} data-testid="story-author">
            {story.author ?? 'Author unattributed'} in {story.source?.name ?? 'Unknown source'}
          </p>
        ) : null}
        {story.teaser?.[0] ? <p className={styles.teaser}>{story.teaser[0]}</p> : null}
        {snippet ? <p className={styles.snippet}>{snippet}</p> : null}
        <p className={styles.metaRow}>
          {story.section ? (
            <span
              className={styles.dot}
              style={{ background: `var(--sec-${story.section})` }}
              aria-hidden="true"
            />
          ) : null}
          <span className={styles.meta}>{meta}</span>
          {modeChip(story.mode)}
          {story.is_archival ? <span className={styles.chip} data-testid="archival-chip">archive</span> : null}
        </p>
      </div>
    </article>
  )
}

function modeChip(mode: Mode) {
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
}: {
  stories: StoryCard[]
  showAuthor?: boolean
  withSnippets?: boolean
}) {
  const now = DEFAULT_NOW
  return (
    <div className={styles.list} data-testid="story-list">
      {stories.map((story) => (
        <StoryRow
          key={story.id}
          story={story}
          now={now}
          showAuthor={showAuthor}
          snippet={withSnippets ? ((story as StoryCard & { snippet?: string }).snippet ?? null) : null}
        />
      ))}
    </div>
  )
}

export type { SectionKey }
