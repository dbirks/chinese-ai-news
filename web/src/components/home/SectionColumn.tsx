import { Link } from 'react-router'
import type { HomeResponse } from '../../api/types'
import { DitherBand } from './DitherBand'
import { StoryItem } from './StoryItem'
import styles from './SectionColumn.module.css'

export type HomeSection = HomeResponse['sections'][number]

/** A column of the 10d grid: dithered colour band with the section label, then up to four stories. */
export function SectionColumn({ section }: { section: HomeSection }) {
  const items = section.items.slice(0, 4)
  return (
    <section className={styles.col} data-testid={`section-${section.key}`}>
      <DitherBand sectionKey={section.key}>
        <h2 className={styles.label}>
          <Link to={`/latest?section=${section.key}`}>{section.name}</Link>
        </h2>
      </DitherBand>
      {items.length === 0 ? (
        <p className={styles.empty}>Nothing new here yet.</p>
      ) : (
        items.map((story, i) => <StoryItem key={story.id} story={story} first={i === 0} />)
      )}
    </section>
  )
}
