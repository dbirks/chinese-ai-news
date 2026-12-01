// Context card that opens from an annotation trigger (ANN-03/04/06, AC-13).
// The card is always a small anchored popover, on desktop and on phones (NFR-02): never modal,
// no backdrop, no focus trap — the article stays readable and scrollable behind it.
// Exactly one card may be open at a time — `AnnotationCardProvider` holds the open id and trigger.
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
  type RefObject,
} from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router'
import type { Annotation, EntityCard, GlossaryEntry } from '../../api/types'
import { SaveWordButton } from './SaveWordButton'
import styles from './annotations.module.css'
import { modelName } from '../../lib/models'

/**
 * ARCHITECTURE §8's `Annotation` has no `sense_id`, but the storage layer does
 * (`annotation_occurrences.sense_id`). We read it when present to pick the "used here" sense and
 * fall back to the first sense otherwise. The published contract should expose it.
 */
export type AnnotationWithSense = Annotation & { sense_id?: string | null }

export const IS_PHONE_QUERY = '(max-width: 699.98px)'

function subscribePhone(fn: () => void): () => void {
  if (typeof window.matchMedia !== 'function') return () => {}
  const mq = window.matchMedia(IS_PHONE_QUERY)
  mq.addEventListener('change', fn)
  return () => mq.removeEventListener('change', fn)
}

function readPhone(): boolean {
  return typeof window.matchMedia === 'function'
    ? window.matchMedia(IS_PHONE_QUERY).matches
    : window.innerWidth < 700
}

/** <700px: the card keeps the popover shape but is sized and spaced for a narrow viewport (NFR-02). */
export function useIsPhone(): boolean {
  return useSyncExternalStore(subscribePhone, readPhone, () => false)
}

// ── one-card-at-a-time provider ────────────────────────────────────────────

interface OpenState {
  openId: string | null
  /** Trigger that opened the card; focus returns to it on close (ANN-06). */
  triggerEl: HTMLElement | null
}

const IDLE: OpenState = { openId: null, triggerEl: null }

interface CardsApi extends OpenState {
  /** `id` null closes. `el` is the trigger that opened it. */
  setOpen: (id: string | null, el?: HTMLElement | null) => void
}

const CardsContext = createContext<CardsApi | null>(null)

// Fallback store: used when a component tree forgot to mount the provider, so several
// AnnotatedText instances still share one open card instead of each opening their own.
let fallbackState: OpenState = IDLE
const fallbackListeners = new Set<() => void>()

function subscribeFallback(fn: () => void): () => void {
  fallbackListeners.add(fn)
  return () => {
    fallbackListeners.delete(fn)
  }
}

function readFallback(): OpenState {
  return fallbackState
}

export function AnnotationCardProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<OpenState>(IDLE)
  const setOpen = useCallback((id: string | null, el?: HTMLElement | null) => {
    setState(id ? { openId: id, triggerEl: el ?? null } : IDLE)
  }, [])
  const value = useMemo<CardsApi>(() => ({ ...state, setOpen }), [state, setOpen])
  return <CardsContext.Provider value={value}>{children}</CardsContext.Provider>
}

export function useAnnotationCards(): CardsApi {
  const ctx = useContext(CardsContext)
  const state = useSyncExternalStore(subscribeFallback, readFallback, readFallback)
  const openFallback = useCallback((id: string | null, el?: HTMLElement | null) => {
    fallbackState = id ? { openId: id, triggerEl: el ?? null } : IDLE
    fallbackListeners.forEach((fn) => fn())
  }, [])
  const fallbackApi = useMemo<CardsApi>(() => ({ ...state, setOpen: openFallback }), [state, openFallback])
  return ctx ?? fallbackApi
}

// ── the card ───────────────────────────────────────────────────────────────

export interface ContextCardProps {
  annotation: AnnotationWithSense
  /** Element that opened the card: the popover anchors to it and focus returns to it. */
  triggerEl: HTMLElement | null
  articleId?: string
  onClose: () => void
}

const CARD_WIDTH = 340
const GAP = 6
const EDGE = 8

// Phone: same popover, sized down — width min(320px, 100vw - 24px), kept 12px from the viewport edges.
const PHONE_WIDTH = 320
const PHONE_GAP = 8
const PHONE_EDGE = 12

