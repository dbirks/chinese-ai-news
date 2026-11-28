// One searchable glossary row (VOC-03): headword, traditional form, pinyin (only when the reader
// turned pinyin on), first English sense, category chip and a compact save toggle (SAVE-01).
// The headword links to the full entry; the save button is separate so the two never nest.
import { Link } from 'react-router'
import type { GlossaryEntry } from '../../api/types'
import { categoryLabel } from '../../api/glossary'
import { useReadingPrefs } from '../../lib/prefs'
import { useSaved } from '../../lib/vocab'
import styles from './glossary.module.css'

/**
 * The reader's pinyin switch (VOC-07, SAVE-02). Same `prefs.pinyin` flag the article page uses, so
 * turning it on here also turns it on there — one preference, one source of truth.
 */
export function PinyinSwitch({ className = '' }: { className?: string }) {
  const { pinyin, setPinyin } = useReadingPrefs()
  return (
    <button
      type="button"
      role="switch"
      aria-checked={pinyin}
      className={`${styles.pinyinToggle} ${pinyin ? styles.pinyinToggleOn : ''} ${className}`}
      onClick={() => setPinyin((prev) => !prev)}
      data-testid="toggle-pinyin"
    >
      <span className={styles.track} aria-hidden="true">
        <span className={styles.knob} />
      </span>
      Pinyin
    </button>
  )
}

export interface TermRowProps {
  entry: GlossaryEntry
  /** Reader preference (VOC-07): pinyin is hidden unless the reader asked for it. */
  showPinyin: boolean
}

export function TermRow({ entry, showPinyin }: TermRowProps) {
  const [saved, toggle, error] = useSaved(entry.id)
  const sense = entry.senses[0]?.english ?? ''
  const traditional = entry.traditional && entry.traditional !== entry.simplified ? entry.traditional : null
  const savePayload = {
    id: entry.id,
    surface: entry.simplified,
    pinyin: entry.pinyin,
    english: sense,
    sense_id: entry.senses[0]?.id ?? null,
    article_id: null,
  }

  return (
    <li className={styles.row} data-testid={`term-row-${entry.id}`}>
      <div className={styles.termMain}>
        <Link to={`/glossary/${entry.id}`} className={styles.zh} lang="zh-Hans" data-testid={`term-link-${entry.id}`}>
          {entry.simplified}
        </Link>
        {traditional ? (
          <span className={styles.trad} lang="zh-Hant">
            {traditional}
          </span>
        ) : null}
        {showPinyin && entry.pinyin ? (
          <span className={styles.pinyin} data-testid={`term-pinyin-${entry.id}`}>
            {entry.pinyin}
          </span>
        ) : null}
        <span className={styles.english}>{sense || 'No English sense recorded yet.'}</span>
      </div>

      <div className={styles.termAside}>
        <span className={styles.category}>{categoryLabel(entry.category)}</span>
        {entry.status === 'retired' ? (
          <span className={styles.retired} data-testid={`term-retired-${entry.id}`}>
            Retired
          </span>
        ) : null}
        <div className={styles.saveRow}>
          <button
            type="button"
            className={saved ? styles.saveOn : styles.save}
            aria-pressed={saved}
            onClick={() => toggle(savePayload)}
            data-testid={`term-save-${entry.id}`}
          >
            {saved ? 'Saved ✓' : 'Save'}
          </button>
          {error ? (
            <p className={styles.saveError} role="status" data-testid={`term-save-error-${entry.id}`}>
              {error}
            </p>
          ) : null}
        </div>
      </div>
    </li>
  )
}
