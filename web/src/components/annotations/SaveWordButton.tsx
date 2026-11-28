// Save/unsave control for glossary vocabulary (ANN-04, SAVE-01/03, AC-18).
// Person/organization cards never show this button. State comes from `lib/vocab`, so the same
// word is in sync in the card, on the glossary page and in the saved collection.
import { useMemo } from 'react'
import type { GlossaryEntry } from '../../api/types'
import { isAvailable, useSaved, VOCAB_UNAVAILABLE_MESSAGE } from '../../lib/vocab'
import styles from './annotations.module.css'

export interface SaveWordButtonProps {
  entry: GlossaryEntry
  /** Sense shown "used here" in the card; stored as encounter metadata (SAVE-01). */
  senseId?: string | null
  articleId?: string | null
  /** Surface as printed in the article (may differ from the canonical simplified form). */
  surface?: string
  english?: string
}

export function SaveWordButton({ entry, senseId, articleId, surface, english }: SaveWordButtonProps) {
  const [saved, toggle, error] = useSaved(entry.id)
  // Probed once per mount: private mode / blocked storage must disable the control, not fake a save.
  const available = useMemo(() => isAvailable(), [])

  const payload = {
    id: entry.id,
    surface: surface ?? entry.simplified,
    pinyin: entry.pinyin,
    english: english ?? entry.senses[0]?.english ?? '',
    sense_id: senseId ?? null,
    article_id: articleId ?? null,
  }

  return (
    <div className={styles.saveBlock}>
      <button
        type="button"
        className={`${styles.save} ${saved ? styles.saveOn : ''}`}
        aria-pressed={saved}
        disabled={!available}
        onClick={() => toggle(payload)}
        data-testid="save-word"
      >
        {saved ? 'Saved ✓' : 'Save word'}
      </button>
      {!available || error ? (
        <p className={styles.saveError} role="status" data-testid="save-error">
          {error ?? VOCAB_UNAVAILABLE_MESSAGE}
        </p>
      ) : (
        <p className={styles.saveNote}>Saved on this device only.</p>
      )}
    </div>
  )
}
