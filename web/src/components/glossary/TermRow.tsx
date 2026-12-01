// The reader's pinyin switch (VOC-07, SAVE-02), shared by the saved/review surfaces. The glossary
// browse views show pinyin inline (D-033); this control still governs the review deck and saved
// rows, and it writes the same `prefs.pinyin` flag the article page uses — one preference, one
// source of truth. (The old list-row component was replaced by components/glossary/Cells.tsx.)
import { useReadingPrefs } from '../../lib/prefs'
import styles from './glossary.module.css'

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
