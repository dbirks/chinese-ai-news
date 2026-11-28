import { Link } from 'react-router'
import type { StoryCard } from '../../api/types'
import { DitherBand } from './DitherBand'
import { MetaLine } from './MetaLine'
import styles from './TopPick.module.css'

/** The lead story block of design 10d: kicker + headline, generated TL;DR bullets, dithered "photo". */
export function TopPick({ story, sectionName }: { story: StoryCard; sectionName: string | null }) {
  const bullets = story.teaser ?? []
  return (
    <section className={styles.top} data-testid="top-pick">
      <div className={styles.lead}>
        <p className={styles.kicker}>Top pick{sectionName ? ` · ${sectionName}` : ''}</p>
        <h1 className={styles.title}>
          <Link to={`/a/${story.id}`}>{story.title_en}</Link>
        </h1>
        {story.title_zh ? (
          <p className={styles.titleZh} lang="zh-Hans">{story.title_zh}</p>
        ) : null}
        <MetaLine story={story} variant="lead" />
      </div>
      <div className={styles.bullets}>
        <p className={styles.label}>
          Summary<span className={styles.gen}> · machine-generated</span>
        </p>
        {bullets.length > 0 ? (
          <ul className={styles.list}>
            {bullets.map((bullet, i) => (
              <li className={styles.bullet} key={i}>
                <span className={styles.dot} aria-hidden="true">•</span>
                <span>{bullet}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className={styles.none}>This story is linked only, so there is no summary.</p>
        )}
      </div>
      <DitherBand variant="stack" className={styles.dither} />
    </section>
  )
}
