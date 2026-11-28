import { Link } from 'react-router'
import type { FeaturedWord } from '../../api/types'
import styles from './WordOfDay.module.css'

/**
 * Word of the day: Chinese headword plus pinyin, linking to its glossary entry.
 * In the masthead it is a compact inline item; below 700px the masthead turns it into a full-width bar.
 */
export function WordOfDay({ word }: { word: FeaturedWord | null }) {
  if (!word) return null
  const entry = word.entry
  return (
    <Link to={`/glossary/${entry.id}`} className={styles.link} data-testid="word-of-day" title={word.reason}>
      <span className={styles.zh} lang="zh-Hans">{entry.simplified}</span>
      <span className={styles.note}>{entry.pinyin} · word of the day</span>
    </Link>
  )
}
