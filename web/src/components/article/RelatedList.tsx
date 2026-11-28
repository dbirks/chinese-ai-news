// Related reading (READ-01.8): quiet, capped at four, reusing the feed's StoryItem so a related
// headline never out-shouts the author's own argument on this page.
import type { StoryCard } from '../../api/types'
import { isoTitle, shortDate } from '../../lib/time'
import { StoryItem } from '../home/StoryItem'
import styles from './article.module.css'

const MAX_RELATED = 4

export function RelatedList({ items }: { items: StoryCard[] }) {
  const shown = items.slice(0, MAX_RELATED)
  return (
    <section className={styles.related} data-testid="related" aria-labelledby="related-heading">
      <h2 className={styles.blockHeading} id="related-heading">
        Related
      </h2>
      {shown.length === 0 ? (
        <p className={styles.muted}>No related pieces for this one yet.</p>
      ) : (
        <div className={styles.relatedList} data-testid="related-list">
          {shown.map((story) => (
            <StoryItem story={story} key={story.id} />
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
