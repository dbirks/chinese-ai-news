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
 * English sense — linking to the glossary entry. On phones (≤699px) the same data lays out as a
 * full-width grid with a "Word of the day" label and a trailing chevron, and the meaning wraps to
 * at most two lines instead of being ellipsised on one. It switches on the reader's local day (see
 * `useWordOfDay`); CSS, not JavaScript, does the clipping.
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
      <span className={styles.label} lang="en">
        Word of the day
      </span>
      <span className={styles.head}>
        <span className={styles.zh} lang="zh-Hans">
          {entry.simplified}
        </span>
        {entry.pinyin ? (
          <span className={styles.pinyin} lang="zh-Latn-pinyin">
            {entry.pinyin}
          </span>
        ) : null}
      </span>
      {sense ? (
        <span className={styles.sense} lang="en">
          {sense}
        </span>
      ) : null}
      <span className={styles.chevron} aria-hidden="true">
        ›
      </span>
    </Link>
  )
}
