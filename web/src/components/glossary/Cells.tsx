// D-033 glossary cells: the word-of-the-day tile (2×2 in the card grid, one strip in the list),
// the entry card and the entry row. The save control is the existing bookmark toggle
// (`SaveWordButton variant="icon"`, backed by `lib/vocab`), so one word stays in sync across the
// article, the glossary and /saved. Cards/rows use a stretched link; the bookmark sits above it in
// its own stacking context, so the two controls never nest.
import { Link } from 'react-router'
import type { FeaturedWord, GlossaryEntry } from '../../api/types'
import { categoryLabel, categorySwatch } from '../../api/glossary'
import { ArrowRight } from '../icons/ArrowRight'
import { SaveWordButton } from '../annotations/SaveWordButton'
import styles from './glossary.module.css'

function firstSense(entry: GlossaryEntry): string {
  return entry.senses[0]?.english ?? 'No English sense recorded yet.'
}

export function CategorySwatch({ category }: { category: string }) {
  return <span className={styles.swatch} style={{ background: categorySwatch(category) }} aria-hidden="true" />
}

/**
 * Cards view: the word of the day as the first 2×2 black cell (opens its entry). D-034: three lines,
 * always stacked — Chinese, pinyin, meaning — at every width, never side by side.
 */
export function WodCard({ word }: { word: FeaturedWord }) {
  const entry = word.entry
  const reused = word.reason === 'fallback_reuse'
  return (
    <Link to={`/glossary/${entry.id}`} className={styles.wod} data-testid="word-of-day">
      <span className={styles.wodTag}>Word of the day</span>
      <span className={styles.wodZh} lang="zh-Hans">
        {entry.simplified}
      </span>
      {entry.pinyin ? <span className={styles.wodPinyin}>{entry.pinyin}</span> : null}
      <span className={styles.wodSense}>{firstSense(entry)}</span>
      {reused ? (
        <span className={styles.wodReused} data-testid="wod-reused">
          From the archive — not a new term
        </span>
      ) : null}
      <span className={styles.wodOpen}>
        Open entry <ArrowRight className={styles.viewIcon} />
      </span>
    </Link>
  )
}

/**
 * List view: the same word as one black strip **above** the table (D-036 §6.1) — hanzi left, the red
 * "Word of the day" pill over pinyin + meaning in the middle, an "Entry" affordance right.
 * The whole strip stays one link; its accessible name carries the term, since "Word of the day … Entry"
 * would name nothing on its own.
 */
export function WodListStrip({ word }: { word: FeaturedWord }) {
  const entry = word.entry
  return (
    <Link
      to={`/glossary/${entry.id}`}
      className={styles.wodStrip}
      aria-label={`${entry.simplified} — glossary entry`}
      data-testid="word-of-day-strip"
    >
      <span className={styles.stripZh} lang="zh-Hans">
        {entry.simplified}
      </span>
      <span className={styles.stripMid}>
        <span className={styles.stripTag}>Word of the day</span>
        <span className={styles.stripLine}>
          {entry.pinyin ? <span className={styles.stripPinyin}>{entry.pinyin}</span> : null}
          <span className={styles.stripSense}>{firstSense(entry)}</span>
        </span>
      </span>
      <span className={styles.stripOpen}>
        Entry <ArrowRight className={styles.stripIcon} />
      </span>
    </Link>
  )
}

export function TermCard({ entry }: { entry: GlossaryEntry }) {
  return (
    <div className={styles.card} data-testid={`term-card-${entry.id}`}>
      <div className={styles.cardHead}>
        <CategorySwatch category={entry.category} />
        <span className={styles.saveWrap}>
          <SaveWordButton entry={entry} variant="icon" />
        </span>
      </div>
      <Link
        to={`/glossary/${entry.id}`}
        className={styles.cardLink}
        data-testid={`term-link-${entry.id}`}
      >
        <span className={styles.cardZh} lang="zh-Hans">
          {entry.simplified}
          {entry.status === 'retired' ? (
            <span className={styles.retiredTag} lang="en">
              Retired
            </span>
          ) : null}
        </span>
        {entry.pinyin ? <span className={styles.cardPinyin}>{entry.pinyin}</span> : null}
        <span className={styles.cardSense}>{firstSense(entry)}</span>
      </Link>
    </div>
  )
}

/** List view header: the table column labels (hidden on phones, where rows simplify). */
export function ListHead() {
  return (
    <div className={styles.listHead} aria-hidden="true">
      <span>中文</span>
      <span>Pinyin</span>
      <span>Meaning</span>
      <span>Category</span>
      <span className={styles.headSeen}>Seen in</span>
      <span></span>
    </div>
  )
}

/** List row: 中文 / Pinyin / Meaning / Category / Seen in / save — the whole row opens the entry. */
export function TermListRow({ entry }: { entry: GlossaryEntry }) {
  return (
    <div className={styles.listRow} data-testid={`term-row-${entry.id}`}>
      <Link to={`/glossary/${entry.id}`} className={styles.listZh} lang="zh-Hans" data-testid={`term-link-${entry.id}`}>
        {entry.simplified}
      </Link>
      <span className={styles.listPinyin}>{entry.pinyin}</span>
      <span className={styles.listSense}>{firstSense(entry)}</span>
      <span className={styles.listCategory}>
        <CategorySwatch category={entry.category} />
        {entry.status === 'retired' ? (
          <span className={styles.retiredTag} data-testid={`term-retired-${entry.id}`}>
            Retired
          </span>
        ) : (
          categoryLabel(entry.category)
        )}
      </span>
      <span className={styles.listSeen} data-testid={`term-seen-${entry.id}`}>
        {entry.seen_in == null ? '' : `${entry.seen_in} articles`}
      </span>
      <span className={styles.saveWrap}>
        <SaveWordButton entry={entry} variant="icon" />
      </span>
    </div>
  )
}
