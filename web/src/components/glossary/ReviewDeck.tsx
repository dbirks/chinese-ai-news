// Review mode (SAVE-02, AC-18): one saved word at a time, meaning hidden until revealed.
// No spaced-repetition scheduling in P0 — this is a plain walk through the list.
// Keyboard: Space reveals, ← / → move, Escape exits.
import { useEffect, useRef, useState } from 'react'
import styles from './glossary.module.css'

export interface ReviewItem {
  id: string
  zh: string
  pinyin?: string | null
  english?: string | null
  exampleZh?: string | null
  exampleEn?: string | null
  exampleKind?: string | null
}

function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

export function ReviewDeck({
  items,
  showPinyin = false,
  exampleLabel,
  onExit,
}: {
  items: ReviewItem[]
  showPinyin?: boolean
  /** "Example (generated)" / "Quoted from source" wording from the glossary module (VOC-02). */
  exampleLabel: (kind: string | null) => string
  onExit: () => void
}) {
  const [index, setIndex] = useState(0)
  const [revealed, setRevealed] = useState(false)
  const cardRef = useRef<HTMLDivElement | null>(null)

  const total = items.length
  const step = (delta: number) => {
    setIndex((current) => {
      const next = current + delta
      if (next < 0 || next >= total) return current
      setRevealed(false) // a new card starts with the meaning hidden
      return next
    })
  }

  useEffect(() => {
    cardRef.current?.focus()
  }, [])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onExit()
        return
      }
      if (isTypingTarget(event.target)) return
      if (event.key === ' ' || event.key === 'Space' || event.code === 'Space') {
        // real browsers send key ' ' (code 'Space'); some tooling sends the key name
        event.preventDefault() // don't scroll the page behind the deck
        setRevealed(true)
      } else if (event.key === 'ArrowRight') {
        event.preventDefault()
        step(1)
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault()
        step(-1)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onExit, total])

  const item = items[index]
  if (!item) return null
  const example = item.exampleZh || item.exampleEn ? item : null

  return (
    <div className={styles.deckScrim} data-testid="review-deck">
      <div
        ref={cardRef}
        className={styles.deck}
        role="dialog"
        aria-modal="true"
        aria-label="Review saved words"
        tabIndex={-1}
      >
        <div className={styles.deckHead}>
          <span data-testid="review-progress">
            {index + 1} of {total}
          </span>
          <span>review mode</span>
          <button type="button" className={styles.deckExit} onClick={onExit} data-testid="review-exit">
            Exit
          </button>
        </div>

        <div className={styles.deckTerm} aria-live="polite">
          <span className={styles.deckZh} lang="zh-Hans">
            {item.zh}
          </span>
          {showPinyin && item.pinyin ? (
            <span className={styles.deckPinyin} data-testid="review-pinyin">
              {item.pinyin}
            </span>
          ) : null}
        </div>

        {revealed ? (
          <div className={styles.deckMeaning} data-testid="review-meaning">
            <p className={styles.deckEnglish}>{item.english ?? 'No English meaning saved for this word.'}</p>
            {example?.exampleZh || example?.exampleEn ? (
              <p className={styles.deckExample}>
                <span className={styles.exampleKind}>{exampleLabel(example.exampleKind ?? null)}</span>
                {example.exampleZh ? (
                  <span className={styles.featuredExampleZh} lang="zh-Hans">
                    {example.exampleZh}
                  </span>
                ) : null}
                {example.exampleEn ? <span> — {example.exampleEn}</span> : null}
              </p>
            ) : null}
          </div>
        ) : (
          <p className={styles.deckHidden} data-testid="review-hidden">
            Meaning hidden
          </p>
        )}

        <div className={styles.deckControls}>
          <button
            type="button"
            className={styles.deckBtn}
            onClick={() => step(-1)}
            disabled={index === 0}
            data-testid="review-prev"
          >
            ← Previous
          </button>
          <button
            type="button"
            className={`${styles.deckBtn} ${styles.deckPrimary}`}
            onClick={() => setRevealed(true)}
            disabled={revealed}
            data-testid="review-reveal"
          >
            Reveal meaning
          </button>
          <button
            type="button"
            className={styles.deckBtn}
            onClick={() => step(1)}
            disabled={index >= total - 1}
            data-testid="review-next"
          >
            Next →
          </button>
        </div>
        <p className={styles.deckHint}>Space reveals · ← / → move · Escape exits</p>
      </div>
    </div>
  )
}