/** Popover width for the current viewport class; also used for the horizontal clamp. */
function popoverWidth(isPhone: boolean): number {
  return isPhone ? Math.min(PHONE_WIDTH, window.innerWidth - PHONE_EDGE * 2) : CARD_WIDTH
}

export function cardIdFor(annotationId: string): string {
  return `cain-card-${annotationId}`
}

export function headingIdFor(annotationId: string): string {
  return `cain-card-heading-${annotationId}`
}

export function ContextCard({ annotation, triggerEl, articleId, onClose }: ContextCardProps) {
  const cardRef = useRef<HTMLDivElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const isPhone = useIsPhone()
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null)
  // Latest onClose for the scroll handler, without re-running the placement effect on every parent render.
  const closeRef = useRef(onClose)
  useEffect(() => {
    closeRef.current = onClose
  }, [onClose])

  // Anchor below the trigger, flip above when the viewport is too short, clamp horizontally (NFR-02).
  useLayoutEffect(() => {
    if (!triggerEl) return
    const gap = isPhone ? PHONE_GAP : GAP
    const edge = isPhone ? PHONE_EDGE : EDGE
    const width = popoverWidth(isPhone)
    const place = () => {
      const rect = triggerEl.getBoundingClientRect()
      const vh = window.innerHeight
      const vw = window.innerWidth
      // On a phone the popover is not modal, so a scrolled-away anchor would strand it: close instead.
      if (isPhone && (rect.bottom < 0 || rect.top > vh || rect.right < 0 || rect.left > vw)) {
        closeRef.current()
        return
      }
      const h = cardRef.current?.offsetHeight || 240
      const fitsBelow = rect.bottom + gap + h <= vh
      const fitsAbove = rect.top - gap - h >= 0
      // Neither side fits (a tall card on a short phone screen): keep the whole card on screen, even if it
      // then covers the word.
      const y = fitsBelow ? Math.max(gap, rect.bottom + gap)
        : fitsAbove ? rect.top - gap - h
          : Math.max(gap, vh - h - gap)
      const x = Math.min(Math.max(rect.left, edge), Math.max(edge, vw - width - edge))
      setPos({ top: y + window.scrollY, left: x + window.scrollX })
    }
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [isPhone, triggerEl, annotation.id])

  // Focus the heading on open and hand focus back to the trigger on close — without scrolling (ANN-06).
  useEffect(() => {
    const openedFrom = document.activeElement as HTMLElement | null
    headingRef.current?.focus({ preventScroll: true })
    return () => {
      const target = triggerEl?.isConnected ? triggerEl : openedFrom?.isConnected ? openedFrom : null
      target?.focus?.({ preventScroll: true })
    }
  }, [triggerEl])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onClose()
      }
    }
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null
      if (!target) return
      if (cardRef.current?.contains(target) || triggerEl?.contains(target)) return
      onClose()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onPointerDown, true)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onPointerDown, true)
    }
  }, [onClose, triggerEl])

  const headingId = headingIdFor(annotation.id)
  const className = [styles.card, isPhone ? styles.cardPhone : ''].filter(Boolean).join(' ')
  return createPortal(
    <div
      ref={cardRef}
      id={cardIdFor(annotation.id)}
      role="dialog"
      aria-modal={isPhone ? undefined : 'false'}
      aria-labelledby={headingId}
      data-testid="context-card"
      data-kind={annotation.kind}
      data-layer={annotation.layer}
      data-phone={isPhone ? 'true' : 'false'}
      className={className}
      style={pos ? { top: pos.top, left: pos.left, width: popoverWidth(isPhone) } : { width: popoverWidth(isPhone) }}
    >
      <div className={styles.header}>
        <CardHeading annotation={annotation} headingRef={headingRef} headingId={headingId} />
        <button
          type="button"
          className={styles.close}
          onClick={onClose}
          aria-label="Close"
          data-testid="card-close"
        >
          ×
        </button>
      </div>
      <CardBody annotation={annotation} articleId={articleId} />
    </div>,
    document.body,
  )
}

