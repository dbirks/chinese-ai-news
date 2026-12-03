// The reading column (READ-01.5–6, READ-02/03, TRN-03, D-033): English only by default, with one
// "Original Chinese" switch in the toolbar above the text. With the switch on, each paragraph's own
// original appears underneath it in a light block — never a per-paragraph control, never a tab set.
// Mandarin highlights and pinyin apply to the layer the reader is looking at.
// Only permitted text is rendered here — a source we may not publish from has no reading column at all.
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import type { Annotation, ArticleView } from '../../api/types'
import { useReadingPrefs } from '../../lib/prefs'
import { decodeFragment } from '../../lib/safe-url'
import { AnnotatedText } from '../annotations/AnnotatedText'
import { ReadingToggles } from '../annotations/ReadingToggles'
import styles from './article.module.css'

type Segment = ArticleView['reading']['segments'][number]

export function segmentAnchorId(id: string): string {
  return `seg-${id}`
}

/** Which languages the permitted text actually contains (READ-02). */
export function availableLanguages(segments: Segment[]): { en: boolean; zh: boolean } {
  return {
    en: segments.some((s) => Boolean(s.en)),
    zh: segments.some((s) => Boolean(s.zh)),
  }
}

export interface ReadingViewProps {
  segments: Segment[]
  annotations: Annotation[]
  articleId: string
  controlsTarget?: HTMLElement | null
}

export function ReadingView({ segments, annotations, articleId, controlsTarget }: ReadingViewProps) {
  const prefs = useReadingPrefs()
  const langs = availableLanguages(segments)
  // English is the reading language; the original is a reader choice, on only for this page view.
  const [showZh, setShowZh] = useState(false)

  // A `#seg-<id>` link should land on that paragraph (READ-03). jsdom has no scrollIntoView.
  useEffect(() => {
    const hash = decodeFragment(window.location.hash)
    if (!hash.startsWith('seg-')) return
    const el = document.getElementById(hash)
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ block: 'start' })
    }
  }, [showZh, segments])

  // A control only appears when it can do something: the switch needs both layers, Mandarin
  // highlights need learning_only annotations on a visible layer, pinyin needs Chinese on the page —
  // it now annotates the whole layer, and switching it on reveals the original (VOC-05/07, D-034).
  const zhOn = showZh && langs.zh
  const showSwitch = langs.en && langs.zh
  const showLearning = annotations.some(
    (a) => a.learning_only && ((a.layer === 'en' && langs.en) || (a.layer === 'zh' && zhOn)),
  )
  const showPinyin = langs.zh

  return (
    <section className={styles.reading} data-testid="reading-view" aria-labelledby="reading-heading">
      <h2 className="visually-hidden" id="reading-heading">
        Article text
      </h2>

      {(showSwitch || showLearning || showPinyin) && controlsTarget ? createPortal(
        <div className={styles.toolbar} data-testid="reading-toggles-row">
          <ReadingToggles
            showZh={showSwitch}
            zh={showZh}
            onZhChange={setShowZh}
            showLearning={showLearning}
            showPinyin={showPinyin}
          />
        </div>, controlsTarget
      ) : null}

      <div className={styles.panel} data-original={zhOn ? 'on' : 'off'} data-pinyin={prefs.pinyin ? 'on' : 'off'}>
        {segments.map((segment) => (
          <SegmentView
            key={segment.id}
            segment={segment}
            english={langs.en}
            original={zhOn}
            annotations={annotations}
            learning={prefs.learning}
            articleId={articleId}
          />
        ))}
      </div>
    </section>
  )
}

/**
 * One paragraph of the reading column. `english` says whether English text is available at all —
 * text we may publish in Chinese only shows as the article text itself, not as an "original"
 * underneath nothing.
 */
function SegmentView({
  segment,
  english,
  original,
  annotations,
  learning,
  articleId,
}: {
  segment: Segment
  english: boolean
  original: boolean
  annotations: Annotation[]
  learning: boolean
  articleId: string
}) {
  const anchorId = segmentAnchorId(segment.id)
  const showEnglish = english && Boolean(segment.en)
  const chineseIsTheText = !english && Boolean(segment.zh)
  const showOriginal = original && Boolean(segment.zh) && english && Boolean(segment.en)

  return (
    <div className={styles.segment} data-segment-id={segment.id} data-kind={segment.kind} id={anchorId}>
      {showEnglish ? (
        <SegmentBody
          segment={segment}
          text={segment.en!}
          layer="en"
          lang="en"
          testId={`segment-${segment.id}`}
          annotations={annotations}
          learning={learning}
          articleId={articleId}
        />
      ) : null}

      {chineseIsTheText ? (
        <SegmentBody
          segment={segment}
          text={segment.zh!}
          layer="zh"
          lang="zh-Hans"
          testId={`segment-${segment.id}`}
          annotations={annotations}
          learning={learning}
          articleId={articleId}
        />
      ) : null}

      {/* The original under its own paragraph — a light block, not a second column (D-033). */}
      {showOriginal ? (
        <div className={styles.zhBlock} data-testid={`original-${segment.id}`}>
          <SegmentBody
            segment={segment}
            text={segment.zh!}
            layer="zh"
            lang="zh-Hans"
            bare
            testId={`original-text-${segment.id}`}
            annotations={annotations}
            learning={learning}
            articleId={articleId}
          />
        </div>
      ) : null}
    </div>
  )
}

function SegmentBody({
  segment,
  text,
  layer,
  lang,
  testId,
  annotations,
  learning,
  articleId,
  bare = false,
}: {
  segment: Segment
  text: string
  layer: 'en' | 'zh'
  lang: string
  testId: string
  annotations: Annotation[]
  learning: boolean
  articleId: string
  /** Inside the Chinese block the text is one paragraph whatever the segment kind says. */
  bare?: boolean
}) {
  // Code is never annotated and never re-flowed: identifiers must survive translation (TRN-03, READ-02).
  if (segment.kind === 'code') {
    return (
      <pre className={styles.code} lang="und" tabIndex={0} data-testid={testId}>
        <code>{text}</code>
      </pre>
    )
  }
  const body = (
    <AnnotatedText
      text={text}
      annotations={annotations}
      layer={layer}
      learning={learning}
      lang={lang}
      segmentId={segment.id}
      articleId={articleId}
    />
  )
  if (!bare && segment.kind === 'h') {
    return (
      <h2 className={styles.sub} data-testid={testId}>
        <span className={styles.subInner}>{body}</span>
      </h2>
    )
  }
  if (!bare && segment.kind === 'quote') {
    return (
      <blockquote className={styles.quote} data-testid={testId}>
        {body}
      </blockquote>
    )
  }
  return (
    <p className={`${styles.p} ${layer === 'zh' ? styles.pZh : ''}`} data-testid={testId}>
      {body}
    </p>
  )
}
