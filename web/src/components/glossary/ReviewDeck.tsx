// D-033 review deck (SAVE-02, AC-18): the saved words come back as a stack of cards. The front
// card shows only the term and its pinyin; a tap, a click or Space flips it to the meaning; right
// means "knew it", left means "still learning" — by button, by ← / → keys, or by dragging the card
// past 100px on touch/mouse. The answer is stored per word (`lib/vocab.recordReview`) so words you
// got wrong come back sooner next time. Escape exits, the Done screen tallies the pass.
// Styles: ReviewDeck.module.css (colours with no token live there as local custom properties).
import { useCallback, useEffect, useRef, useState } from 'react'
import { exampleKindLabel } from '../../api/glossary'
import styles from './ReviewDeck.module.css'

export interface ReviewItem {
  id: string
  zh: string
  pinyin?: string | null
  english?: string | null
  exampleZh?: string | null
  exampleEn?: string | null
  exampleKind?: string | null
}

/** How long the card takes to fly off, and the release distance that counts as a swipe (prototype). */
const FLY_MS = 260
const SWIPE_PX = 100
/** Movement below this is a tap/click, not a drag: it flips the card instead of answering. */
const TAP_PX = 6

function reducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

function Cross({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </svg>
  )
}

const ArrowLeft = (
  <svg className={styles.btnIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="m12 19-7-7 7-7" />
    <path d="M19 12H5" />
  </svg>
)

const ArrowRight = (
  <svg className={styles.btnIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M5 12h14" />
    <path d="m12 5 7 7-7 7" />
  </svg>
)

export function ReviewDeck({
  items,
  onAnswer,
  onExit,
}: {
  items: ReviewItem[]
  /** Called once per card with the reader's answer, so the page can store it for next time. */
  onAnswer?: (id: string, knew: boolean) => void
  onExit: () => void
}) {
  const [index, setIndex] = useState(0)
  const [flip, setFlip] = useState(false)
  const [anim, setAnim] = useState<'left' | 'right' | null>(null)
  const [tally, setTally] = useState<[number, number]>([0, 0])
  const [drag, setDrag] = useState(false)
  const [dx, setDx] = useState(0)
  const boxRef = useRef<HTMLDivElement | null>(null)
  const startX = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // Refs, not state: a release fires pointerup *and* lostpointercapture in the same tick, and the
  // closure values of both handlers are still the pre-answer ones — without these a swipe would
  // be counted twice.
  const dragRef = useRef(false)
  const answeringRef = useRef(false)

  const total = items.length
  const item = items[index] ?? null
  const done = index >= total
  const answered = Math.min(index, total)

  useEffect(() => {
    boxRef.current?.focus()
  }, [])

  useEffect(
    () => () => {
      if (timer.current !== null) clearTimeout(timer.current)
    },
    [],
  )

  const answer = useCallback(
    (knew: boolean) => {
      const current = items[index]
      if (!current || anim || answeringRef.current) return
      answeringRef.current = true
      const settle = () => {
        timer.current = null
        answeringRef.current = false
        setTally(([k, l]) => [k + (knew ? 1 : 0), l + (knew ? 0 : 1)])
        onAnswer?.(current.id, knew)
        setAnim(null)
        setDx(0)
        setDrag(false)
        setFlip(false)
        setIndex((i) => i + 1)
      }
      setAnim(knew ? 'right' : 'left')
      if (reducedMotion()) settle()
      else timer.current = setTimeout(settle, FLY_MS)
    },
    [anim, index, items, onAnswer],
  )

  // Keyboard: Escape exits, Space/Enter flips, ← / → answer (the prototype's `onKey`).
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onExit()
        return
      }
      if (isTypingTarget(event.target) || done) return
      const target = event.target as HTMLElement | null
      const onButton = target?.tagName === 'BUTTON'
      // real browsers send key ' ' with code 'Space'; some tooling (and testing-library) sends the key name
      if (event.key === ' ' || event.key === 'Space' || event.code === 'Space' || event.key === 'Enter') {
        if (onButton) return // let a focused button handle its own activation
        event.preventDefault() // don't scroll the page behind the deck
        setFlip((f) => !f)
      } else if (event.key === 'ArrowRight') {
        event.preventDefault()
        answer(true)
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault()
        answer(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [answer, done, onExit])

  if (total === 0) return null

  const progress = done ? total : answered + 1
  const pct = total === 0 ? 0 : Math.round((answered / total) * 100)
  const knewBadge = drag && dx > 40
  const learningBadge = drag && dx < -40
  const cardTransform = anim
    ? `translateX(-50%) translateX(${anim === 'right' ? '' : '-'}130%) rotate(${anim === 'right' ? '' : '-'}18deg)`
    : drag
      ? `translateX(-50%) translateX(${dx}px) rotate(${dx / 18}deg)`
      : 'translateX(-50%) rotate(-1.5deg)'

  const endDrag = () => {
    if (!dragRef.current) return
    dragRef.current = false
    const moved = dx
    setDrag(false)
    if (Math.abs(moved) > SWIPE_PX) {
      answer(moved > 0) // answer() clears dx once the card has flown off
      return
    }
    setDx(0)
    if (Math.abs(moved) < TAP_PX) setFlip((f) => !f) // a tap flips the card
  }

  return (
    <div className={styles.scrim} data-testid="review-deck">
      <div
        ref={boxRef}
        className={styles.box}
        role="dialog"
        aria-modal="true"
        aria-label="Review saved words"
        tabIndex={-1}
      >
        <div className={styles.head}>
          <span className={styles.progress} data-testid="review-progress">
            Reviewing · {progress} of {total}
          </span>
          <span className={styles.track} aria-hidden="true">
            <span className={styles.fill} style={{ width: `${pct}%` }} data-testid="review-bar" />
          </span>
          <button type="button" className={styles.exit} onClick={onExit} data-testid="review-exit">
            Exit
            <Cross className={styles.exitIcon} />
          </button>
        </div>

        {item && !done ? (
          <>
            <div className={styles.stage}>
              <span className={`${styles.back} ${styles.back1}`} aria-hidden="true" />
              <span className={`${styles.back} ${styles.back2}`} aria-hidden="true" />
              <div
                className={styles.card}
                style={{
                  transform: cardTransform,
                  opacity: anim ? 0 : 1,
                  transition: drag ? 'none' : undefined,
                }}
                role="button"
                tabIndex={0}
                aria-label={`Card ${progress} of ${total}: ${item.zh}. Activate to show the meaning.`}
                data-testid="review-card"
                onPointerDown={(event) => {
                  if (anim || answeringRef.current || event.button > 0) return
                  startX.current = event.clientX
                  dragRef.current = true
                  setDrag(true)
                  setDx(0)
                  try {
                    event.currentTarget.setPointerCapture?.(event.pointerId)
                  } catch {
                    /* no pointer capture (jsdom, odd pointer id): pointermove still reaches us */
                  }
                }}
                onPointerMove={(event) => {
                  if (dragRef.current) setDx(event.clientX - startX.current)
                }}
                onPointerUp={endDrag}
                onPointerCancel={endDrag}
                onLostPointerCapture={endDrag}
              >
                <span className={styles.cardZh} lang="zh-Hans">
                  {item.zh}
                </span>
                {item.pinyin ? <span className={styles.cardPinyin}>{item.pinyin}</span> : null}
                {flip ? (
                  <span className={styles.cardMeaning} data-testid="review-meaning" aria-live="polite">
                    {item.english || 'No English meaning saved for this word.'}
                    {item.exampleZh || item.exampleEn ? (
                      <span className={styles.cardExample}>
                        <span className={styles.exampleKind}>{exampleKindLabel(item.exampleKind ?? null)}</span>
                        {item.exampleZh ? (
                          <span className={styles.exampleZh} lang="zh-Hans">
                            {item.exampleZh}
                          </span>
                        ) : null}
                        {item.exampleEn ? <span> — {item.exampleEn}</span> : null}
                      </span>
                    ) : null}
                  </span>
                ) : (
                  <span className={styles.cardHint} data-testid="review-hidden">
                    Click or press space to show the meaning
                  </span>
                )}
                {knewBadge ? (
                  <span className={`${styles.stamp} ${styles.stampKnew}`} data-testid="review-stamp-knew">
                    Knew it
                  </span>
                ) : null}
                {learningBadge ? (
                  <span className={`${styles.stamp} ${styles.stampLearning}`} data-testid="review-stamp-learning">
                    Still learning
                  </span>
                ) : null}
              </div>
            </div>

            <div className={styles.controls}>
              <button
                type="button"
                className={`${styles.btn} ${styles.btnLearning}`}
                onClick={() => answer(false)}
                data-testid="review-learning"
              >
                {ArrowLeft}
                Still learning
              </button>
              <span className={styles.keyHint} aria-hidden="true">
                ← → keys
              </span>
              <button
                type="button"
                className={`${styles.btn} ${styles.btnKnew}`}
                onClick={() => answer(true)}
                data-testid="review-knew"
              >
                Knew it
                {ArrowRight}
              </button>
            </div>
            <p className={styles.swipeHint}>On phones, swipe the card left or right.</p>
          </>
        ) : (
          <div className={styles.done} data-testid="review-done">
            <span className={styles.doneTitle}>Done</span>
            <span className={styles.doneTally} data-testid="review-tally">
              Knew {tally[0]} · still learning {tally[1]}
            </span>
            <span className={styles.doneButtons}>
              <button
                type="button"
                className={`${styles.btn} ${styles.btnAccent}`}
                onClick={() => {
                  setIndex(0)
                  setTally([0, 0])
                  setFlip(false)
                  setAnim(null)
                  setDx(0)
                  setDrag(false)
                }}
                data-testid="review-again"
              >
                Review again
              </button>
              <button type="button" className={`${styles.btn} ${styles.btnQuiet}`} onClick={onExit} data-testid="review-back">
                Back to saved words
              </button>
            </span>
          </div>
        )}
      </div>
    </div>
  )
}
