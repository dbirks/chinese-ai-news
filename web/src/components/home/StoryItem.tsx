import { Link } from 'react-router'
import type { StoryCard } from '../../api/types'
import { MetaLine } from './MetaLine'
import styles from './StoryItem.module.css'

/** One line in a section column: headline, its first TL;DR bullet, then the source/age line. */
export function StoryItem({ story }: { story: StoryCard }) {
  const bullet = story.teaser?.[0] ?? null
  return (
    <article className={styles.item} data-testid="story-item">
      <h3 className={styles.title}>
        <Link to={`/a/${story.id}`}>{story.title_en}</Link>
      </h3>
      {bullet ? <p className={styles.teaser}>{bullet}</p> : null}
      <MetaLine story={story} />
    </article>
  )
}
