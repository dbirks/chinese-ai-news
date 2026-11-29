// The bilingual reading column (READ-01.5–6, READ-02/03, TRN-03): language tabs, aligned
// segments, paragraph anchors, and code/quote structure that survives translation.
// Only permitted text is rendered here — a summary-only article never gets a simulated body.
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from 'react'
import type { Annotation, ArticleView } from '../../api/types'
import { useReadingPrefs } from '../../lib/prefs'
import { AnnotatedText } from '../annotations/AnnotatedText'
import { captureAnchor, ReadingToggles, restoreAnchor } from '../annotations/ReadingToggles'
import styles from './article.module.css'

export type ReadingLang = 'en' | 'zh' | 'both'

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
}

const TAB_LABELS: Record<ReadingLang, string> = { en: 'English', zh: '中文', both: 'Both' }

export function ReadingView({ segments, annotations, articleId }: ReadingViewProps) {
  const prefs = useReadingPrefs()
  const langs = availableLanguages(segments)
  const defaultLang: ReadingLang = langs.en ? 'en' : 'zh'
  const [lang, setLang] = useState<ReadingLang>(defaultLang)
  const anchor = useRef<ReturnType<typeof captureAnchor> | null>(null)
  const mounted = useRef(false)

  const tabs: ReadingLang[] = langs.en && langs.zh ? ['en', 'zh', 'both'] : langs.en ? ['en'] : ['zh']

  // Switching language keeps the reader next to the same segment (READ-03): capture the first
  // visible segment before the re-render, restore its viewport offset right after (before paint).
  const selectLang = useCallback((next: ReadingLang) => {
    anchor.current = captureAnchor()
    setLang(next)
  }, [])

  useLayoutEffect(() => {
    if (!mounted.current) {
      mounted.current = true
      return
    }
    restoreAnchor(anchor.current)
    anchor.current = null
  }, [lang])

  // A `#seg-<id>` link should land on that paragraph (READ-03). jsdom has no scrollIntoView.
  useEffect(() => {
    const hash = decodeURIComponent(window.location.hash || '')
    if (!hash.startsWith('#seg-')) return
    const el = document.getElementById(hash.slice(1))
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ block: 'start' })
    }
  }, [lang, segments])

  // A control only appears when it can do something on the tab the reader is looking at:
  // Mandarin highlights need learning_only annotations on a visible layer, pinyin needs the
  // 中文 layer to be on screen and to carry annotations (VOC-05/07).
  const showEn = lang !== 'zh'
  const showZh = lang !== 'en'
  const showLearning = annotations.some(
    (a) => a.learning_only && ((a.layer === 'en' && showEn) || (a.layer === 'zh' && showZh)),
  )
  const showPinyin = showZh && annotations.some((a) => a.layer === 'zh')

  // Roving tabindex + arrow keys: a tablist without them is a keyboard trap (READ-02).
  const onTabKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
    event.preventDefault()
    const from = tabs.indexOf(lang)
    const step = event.key === 'ArrowRight' ? 1 : tabs.length - 1
    const next = tabs[(from < 0 ? 0 : from + step) % tabs.length]
    selectLang(next)
    document.getElementById(`reading-tab-${next}`)?.focus()
  }

  return (
    <section className={styles.reading} data-testid="reading-view" aria-labelledby="reading-heading">
      <h2 className="visually-hidden" id="reading-heading">
        Article text
      </h2>

      {showLearning || showPinyin ? (
        <div className={styles.togglesRow} data-testid="reading-toggles-row">
          <ReadingToggles showLearning={showLearning} showPinyin={showPinyin} />
        </div>
      ) : null}

      {tabs.length > 1 ? (
        <div className={styles.tabs} role="tablist" aria-label="Reading language" onKeyDown={onTabKeyDown}>
          {tabs.map((tab) => (
            <button
              key={tab}
              type="button"
              role="tab"
              id={`reading-tab-${tab}`}
              aria-selected={lang === tab}
              aria-controls="reading-panel"
              tabIndex={lang === tab ? 0 : -1}
              className={`${styles.tab} ${lang === tab ? styles.tabActive : ''}`}
              data-testid={`lang-tab-${tab}`}
              onClick={() => selectLang(tab)}
            >
              {TAB_LABELS[tab]}
            </button>
          ))}
        </div>
      ) : null}

      <div
        className={styles.panel}
        role="tabpanel"
        id="reading-panel"
        aria-labelledby={`reading-tab-${lang}`}
        data-lang={lang}
      >
        {segments.map((segment) => (
          <SegmentView
            key={segment.id}
            segment={segment}
            lang={lang}
            showEn={lang !== 'zh'}
            showZh={lang !== 'en'}
            annotations={annotations}
            learning={prefs.learning}
            articleId={articleId}
          />
        ))}
      </div>
    </section>
  )
}

