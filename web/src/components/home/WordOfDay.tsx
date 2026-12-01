import { Link } from 'react-router'
import type { FeaturedWord } from '../../api/types'
import styles from './WordOfDay.module.css'

/** The first English sense, capitalised for the slot: "compute" → "Compute". */
function wordOfDaySense(entry: FeaturedWord['entry']): string {
  const sense = (entry.senses[0]?.english ?? '').trim()
  return sense ? sense.charAt(0).toUpperCase() + sense.slice(1) : ''
}

/**
 * Word of the day on the home page (handoff D-032 §3–4): a plain presentational box — the whole box
 * links to the glossary entry and its `title` carries the reason. The page decides which variant it
 * needs: `compact` sits above the trending rail in the desktop/tablet right column, `tall` (with the
 * red tab label overlapping its top edge) closes the phone column. CSS shows one or the other.
 * Which word belongs to the reader's local day is the page's job (`useWordOfDay`), not this box's.
 */
export function WordOfDay({
  word,
  variant,
  className,
}: {
  word: FeaturedWord | null
  variant: 'compact' | 'tall'
  className?: string
}) {
  if (!word) return null
  const entry = word.entry
  const sense = wordOfDaySense(entry)
  const root = [styles.root, variant === 'compact' ? styles.compact : styles.tall, className ?? '']
    .filter(Boolean)
    .join(' ')

  return (
    <Link
      to={`/glossary/${entry.id}`}
      className={root}
      title={word.reason}
      data-testid={`word-of-day-${variant}`}
    >
      {variant === 'compact' ? (
        <>
          <span className={styles.zh} lang="zh-Hans">
            {entry.simplified}
          </span>
          <span className={styles.right}>
            <span className={styles.row1}>
              <span className={styles.tag} lang="en">
                Word of the day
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
          </span>
        </>
      ) : (
        <>
          <span className={styles.tab} lang="en">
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
        </>
      )}
    </Link>
  )
}
