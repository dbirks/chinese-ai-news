// Reader controls: "Mandarin highlights" and "Pinyin" (VOC-05/07, AC-17).
// Toggling must not move the reader's place, so we capture the first visible segment before the
// state change and restore it after the re-render (useLayoutEffect, i.e. before paint).
import { useCallback, useLayoutEffect, useRef } from 'react'
import { useReadingPrefs } from '../../lib/prefs'
import styles from './annotations.module.css'

interface Anchor {
  el: Element
  /** Distance from the viewport top at capture time. */
  top: number
  scrollY: number
}

export function captureAnchor(): Anchor | null {
  for (const el of Array.from(document.querySelectorAll('[data-segment-id]'))) {
    const rect = el.getBoundingClientRect()
    if (rect.bottom > 0 && rect.top < window.innerHeight) return { el, top: rect.top, scrollY: window.scrollY }
  }
  return null
}

export function restoreAnchor(anchor: Anchor | null): void {
  if (!anchor?.el.isConnected) return
  const delta = anchor.el.getBoundingClientRect().top - anchor.top
  if (delta !== 0) window.scrollTo(0, anchor.scrollY + delta)
}

export function ReadingToggles({ className }: { className?: string }) {
  const { learning, pinyin, setLearning, setPinyin } = useReadingPrefs()
  const anchor = useRef<Anchor | null>(null)

  useLayoutEffect(() => {
    if (!anchor.current) return
    restoreAnchor(anchor.current)
    anchor.current = null
  })

  // Scroll restore runs after every render but only acts when a click on this control asked for it.

  const onLearning = useCallback(() => {
    anchor.current = captureAnchor()
    setLearning(!learning)
  }, [learning, setLearning])

  const onPinyin = useCallback(() => {
    anchor.current = captureAnchor()
    setPinyin(!pinyin)
  }, [pinyin, setPinyin])

  return (
    <div className={`${styles.toggles} ${className ?? ''}`} data-testid="reading-toggles">
      <button
        type="button"
        role="switch"
        aria-checked={learning}
        className={styles.toggle}
        onClick={onLearning}
        data-testid="toggle-learning"
      >
        <span className={styles.track} aria-hidden="true">
          <span className={styles.knob} />
        </span>
        <span className={styles.toggleLabel}>Mandarin highlights</span>
      </button>
      <button
        type="button"
        role="switch"
        aria-checked={pinyin}
        className={styles.toggle}
        onClick={onPinyin}
        data-testid="toggle-pinyin"
      >
        <span className={styles.track} aria-hidden="true">
          <span className={styles.knob} />
        </span>
        <span className={styles.toggleLabel}>Pinyin</span>
      </button>
    </div>
  )
}
