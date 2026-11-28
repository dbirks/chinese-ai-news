import type { StoryCard } from '../../api/types'
import { isoTitle, storyAge } from '../../lib/time'
import styles from './MetaLine.module.css'

/**
 * "{source} · {age}" plus the limits a reader has to know about: opinion/interview material and
 * link-only rights. `lead` is the bigger sans line under the top pick, `story` the mono line in columns.
 */
export function MetaLine({ story, variant = 'story' }: { story: StoryCard; variant?: 'lead' | 'story' }) {
  const stamp = story.published_at ?? story.discovered_at
  const forms = story.forms ?? []
  const isOpinion = forms.includes('opinion') || forms.includes('interview')
  const cls = variant === 'lead' ? styles.lead : styles.story
  return (
    <span className={cls} title={isoTitle(stamp)}>
      {story.source?.name ?? 'Unknown source'} · {storyAge(story)}
      {isOpinion ? ' · opinion' : ''}
      {story.mode === 'link_only' ? ' · link only' : ''}
    </span>
  )
}
