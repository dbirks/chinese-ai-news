import { Link } from 'react-router'
import type { StoryCard } from '../../api/types'
import { MetaLine } from './MetaLine'
import styles from './StoryItem.module.css'

/**
 * One line in a section column: headline, then the source/age line. D-034: titles only — the first
 * story no longer carries a teaser, so every line in the column has the same shape.
 */
export function StoryItem({ story }: { story: StoryCard }) {
  return (
    <article className={styles.item} data-testid="story-item">
      <h3 className={styles.title}>
        <Link to={`/a/${story.id}`}>{story.title_en}</Link>
      </h3>
      <MetaLine story={story} />
    </article>
  )
}
