// Save/unsave control for glossary vocabulary (ANN-04, SAVE-01/03, AC-18).
// Person/organization cards never show this control. State comes from `lib/vocab`, so the same
// word is in sync in the card, on the glossary page and in the saved collection.
// Two shapes: `button` (the labelled control the glossary pages use, with its own status line) and
// `icon` (the D-033 bookmark toggle that sits in a card head or a rail row). Both press-state the
// same flag; `SaveWordLimitation` says out loud when the browser will not store anything (AC-18),
// so a compact host can show that in a place with room for a sentence.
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
  /** `button` = labelled control, `icon` = D-033 bookmark toggle. Default `button`. */
  variant?: 'button' | 'icon'
}

/** The prototype's bookmark: an outlined ribbon, gold-filled once the word is saved. */
export function BookmarkIcon({ saved, className }: { saved: boolean; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className ?? styles.bookmark} aria-hidden="true" focusable="false">
      <path
        d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"
        fill={saved ? 'var(--bm-fill)' : 'none'}
        stroke={saved ? 'var(--bm-stroke)' : 'currentColor'}
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function savePayload(
  entry: GlossaryEntry,
  senseId: string | null | undefined,
  articleId: string | null | undefined,
  surface?: string,
  english?: string,
) {
  return {
    id: entry.id,
    surface: surface ?? entry.simplified,
    pinyin: entry.pinyin,
    english: english ?? entry.senses[0]?.english ?? '',
    sense_id: senseId ?? null,
    article_id: articleId ?? null,
  }
}

export function SaveWordButton({
  entry,
  senseId,
  articleId,
  surface,
  english,
  variant = 'button',
}: SaveWordButtonProps) {
  const [saved, toggle, error] = useSaved(entry.id)
  // Probed once per mount: private mode / blocked storage must disable the control, not fake a save.
  const available = useMemo(() => isAvailable(), [])
  const payload = savePayload(entry, senseId, articleId, surface, english)

  if (variant === 'icon') {
    const label = `Save ${entry.simplified}${available ? '' : ' — saving is unavailable in this browser'}`
    return (
      <button
        type="button"
        className={`${styles.saveIcon} ${saved ? styles.saveIconOn : ''}`}
        aria-pressed={saved}
        title={label}
        disabled={!available}
        onClick={() => toggle(payload)}
        data-testid="save-word"
      >
        <BookmarkIcon saved={saved} />
        {/* Same accessible name, and the same reader-facing wording, as the labelled control. */}
        <span className="visually-hidden">{saved ? 'Saved ✓' : 'Save word'}</span>
      </button>
    )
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
      {/* The error has to come from this control's own toggle, not a second store subscription. */}
      {!available || error ? (
        <p className={styles.saveError} role="status" data-testid="save-error">
          {error ?? VOCAB_UNAVAILABLE_MESSAGE}
        </p>
      ) : (
        <p className={styles.saveNote} data-testid="save-note">
          Saved on this device only.
        </p>
      )}
    </div>
  )
}

/**
 * The honest status line for a compact host (a card head, a rail row): it says nothing while saving
 * works and states the browser limitation as soon as it does not (SAVE-03, AC-18). A control that
 * toggles itself reports its own mid-flight error instead.
 */
export function SaveWordLimitation({ entryId, className }: { entryId: string; className?: string }) {
  const [, , error] = useSaved(entryId)
  const available = useMemo(() => isAvailable(), [])
  const message = available ? error : VOCAB_UNAVAILABLE_MESSAGE
  if (!message) return null
  return (
    <p className={`${styles.saveError} ${className ?? ''}`} role="status" data-testid="save-error">
      {message}
    </p>
  )
}
