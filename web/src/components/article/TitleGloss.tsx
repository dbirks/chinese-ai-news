// The Chinese title, split into the words the model read (D-033): words that carry pinyin can be
// hovered, focused or tapped to open a small paper card above them; the rest — Latin names,
// punctuation, anything the pipeline could not gloss — stay plain.
// Nothing is invented here: with no `title_gloss` on the record the title prints as one plain
// string, and a card only ever shows the fields that word actually has. The card carries the word,
// its pinyin and its meaning and nothing else — which model made the split is provenance, not
// something a reader needs in a tooltip (D-034).
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import type { TitleGloss as TitleGlossData, TitleWord } from '../../api/types'
import styles from './article.module.css'

export interface TitleGlossProps {
  /** `title_gloss.words` from the article record; absent/null → the title is not split. */
  gloss: TitleGlossData | null | undefined
  /** The Chinese title as published, used verbatim when there is no word split. */
  titleZh: string | null | undefined
}

/** A token is hoverable only when the record actually glossed it (pinyin + meaning). */
function isWord(word: TitleWord): boolean {
  return Boolean(word.pinyin && word.en)
}

export function TitleGloss({ gloss, titleZh }: TitleGlossProps) {
  const words = gloss?.words ?? []
  const [openIndex, setOpenIndex] = useState<number | null>(null)
  const root = useRef<HTMLDivElement | null>(null)
  const cardRef = useRef<HTMLSpanElement | null>(null)

  const close = useCallback(() => setOpenIndex(null), [])
  // Opening on focus and on click are the same gesture for a pointer (pointerdown focuses first),
  // so the click that follows a focus-open must not toggle the card straight shut again.
  const focusOpened = useRef(false)

  // Clamp the open tooltip horizontally so tapping a word near the screen edge never widens the page.
  useLayoutEffect(() => {
    if (openIndex === null) return
    const clamp = () => {
      const el = cardRef.current
      if (!el) return
      const margin = 12
      const vw = document.documentElement.clientWidth
      // Measure unshifted position by clearing any prior shift inline first.
      el.style.setProperty('--zh-card-shift', '0px')
      const rect = el.getBoundingClientRect()
      let shift = 0
      if (rect.right > vw - margin) shift = vw - margin - rect.right
      if (rect.left + shift < margin) shift = margin - rect.left
      const roundedShift = Math.round(shift)
      const arrowLeft = Math.max(14, Math.min(Math.max(14, rect.width - 24), Math.round(24 - roundedShift)))
      el.style.setProperty('--zh-card-shift', `${roundedShift}px`)
      el.style.setProperty('--zh-card-arrow-left', `${arrowLeft}px`)
    }
    clamp()
    window.addEventListener('resize', clamp)
    return () => window.removeEventListener('resize', clamp)
  }, [openIndex])

  // Escape closes the card; a pointer down anywhere else in the page does too (ANN-06).
  useEffect(() => {
    if (openIndex === null) return
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    const onPointerDown = (event: PointerEvent) => {
      if (root.current?.contains(event.target as Node)) return
      close()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onPointerDown, true)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onPointerDown, true)
    }
  }, [openIndex, close])

  if (words.length === 0) {
    if (!titleZh) return null
    return (
      <p className={styles.zhPlain} lang="zh-Hans" data-testid="article-title-zh">
        {titleZh}
      </p>
    )
  }

  return (
    <div className={styles.zhRow} ref={root} data-testid="title-gloss">
      {words.map((word, index) => {
        if (!isWord(word)) {
          return (
            <span key={`${word.zh}-${index}`} className={`${styles.zhPlainToken} ${/^[\u3000-\u303f\uff01-\uff65]+$/.test(word.zh) ? styles.zhPunctuation : ''}`}>
              {word.zh}
            </span>
          )
        }
        const open = openIndex === index
        const cardId = `title-word-${index}`
        return (
          <span key={`${word.zh}-${index}`} className={styles.zhToken}>
            <button
              type="button"
              lang="zh-Hans"
              className={`${styles.zhWord} ${open ? styles.zhWordOpen : ''}`}
              aria-expanded={open}
              aria-describedby={open ? cardId : undefined}
              data-testid={`title-word-${index}`}
              onPointerEnter={(event: ReactPointerEvent<HTMLButtonElement>) => {
                if (event.pointerType === 'mouse') setOpenIndex(index)
              }}
              onPointerLeave={(event: ReactPointerEvent<HTMLButtonElement>) => {
                if (event.pointerType === 'mouse' && openIndex === index) close()
              }}
              onFocus={() => {
                focusOpened.current = true
                setOpenIndex(index)
              }}
              onBlur={() => {
                if (openIndex === index) close()
              }}
              onClick={() => {
                if (focusOpened.current) {
                  focusOpened.current = false
                  return
                }
                setOpenIndex(open ? null : index)
              }}
            >
              {word.zh}
            </button>
            {open && (
              <span
                ref={cardRef}
                className={styles.zhCard}
                role="tooltip"
                id={cardId}
                data-testid={`title-card-${index}`}
              >
                <span className={styles.zhCardPanel}>
                  <span className={styles.zhCardArrow} aria-hidden="true" />
                  <span className={styles.zhCardHead}>
                    <span lang="zh-Hans" className={styles.zhCardHanzi}>
                      {word.zh}
                    </span>
                    <span className={styles.zhCardPinyin}>{word.pinyin}</span>
                  </span>
                  <span className={styles.zhCardMeaning}>{word.en}</span>
                </span>
              </span>
            )}
          </span>
        )
      })}
    </div>
  )
}
