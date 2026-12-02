// Reader controls above the text (VOC-05/07, AC-17; D-033 toolbar): the "Original Chinese" switch
// plus "Mandarin highlights" and "Pinyin". Toggling must not move the reader's place, so we
// capture the first visible segment before the state change and restore it after the re-render
// (useLayoutEffect, i.e. before paint).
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

/** One switch: a track, a knob and a label; `role="switch"` carries the state. */
function Switch({
  checked,
  onClick,
  label,
  testId,
}: {
  checked: boolean
  onClick: () => void
  label: string
  testId: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      className={styles.toggle}
      onClick={onClick}
      data-testid={testId}
    >
      <span className={styles.track} aria-hidden="true">
        <span className={styles.knob} />
      </span>
      <span className={styles.toggleLabel}>{label}</span>
    </button>
  )
}

/**
 * The reader switches, in one row. A host that knows what is on screen (the reading view) passes
 * `showZh` / `showLearning` / `showPinyin`; the first two pairs default to true so a plain
 * `<ReadingToggles />` still shows something sensible. With nothing to show, the control renders
 * nothing instead of a dead switch.
 *
 * `zh` / `onZhChange` is the D-033 "Original Chinese" switch: the reading view owns that state
 * because it decides what the switch reveals (the original under each paragraph).
 */
export function ReadingToggles({
  className,
  showZh = false,
  zh = false,
  onZhChange,
  showLearning = true,
  showPinyin = true,
}: {
  className?: string
  /** Show the "Original Chinese" switch (only when the reading really has Chinese segments). */
  showZh?: boolean
  zh?: boolean
  onZhChange?: (next: boolean) => void
  showLearning?: boolean
  showPinyin?: boolean
}) {
  const { learning, pinyin, setLearning, setPinyin } = useReadingPrefs()
  const anchor = useRef<Anchor | null>(null)

  useLayoutEffect(() => {
    if (!anchor.current) return
    restoreAnchor(anchor.current)
    anchor.current = null
  })

  // Scroll restore runs after every render but only acts when a click on this control asked for it.

  const flip = (apply: () => void) => {
    anchor.current = captureAnchor()
    apply()
  }

  const onLearning = useCallback(() => flip(() => setLearning(!learning)), [learning, setLearning])
  // D-034: pinyin is only readable on the Chinese layer, so switching it on reveals that layer too
  // — a switch that appeared to do nothing was the D-033 bug this replaces.
  const onPinyin = useCallback(
    () =>
      flip(() => {
        const next = !pinyin
        setPinyin(next)
        if (next && !zh) onZhChange?.(true)
      }),
    [pinyin, setPinyin, zh, onZhChange],
  )
  const onOriginal = useCallback(
    () => flip(() => onZhChange?.(!zh)),
    [zh, onZhChange],
  )

  if (!showZh && !showLearning && !showPinyin) return null

  return (
    <div className={`${styles.toggles} ${className ?? ''}`} data-testid="reading-toggles">
      {showZh && onZhChange ? (
        <Switch checked={zh} onClick={onOriginal} label="Original Chinese" testId="toggle-zh" />
      ) : null}
      {showPinyin ? <Switch checked={pinyin} onClick={onPinyin} label="Pinyin" testId="toggle-pinyin" /> : null}
      {showLearning ? (
        <Switch checked={learning} onClick={onLearning} label="Mandarin highlights" testId="toggle-learning" />
      ) : null}
    </div>
  )
}
