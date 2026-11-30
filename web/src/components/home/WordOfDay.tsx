import { Link } from 'react-router'
import type { FeaturedWord } from '../../api/types'
import { useWordOfDay } from './useWordOfDay'
import styles from './WordOfDay.module.css'

/** The first English sense, capitalised for the slot: "compute" → "Compute". */
function wordOfDaySense(entry: FeaturedWord['entry']): string {
  const sense = (entry.senses[0]?.english ?? '').trim()
  return sense ? sense.charAt(0).toUpperCase() + sense.slice(1) : ''
}

/**
 * Word of the day in the masthead (design 10d): three left-aligned lines — headword, pinyin, first
 * English sense — linking to the glossary entry. It switches on the reader's local day (see
 * `useWordOfDay`); CSS, not JavaScript, clips a long sense with an ellipsis.
 */
export function WordOfDay({ word }: { word: FeaturedWord | null }) {
  const current = useWordOfDay(word)
  if (!current) return null
  const entry = current.entry
  const sense = wordOfDaySense(entry)
  return (
    <Link
      to={`/glossary/${entry.id}`}
      className={styles.link}
      data-testid="word-of-day"
      title={current.reason}
    >
      <span className={styles.zh} lang="zh-Hans">
        {entry.simplified}
      </span>
      {entry.pinyin ? (
        <span className={styles.pinyin} lang="zh-Latn-pinyin">
          {entry.pinyin}
        </span>
      ) : null}
      {sense ? (
        <span className={styles.sense} lang="en">
          {sense}
        </span>
      ) : null}
    </Link>
  )
}
