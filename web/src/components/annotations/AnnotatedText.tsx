// Renders one reading segment with its annotation triggers (ANN-03/04, VOC-05/07).
// Text nodes and buttons only: no HTML injection, no links nested in links (ANN-03).
// Desktop: a hover opens the preview card and moving into the card keeps it open; click and Enter
// open a card that stays until Escape/the outside/click-away (hover is never the only way in).
// Phones/tablets: tap opens the same card (ANN-03, NFR-02).
import { useCallback, useMemo, useRef } from 'react'
import type { Annotation } from '../../api/types'
import { splitByAnnotations } from '../../lib/codepoints'
import { splitMath } from '../../lib/math'
import { useReadingPrefs } from '../../lib/prefs'
import { annotateWithPinyin, usePinyinSegmenter, type PinyinToken } from '../../lib/pinyin'
import {
  ContextCard,
  cardIdFor,
  isShowable,
  useAnnotationCards,
  useCanHover,
  type AnnotationWithSense,
} from './ContextCard'
import { MathTex } from './MathTex'
import styles from './annotations.module.css'

export interface AnnotatedTextProps {
  text: string
  annotations: Annotation[]
  layer: 'en' | 'zh' | 'summary'
  /** Mandarin highlights (VOC-05): when false, learning_only annotations are not rendered. */
  learning: boolean
  /** BCP-47 for the segment text, e.g. 'en' or 'zh-Hans'. */
  lang: string
  segmentId: string
  /** Stored with a saved word so the saved view can link back (SAVE-01). */
  articleId?: string
  /** Override the pinyin preference (tests / pages that keep their own control). */
  pinyin?: boolean
}

/** Ruby over one run of Chinese: the word with its pinyin above it, or plain text when unknown. */
function Ruby({ token }: { token: PinyinToken }) {
  if (!token.pinyin) return <>{token.text}</>
  return <ruby className={styles.ruby}>{token.text}<rt>{token.pinyin}</rt></ruby>
}

export function AnnotatedText({
  text,
  annotations,
  layer,
  learning,
  lang,
  segmentId,
  articleId,
  pinyin,
}: AnnotatedTextProps) {
  const prefs = useReadingPrefs()
  const showPinyin = (pinyin ?? prefs.pinyin) && layer === 'zh'
  // D-034: the chunk is fetched on the first switch on; until it lands the text shows without ruby.
  const segmenter = usePinyinSegmenter(showPinyin)
  const canHover = useCanHover()
  const { openId, source, triggerEl, setOpen, scheduleClose, cancelClose } = useAnnotationCards()

  const mine = useMemo(
    () =>
      annotations.filter(
        (ann) =>
          ann.segment_id === segmentId &&
          ann.layer === layer &&
          (learning || !ann.learning_only) &&
          // D-034: never underline a word whose card would open empty (the server filters too).
          isShowable(ann),
      ),
    [annotations, segmentId, layer, learning],
  )
  const chunks = useMemo(() => splitByAnnotations(text, mine), [text, mine])
  const open = openId ? mine.find((ann) => ann.id === openId) ?? null : null
  // A pointer that is currently over one of our triggers keeps its hover card open even while the
  // provider's close timer runs (the card itself calls `cancelClose`, the word must too).
  const hoveredId = useRef<string | null>(null)

  const toggleCard = useCallback(
    (ann: AnnotationWithSense, el: HTMLElement) => {
      if (openId === ann.id && source !== 'hover') setOpen(null)
      else setOpen(ann.id, el, 'click')
    },
    [openId, source, setOpen],
  )

  const onPointerEnter = useCallback(
    (ann: AnnotationWithSense, el: HTMLElement, pointerType: string) => {
      if (!canHover || pointerType !== 'mouse') return
      hoveredId.current = ann.id
      cancelClose()
      if (openId !== ann.id) setOpen(ann.id, el, 'hover')
    },
    [canHover, cancelClose, openId, setOpen],
  )

  const onPointerLeave = useCallback(
    (ann: AnnotationWithSense) => {
      if (hoveredId.current === ann.id) hoveredId.current = null
      if (openId === ann.id && source === 'hover') scheduleClose(ann.id)
    },
    [openId, source, scheduleClose],
  )

  // Chinese with pinyin on: the whole run — inside and outside the triggers — carries ruby over its
  // words (D-034). A curated glossary reading wins over the library's for the annotated word.
  const rubyOf = useCallback(
    (surface: string, curated?: string | null) => {
      if (!showPinyin) return surface
      if (curated) {
        return (
          <ruby className={styles.ruby}>
            {surface}
            <rt>{curated}</rt>
          </ruby>
        )
      }
      const tokens = annotateWithPinyin(surface, segmenter)
      if (!tokens) return surface
      return tokens.map((token, i) => <Ruby key={`${token.text}-${i}`} token={token} />)
    },
    [showPinyin, segmenter],
  )

  return (
    <span className={styles.text} data-segment-id={segmentId} lang={lang}>
      {chunks.map((chunk, index) => {
        if (!chunk.ann) {
          // D-036: a plain run may still carry TeX; ruby never goes inside a formula.
          const parts = splitMath(chunk.text)
          return (
            <span key={`t-${index}`}>
              {parts.map((part, j) =>
                part.kind === 'math' ? (
                  <MathTex key={`t-${index}-${j}`} tex={part.tex} display={part.display} raw={part.raw} />
                ) : (
                  <span key={`t-${index}-${j}`}>{rubyOf(part.text)}</span>
                ),
              )}
            </span>
          )
        }
        const ann = chunk.ann
        const isOpen = openId === ann.id
        const person = ann.kind === 'person' || ann.kind === 'organization'
        const classes = [
          styles.trigger,
          person ? styles.triggerPerson : styles.triggerTerm,
          ann.learning_only ? styles.triggerLearning : '',
          isOpen ? styles.triggerOpen : '',
        ]
          .filter(Boolean)
          .join(' ')
        const curated = showPinyin && ann.glossary?.simplified === chunk.text ? ann.glossary.pinyin : null
        return (
          <button
            key={`${ann.id}-${index}`}
            type="button"
            className={classes}
            aria-haspopup="dialog"
            aria-expanded={isOpen}
            aria-describedby={isOpen ? cardIdFor(ann.id) : undefined}
            data-testid={`ann-${ann.id}`}
            data-kind={ann.kind}
            onClick={(event) => toggleCard(ann, event.currentTarget)}
            onPointerEnter={(event) => onPointerEnter(ann, event.currentTarget, event.pointerType)}
            onPointerLeave={() => onPointerLeave(ann)}
          >
            {rubyOf(chunk.text, curated)}
          </button>
        )
      })}
      {open && (
        <ContextCard
          annotation={open}
          triggerEl={triggerEl}
          articleId={articleId}
          onClose={() => setOpen(null)}
          hoverClosable={canHover && source === 'hover'}
          takeFocus={source !== 'hover'}
          onPointerEnterCard={cancelClose}
          onPointerLeaveCard={() => scheduleClose(open.id)}
        />
      )}
    </span>
  )
}
