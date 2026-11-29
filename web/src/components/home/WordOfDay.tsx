import { Link } from 'react-router'
import type { FeaturedWord } from '../../api/types'
import styles from './WordOfDay.module.css'

/** The owner asked for ~28 characters of English in the slot, then an ellipsis. */
const MAX_SENSE = 28

function truncate(text: string, max: number): string {
  const t = text.trim()
  return t.length > max ? `${t.slice(0, max).replace(/\s+$/, '')}…` : t
}

/** "suànlì · Compute; computing power" — pinyin plus the first English sense. */
export function wordOfDayNote(entry: FeaturedWord['entry']): string {
  const sense = (entry.senses[0]?.english ?? '').trim()
  const head = sense ? sense.charAt(0).toUpperCase() + sense.slice(1) : ''
  const tail = head ? (entry.pinyin ? ` · ${truncate(head, MAX_SENSE)}` : truncate(head, MAX_SENSE)) : ''
  return `${entry.pinyin}${tail}`.trim() || 'word of the day'
}

/**
 * Word of the day in the masthead: the Chinese headword with pinyin and its first English sense
 * under it on desktop; one compact line in the phone bar. Links to the glossary entry.
 */
export function WordOfDay({ word }: { word: FeaturedWord | null }) {
  if (!word) return null
  const entry = word.entry
  const note = wordOfDayNote(entry)
  return (
    <Link to={`/glossary/${entry.id}`} className={styles.link} data-testid="word-of-day" title={word.reason}>
      <span className={styles.stacked}>
        <span className={styles.zh} lang="zh-Hans">
          {entry.simplified}
        </span>
        <span className={styles.note}>{note}</span>
      </span>
      <span className={styles.inline} lang="zh-Hans">
        <span className={styles.inlineZh}>{entry.simplified}</span> <span lang="en">{note}</span>
      </span>
    </Link>
  )
}
