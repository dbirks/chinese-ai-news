import { Link } from 'react-router'
import type { StoryCard } from '../../api/types'
import { MetaLine } from './MetaLine'
import styles from './StoryItem.module.css'

/**
 * One line in a section column: headline, then the source/age line. Only the first story in a column
 * carries its teaser, clamped to three lines (D-033 prototype `s.first`); the rest stay one-liners.
 */
export function StoryItem({ story, first = false }: { story: StoryCard; first?: boolean }) {
  // The column tease is the story's own TL;DR text; CSS clamps it to three lines.
  const tease = first ? (story.teaser ?? []).join(' ') : ''
  return (
    <article className={styles.item} data-testid="story-item">
      <h3 className={styles.title}>
        <Link to={`/a/${story.id}`}>{story.title_en}</Link>
      </h3>
      {tease ? (
        <p className={styles.teaser} data-testid="story-teaser">
          {tease}
        </p>
      ) : null}
      <MetaLine story={story} />
    </article>
  )
}
