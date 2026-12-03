import { Link } from 'react-router'
import type { StoryCard } from '../../api/types'
import { formLabel } from '../../api/feeds'
import { ArrowRight } from '../icons/ArrowRight'
import { isoTitle, storyAge } from '../../lib/time'
import styles from './TopPick.module.css'

/**
 * The lead story block of the home top (D-032 §3, D-033 home): kicker, big serif headline, one mono
 * meta line (source · age · form), then the summary points under a rule — every teaser bullet in
 * full, no clamp, no "Summary" label — and a link to the weekly top list. The trends and the word of
 * the day live in the right column next to this block (see HomePage), not inside it.
 */
export function TopPick({
  story,
  sectionName,
}: {
  story: StoryCard
  sectionName: string | null
}) {
  const bullets = story.teaser ?? []
  const form = (story.forms ?? [])[0]
  return (
    <section className={styles.top} data-testid="top-pick">
      <p className={styles.kicker}>Top pick{sectionName ? ` · ${sectionName}` : ''}</p>
      <h1 className={styles.title}>
        <Link to={`/a/${story.id}`}>{story.title_en}</Link>
      </h1>
      <p className={styles.meta} title={isoTitle(story.published_at ?? story.discovered_at)}>
        {story.source?.name ?? 'Unknown source'} · {storyAge(story)}
        {form ? ` · ${formLabel(form)}` : ''}
      </p>
      {bullets.length > 0 ? (
        <ul className={styles.list}>
          {bullets.map((bullet, i) => (
            <li className={styles.bullet} key={i}>
              <span className={styles.marker} aria-hidden="true" />
              <span>{bullet}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className={styles.none}>
          {story.mode === 'link_only'
            ? 'This story is linked only, so there is no summary.'
            : 'No summary yet — the headline and the link are all there is so far.'}
        </p>
      )}
      <Link to="/top" className={styles.more}>
        More top stories this week
        <ArrowRight className={styles.moreIcon} />
      </Link>
    </section>
  )
}
