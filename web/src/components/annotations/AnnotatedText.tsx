// Renders one reading segment with its annotation triggers (ANN-03/04, VOC-05/07).
// Text nodes and buttons only: no HTML injection, no links nested in links (ANN-03).
import { useMemo } from 'react'
import type { Annotation } from '../../api/types'
import { splitByAnnotations } from '../../lib/codepoints'
import { useReadingPrefs } from '../../lib/prefs'
import { ContextCard, cardIdFor, useAnnotationCards, type AnnotationWithSense } from './ContextCard'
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
  const showPinyin = pinyin ?? prefs.pinyin
  const { openId, triggerEl, setOpen } = useAnnotationCards()

  const mine = useMemo(
    () =>
      annotations.filter(
        (ann) => ann.segment_id === segmentId && ann.layer === layer && (learning || !ann.learning_only),
      ),
    [annotations, segmentId, layer, learning],
  )
  const chunks = useMemo(() => splitByAnnotations(text, mine), [text, mine])
  const open = openId ? mine.find((ann) => ann.id === openId) ?? null : null

  const toggleCard = (ann: AnnotationWithSense, el: HTMLElement) => {
    if (openId === ann.id) setOpen(null)
    else setOpen(ann.id, el)
  }

  return (
    <span className={styles.text} data-segment-id={segmentId} lang={lang}>
      {chunks.map((chunk, index) => {
        if (!chunk.ann) return chunk.text
        const ann = chunk.ann
        const isOpen = openId === ann.id
        const person = ann.kind === 'person' || ann.kind === 'organization'
        const classes = [
          styles.trigger,
          person ? styles.triggerPerson : '',
          ann.learning_only ? styles.triggerLearning : '',
          ann.uncertain ? styles.triggerUncertain : '',
        ]
          .filter(Boolean)
          .join(' ')
        const pinyinText = showPinyin && layer === 'zh' ? ann.glossary?.pinyin : undefined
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
          >
            {pinyinText ? (
              <ruby>
                {chunk.text}
                <rt>{pinyinText}</rt>
              </ruby>
            ) : (
              chunk.text
            )}
          </button>
        )
      })}
      {open && (
        <ContextCard
          annotation={open}
          triggerEl={triggerEl}
          articleId={articleId}
          onClose={() => setOpen(null)}
        />
      )}
    </span>
  )
}