function CardHeading({
  annotation,
  headingRef,
  headingId,
}: {
  annotation: AnnotationWithSense
  headingRef: RefObject<HTMLHeadingElement | null>
  headingId: string
}) {
  const entry = annotation.glossary
  const entity = entry ? null : annotation.entity
  // Entities lead with the English name and show the Chinese name beside it (ANN-04).
  const text = entry?.simplified ?? entity?.name_en ?? entity?.name_zh ?? annotation.surface
  const lang = entry || (entity && !entity.name_en) ? 'zh-Hans' : undefined
  const alt = entry
    ? entry.traditional && entry.traditional !== entry.simplified
      ? entry.traditional
      : null
    : entity?.name_en && entity.name_zh && entity.name_zh.trim() !== entity.name_en.trim()
      ? entity.name_zh
      : null
  const altLang = entry?.traditional ? 'zh-Hant' : 'zh-Hans'
  return (
    <h2 ref={headingRef} id={headingId} tabIndex={-1} className={styles.headword} lang={lang}>
      {text}
      {alt && (
        <span className={styles.headAlt} lang={altLang}>
          {' '}
          {alt}
        </span>
      )}
    </h2>
  )
}

function CardBody({ annotation, articleId }: { annotation: AnnotationWithSense; articleId?: string }) {
  if (annotation.entity) return <EntityBody entity={annotation.entity} annotation={annotation} />
  if (annotation.glossary) return <GlossaryBody entry={annotation.glossary} annotation={annotation} articleId={articleId} />
  return (
    <div className={styles.body}>
      {annotation.note ? (
        <>
          <p className={styles.label}>
            Context <span className={styles.tag}>generated note</span>
          </p>
          <p className={styles.note}>{annotation.note}</p>
        </>
      ) : (
        <p className={styles.note}>No context is available for “{annotation.surface}” in this article yet.</p>
      )}
      {annotation.uncertain && <p className={styles.uncertain}>Sense uncertain in this context.</p>}
    </div>
  )
}

function GlossaryBody({
  entry,
  annotation,
  articleId,
}: {
  entry: GlossaryEntry
  annotation: AnnotationWithSense
  articleId?: string
}) {
  const usedId = pickUsedSenseId(entry, annotation.sense_id)
  const senses = useMemo(() => orderSenses(entry.senses, usedId), [entry.senses, usedId])
  const used = entry.senses.find((s) => s.id === usedId) ?? null
  const example = used?.example_zh ? used : entry.senses.find((s) => s.example_zh) ?? null
  const meaning = used?.english ?? entry.senses[0]?.english ?? ''

  return (
    <div className={styles.body}>
      {entry.pinyin && <p className={styles.pinyin}>{entry.pinyin}</p>}

      {annotation.note && (
        <section className={styles.block}>
          <p className={styles.label}>
            In this article <span className={styles.tag}>generated note</span>
          </p>
          <p className={styles.note}>{annotation.note}</p>
        </section>
      )}
      {annotation.uncertain && <p className={styles.uncertain}>Sense uncertain in this context.</p>}

      <section className={styles.block}>
        <p className={styles.label}>Senses</p>
        <ul className={styles.senses}>
          {senses.map((sense) => (
            <li key={sense.id} className={sense.id === usedId ? styles.senseUsed : undefined}>
              <span>{sense.english}</span>
              {sense.id === usedId && <span className={styles.usedTag}>used here</span>}
              {sense.note && <span className={styles.senseNote}> — {sense.note}</span>}
            </li>
          ))}
        </ul>
      </section>

      {example?.example_zh && (
        <section className={styles.block}>
          <p className={styles.label}>
            {example.example_kind === 'sourced_quote' ? 'Quoted from source' : 'Example (generated)'}
          </p>
          <p className={styles.exampleZh} lang="zh-Hans">
            {example.example_zh}
          </p>
          {example.example_en && <p className={styles.exampleEn}>{example.example_en}</p>}
        </section>
      )}

      <SaveWordButton
        entry={entry}
        senseId={usedId}
        articleId={articleId}
        surface={annotation.surface}
        english={meaning}
      />

      <Link to={`/glossary/${entry.id}`} className={styles.more} data-testid="card-glossary-link">
        Open in glossary →
      </Link>
    </div>
  )
}

