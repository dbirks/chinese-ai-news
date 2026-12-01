// "More from {section}" (READ-01.8, D-033): three headlines under a 2px ink rule, each with the
// source and the age — quiet, and never more than three, so the page ends with the article's own
// argument rather than an endless feed. Correction notes stay above the text (ADM-04).
import { Link } from 'react-router'
import type { StoryCard } from '../../api/types'
import { isoTitle, shortDate, storyAge } from '../../lib/time'
import styles from './article.module.css'

const MAX_RELATED = 3

export interface RelatedListProps {
  items: StoryCard[]
  /** Section display name for the heading; the heading falls back to "More stories" without one. */
  section?: string | null
}

export function RelatedList({ items, section }: RelatedListProps) {
  const shown = items.slice(0, MAX_RELATED)
  return (
    <section className={styles.related} data-testid="related" aria-labelledby="related-heading">
      <h2 className={styles.railLabel} id="related-heading">
        {section ? `More from ${section}` : 'More stories'}
      </h2>
      {shown.length === 0 ? (
        <p className={styles.relatedEmpty} data-testid="related-empty">
          No related pieces for this one yet.
        </p>
      ) : (
        <div className={styles.relatedList} data-testid="related-list">
          {shown.map((story) => (
            <Link key={story.id} to={`/a/${story.id}`} className={styles.relatedItem} data-testid="related-item">
              <span className={styles.relatedTitle}>{story.title_en}</span>
              <span className={styles.relatedMeta} title={isoTitle(story.published_at ?? story.discovered_at)}>
                {`${story.source?.name ?? 'Unknown source'} · ${storyAge(story) || shortDate(story.published_at)}`}
              </span>
            </Link>
          ))}
        </div>
      )}
    </section>
  )
}

/** Material corrections already published for this article (ADM-04). */
export function CorrectionNotes({ corrections }: { corrections: { public_note: string; at: string }[] }) {
  if (corrections.length === 0) return null
  return (
    <ul className={styles.notes} data-testid="correction-notes">
      {corrections.map((note, index) => (
        <li className={styles.note} key={`${note.at}-${index}`} data-testid={`correction-note-${index}`}>
          <span className={styles.noteLabel}>Correction</span>
          <span className={styles.noteDate} title={isoTitle(note.at)}>
            {` (${shortDate(note.at)})`}
          </span>
          {`: ${note.public_note}`}
        </li>
      ))}
    </ul>
  )
}