function SegmentView({
  segment,
  lang,
  showEn,
  showZh,
  annotations,
  learning,
  articleId,
}: {
  segment: Segment
  lang: ReadingLang
  showEn: boolean
  showZh: boolean
  annotations: Annotation[]
  learning: boolean
  articleId: string
}) {
  const anchorId = segmentAnchorId(segment.id)
  const isCode = segment.kind === 'code'
  const wrapperClass = [styles.segment, lang === 'both' ? styles.segmentPair : '']
    .filter(Boolean)
    .join(' ')

  return (
    <div className={wrapperClass} data-segment-id={segment.id} data-kind={segment.kind} id={anchorId}>
      <div className={styles.segmentText}>
        {showZh && segment.zh ? (
          <SegmentBody
            segment={segment}
            text={segment.zh}
            layer="zh"
            lang="zh-Hans"
            isCode={isCode}
            annotations={annotations}
            learning={learning}
            articleId={articleId}
          />
        ) : null}
        {showEn && segment.en ? (
          <SegmentBody
            segment={segment}
            text={segment.en}
            layer="en"
            lang="en"
            isCode={isCode}
            annotations={annotations}
            learning={learning}
            articleId={articleId}
          />
        ) : null}
      </div>
      <a
        className={styles.permalink}
        href={`#${anchorId}`}
        aria-label={`Copy link to paragraph ${segment.id}`}
        data-testid={`permalink-${segment.id}`}
        onClick={(event) => copyLink(event, anchorId)}
      >
        ¶
      </a>
    </div>
  )
}

function SegmentBody({
  segment,
  text,
  layer,
  lang,
  isCode,
  annotations,
  learning,
  articleId,
}: {
  segment: Segment
  text: string
  layer: 'en' | 'zh'
  lang: string
  isCode: boolean
  annotations: Annotation[]
  learning: boolean
  articleId: string
}) {
  // Code is never annotated and never re-flowed: identifiers must survive translation (TRN-03, READ-02).
  if (isCode) {
    return (
      <pre className={styles.code} lang="und" tabIndex={0} data-testid={`segment-${segment.id}`}>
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
  if (segment.kind === 'h') {
    return (
      <h2 className={styles.sub} data-testid={`segment-${segment.id}`}>
        <span className={styles.subInner}>{body}</span>
      </h2>
    )
  }
  if (segment.kind === 'quote') {
    return (
      <blockquote className={styles.quote} data-testid={`segment-${segment.id}`}>
        {body}
      </blockquote>
    )
  }
  return (
    <p className={`${styles.p} ${layer === 'zh' ? styles.pZh : ''}`} data-testid={`segment-${segment.id}`}>
      {body}
    </p>
  )
}

/** Paragraph anchor (READ-03): the URL hash changes and the link is copied when the browser allows it. */
function copyLink(event: ReactMouseEvent<HTMLAnchorElement>, anchorId: string): void {
  const url = `${window.location.origin}${window.location.pathname}#${anchorId}`
  const clipboard = navigator.clipboard
  if (clipboard && typeof clipboard.writeText === 'function') {
    clipboard.writeText(url).catch(() => undefined)
  }
  const target = document.getElementById(anchorId)
  if (target && typeof target.scrollIntoView === 'function') target.scrollIntoView({ block: 'start' })
  const link = event.currentTarget
  if (typeof link.focus === 'function') link.focus({ preventScroll: true })
}