function EntityBody({ entity, annotation }: { entity: EntityCard; annotation: AnnotationWithSense }) {
  const roles = entity.roles ?? []
  const kind = annotation.kind === 'person' || annotation.kind === 'organization' ? annotation.kind : entity.kind
  const summary = kind === 'person' || kind === 'organization' ? (entity.background ?? null) : null
  // An empty summary is no background at all — say so instead of showing a blank block.
  const background = summary && summary.text_en.trim() ? summary : null
  const note = entity.context_note ?? annotation.note

  /** Reader-facing source label: `Wikipedia` for any *.wikipedia.org page, else the bare hostname (D-031). */
  function sourceLabel(url: string, title: string): string {
    let parsed: URL
    try {
      parsed = new URL(url)
    } catch {
      return title.trim() || url
    }
    const host = parsed.hostname.toLowerCase()
    if (host === 'wikipedia.org' || host.endsWith('.wikipedia.org')) return 'Wikipedia'
    return host.replace(/^www\./, '')
  }

  // One joined source line, capped at three links; the legacy single-source fields are the fallback.
  const sourceItems = (background
    ? background.sources && background.sources.length > 0
      ? background.sources
      : [{ title: background.source_title, url: background.source_url }]
    : []
  ).slice(0, 3)
  const sourceNodes = sourceItems.map((src, index) => [
    index > 0 ? ' · ' : null,
    <a
      key={`${src.url}-${index}`}
      className={styles.sourceLink}
      href={src.url}
      target="_blank"
      rel="noopener noreferrer"
      data-testid={index === 0 ? 'entity-source' : undefined}
    >
      {`${sourceLabel(src.url, src.title)} ↗`}
    </a>,
  ])

  return (
    <div className={styles.body}>
      {background && (
        <section className={styles.block} data-testid="entity-background">
          <p className={styles.bgText}>{background.text_en}</p>
          {sourceNodes.length > 0 && (
            <p className={styles.bgMeta} data-testid="entity-sources">
              {'Sources: '}
              {sourceNodes}
            </p>
          )}
          {background.summarized_by ? (
            <p className={styles.bgMeta} data-testid="entity-attribution">
              {`Written by ${modelName(background.summarized_by) ?? background.summarized_by}`}
            </p>
          ) : null}
        </section>
      )}

      {/* With an intro block the joined card is the whole story — no second "In this article" note (D-031). */}
      {!background && note ? (
        <section className={styles.block}>
          <p className={styles.label}>
            {entity.context_note ? 'In this article' : 'Context'} <span className={styles.tag}>generated note</span>
          </p>
          <p className={styles.note}>{note}</p>
        </section>
      ) : null}

      {!background && !note && <p className={styles.empty}>No background available yet.</p>}

      {roles.length > 0 && (
        <section className={styles.block}>
          <p className={styles.label}>Public roles</p>
          <ul className={styles.roles}>
            {roles.map((role, index) => (
              <li key={`${role.role}-${index}`}>
                <span className={styles.roleName}>{role.role}</span>
                {role.org ? <span className={styles.roleOrg}>{` · ${role.org}`}</span> : null}
                {role.as_of ? <span className={styles.roleAsOf}>{` (as of ${role.as_of})`}</span> : null}
                {role.source_url ? (
                  <>
                    {' '}
                    <a className={styles.sourceLink} href={role.source_url} target="_blank" rel="noopener noreferrer">
                      source
                    </a>
                  </>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      )}

      {entity.status !== 'reviewed' && <p className={styles.warn}>Profile not yet reviewed.</p>}
      {entity.id === null && (
        <p className={styles.warn}>We haven’t confirmed who this is beyond what the article says.</p>
      )}
      {entity.id !== null && (
        <Link to={`/people/${entity.id}`} className={styles.more} data-testid="card-person-link">
          Full profile →
        </Link>
      )}
    </div>
  )
}

/** Prefer the annotation's own sense; a contract gap means the first sense is the contextual default. */
export function pickUsedSenseId(entry: GlossaryEntry, senseId?: string | null): string | null {
  if (senseId && entry.senses.some((s) => s.id === senseId)) return senseId
  return entry.senses[0]?.id ?? null
}

export function orderSenses(senses: GlossaryEntry['senses'], usedId: string | null) {
  if (!usedId) return senses
  const used = senses.filter((s) => s.id === usedId)
  const rest = senses.filter((s) => s.id !== usedId)
  return [...used, ...rest]
}
