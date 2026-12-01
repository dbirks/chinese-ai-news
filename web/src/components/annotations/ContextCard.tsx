// Context card that opens from an annotation trigger (ANN-03/04/06, AC-13) in the D-033 card frame.
// One frame for both shapes: a white card with a 1px ink rule and an arrow that points down at the
// word it came from — the compact glossary term card (290px) and the D-031 person/organization
// name card (340px, English name / Chinese name / pinyin, intro, collapsed sources, "Full profile").
// D-034: a card is only ever opened from something it can actually say, and it never names the
// model that wrote the text (provenance lives in the article's "How this was made" block).
// The card is always a small anchored popover, on desktop and on phones (NFR-02): never modal, no
// backdrop, no focus trap — the article stays readable and scrollable behind it.
// Exactly one card may be open at a time — `AnnotationCardProvider` holds the open id and trigger.
// Desktop hover opens a preview card (ANN-03 "optional hover preview"); click, Enter and tap still
// work, so hover is never the only way in.
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
  type RefObject,
  type CSSProperties,
} from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router'
import type { Annotation, EntityCard, GlossaryEntry } from '../../api/types'
import { SaveWordButton, SaveWordLimitation } from './SaveWordButton'
import { ArrowRight } from '../icons/ArrowRight'
import styles from './annotations.module.css'

/**
 * ARCHITECTURE §8's `Annotation` has no `sense_id`, but the storage layer does
 * (`annotation_occurrences.sense_id`). We read it when present to pick the "used here" sense and
 * fall back to the first sense otherwise. The published contract should expose it.
 */
export type AnnotationWithSense = Annotation & { sense_id?: string | null }

/** How a card was opened: only hover-opened cards close when the pointer leaves. */
export type OpenSource = 'click' | 'hover'

export const IS_PHONE_QUERY = '(max-width: 699.98px)'

function subscribeMedia(query: string, fn: () => void): () => void {
  if (typeof window.matchMedia !== 'function') return () => {}
  const mq = window.matchMedia(query)
  mq.addEventListener('change', fn)
  return () => mq.removeEventListener('change', fn)
}

function readMedia(query: string, fallback: boolean): boolean {
  return typeof window.matchMedia === 'function' ? window.matchMedia(query).matches : fallback
}

/** <700px: the card keeps the popover shape but is sized and spaced for a narrow viewport (NFR-02). */
export function useIsPhone(): boolean {
  return useSyncExternalStore(
    (fn) => subscribeMedia(IS_PHONE_QUERY, fn),
    () => readMedia(IS_PHONE_QUERY, window.innerWidth < 700),
    () => false,
  )
}

/** A mouse-driven viewport, where a hover preview is meaningful (ANN-03). */
export function useCanHover(): boolean {
  return useSyncExternalStore(
    (fn) => subscribeMedia(HOVER_QUERY, fn),
    () => readMedia(HOVER_QUERY, false),
    () => false,
  )
}

const HOVER_QUERY = '(hover: hover) and (pointer: fine)'

// ── one-card-at-a-time provider ────────────────────────────────────────────

interface OpenState {
  openId: string | null
  /** Trigger that opened the card; focus returns to it on close (ANN-06). */
  triggerEl: HTMLElement | null
  source: OpenSource | null
}

const IDLE: OpenState = { openId: null, triggerEl: null, source: null }

interface CardsApi extends OpenState {
  /** `id` null closes. `el` is the trigger that opened it, `source` how it was opened. */
  setOpen: (id: string | null, el?: HTMLElement | null, source?: OpenSource | null) => void
  /** Close this card shortly — used by the hover path so the pointer can cross into the card. */
  scheduleClose: (id: string) => void
  /** Cancel a scheduled close (the pointer entered the card). */
  cancelClose: () => void
}

const CardsContext = createContext<CardsApi | null>(null)

/** Delay that lets a pointer travel from the word into the card it opened. */
const HOVER_CLOSE_MS = 180

/** Close timer shared by the provider and the fallback store (one card at a time either way). */
let closeTimer: ReturnType<typeof setTimeout> | null = null

function clearCloseTimer(): void {
  if (closeTimer !== null) {
    clearTimeout(closeTimer)
    closeTimer = null
  }
}

function hoverApi(setState: (id: string | null) => void): Pick<CardsApi, 'scheduleClose' | 'cancelClose'> {
  return {
    scheduleClose: (id) => {
      clearCloseTimer()
      closeTimer = setTimeout(() => {
        closeTimer = null
        setState(id)
      }, HOVER_CLOSE_MS)
    },
    cancelClose: () => clearCloseTimer(),
  }
}

export function AnnotationCardProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<OpenState>(IDLE)
  const setOpen = useCallback((id: string | null, el?: HTMLElement | null, source: OpenSource | null = 'click') => {
    clearCloseTimer()
    setState(id ? { openId: id, triggerEl: el ?? null, source } : IDLE)
  }, [])
  const api = useMemo<CardsApi>(
    () => ({
      ...state,
      setOpen,
      ...hoverApi((id) => setState((prev) => (prev.openId === id && prev.source === 'hover' ? IDLE : prev))),
    }),
    [state, setOpen],
  )
  useEffect(() => clearCloseTimer, [])
  return <CardsContext.Provider value={api}>{children}</CardsContext.Provider>
}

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

export function useAnnotationCards(): CardsApi {
  const ctx = useContext(CardsContext)
  const state = useSyncExternalStore(subscribeFallback, readFallback, readFallback)
  const openFallback = useCallback(
    (id: string | null, el?: HTMLElement | null, source: OpenSource | null = 'click') => {
      clearCloseTimer()
      fallbackState = id ? { openId: id, triggerEl: el ?? null, source } : IDLE
      fallbackListeners.forEach((fn) => fn())
    },
    [],
  )
  const fallbackApi = useMemo<CardsApi>(
    () => ({
      ...state,
      setOpen: openFallback,
      ...hoverApi((id) => {
        if (fallbackState.openId === id && fallbackState.source === 'hover') {
          fallbackState = IDLE
          fallbackListeners.forEach((fn) => fn())
        }
      }),
    }),
    [state, openFallback],
  )
  return ctx ?? fallbackApi
}

// ── the card ───────────────────────────────────────────────────────────────

export interface ContextCardProps {
  annotation: AnnotationWithSense
  /** Element that opened the card: the popover anchors above it and focus returns to it. */
  triggerEl: HTMLElement | null
  articleId?: string
  onClose: () => void
  /** Hover-opened cards close when the pointer leaves them (ANN-03: preview, not a dialog). */
  hoverClosable: boolean
  /** A card that only appeared under the mouse must not move the reader's focus. */
  takeFocus: boolean
  onPointerEnterCard: () => void
  onPointerLeaveCard: () => void
}
/** Card widths (D-033): the glossary term card is 290px, the name card keeps D-031's 340px. */
const TERM_WIDTH = 290
const CARD_WIDTH = 340
const GAP = 10
const EDGE = 8
/** The card sits this far left of the word's own left edge (prototype `left:-18px`). */
const TRIGGER_OFFSET = 18

// Phone: width min(320px, 100vw - 24px), kept 12px from the viewport edges.
const PHONE_WIDTH = 320
const PHONE_GAP = 8
const PHONE_EDGE = 12

/** Popover width for the current viewport class; also used for the horizontal clamp. */
function popoverWidth(isPhone: boolean, entity: boolean): number {
  if (isPhone) return Math.min(PHONE_WIDTH, window.innerWidth - PHONE_EDGE * 2)
  return entity ? CARD_WIDTH : TERM_WIDTH
}

export function cardIdFor(annotationId: string): string {
  return `cain-card-${annotationId}`
}

export function headingIdFor(annotationId: string): string {
  return `cain-card-heading-${annotationId}`
}

interface Place {
  top: number
  left: number
  /** Which side of the word the card ended up on (D-033 prefers above, as the prototype draws it). */
  side: 'above' | 'below'
  /** Left offset of the arrow inside the card, pointing at the word. */
  arrow: number
}

export function ContextCard({
  annotation,
  triggerEl,
  articleId,
  onClose,
  hoverClosable,
  takeFocus,
  onPointerEnterCard,
  onPointerLeaveCard,
}: ContextCardProps) {
  const cardRef = useRef<HTMLDivElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const isPhone = useIsPhone()
  const entity = isEntityCard(annotation)
  const [pos, setPos] = useState<Place | null>(null)
  // Latest onClose for the scroll handler, without re-running the placement effect on every parent render.
  const closeRef = useRef(onClose)
  useEffect(() => {
    closeRef.current = onClose
  }, [onClose])

  // Anchor above the word, flip below when there is no room, clamp horizontally (NFR-02).
  useLayoutEffect(() => {
    if (!triggerEl) return
    const gap = isPhone ? PHONE_GAP : GAP
    const edge = isPhone ? PHONE_EDGE : EDGE
    const width = popoverWidth(isPhone, entity)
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
      const above = rect.top - gap - h
      const below = rect.bottom + gap
      const fitsAbove = above >= edge
      const fitsBelow = below + h <= vh - edge
      // Neither side fits (a tall card on a short phone screen): keep the whole card on screen.
      const y = fitsAbove || !fitsBelow ? Math.max(edge, above) : below
      const x = Math.min(Math.max(rect.left - TRIGGER_OFFSET, edge), Math.max(edge, vw - width - edge))
      setPos({
        top: y + window.scrollY,
        left: x + window.scrollX,
        side: y < rect.top ? 'above' : 'below',
        arrow: Math.min(Math.max(rect.left + rect.width / 2 - x - 5, 14), width - 24),
      })
    }
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [isPhone, entity, triggerEl, annotation.id])

  // Focus the heading on open and hand focus back to the trigger on close — without scrolling
  // (ANN-06). A card that only appeared under the mouse must not steal the reader's focus.
  useEffect(() => {
    if (!takeFocus) return
    const openedFrom = document.activeElement as HTMLElement | null
    headingRef.current?.focus({ preventScroll: true })
    return () => {
      const target = triggerEl?.isConnected ? triggerEl : openedFrom?.isConnected ? openedFrom : null
      target?.focus?.({ preventScroll: true })
    }
  }, [triggerEl, takeFocus])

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
  const className = [styles.card, isPhone ? styles.cardPhone : '', entity ? styles.cardEntity : styles.cardTerm]
    .filter(Boolean)
    .join(' ')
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
      data-side={pos?.side ?? 'above'}
      className={className}
      style={
        {
          ...(pos ? { top: pos.top, left: pos.left } : {}),
          width: popoverWidth(isPhone, entity),
          [ARROW_VAR]: `${pos?.arrow ?? 24}px`,
        } as CSSProperties
      }
      onPointerEnter={hoverClosable ? onPointerEnterCard : undefined}
      onPointerLeave={hoverClosable ? onPointerLeaveCard : undefined}
    >
      <span className={styles.arrow} aria-hidden="true" />
      <div className={styles.cardInner}>
        <div className={styles.header}>
          <span className={styles.headline}>
            <CardHeading annotation={annotation} headingRef={headingRef} headingId={headingId} />
            {cardPinyin(annotation)}
          </span>
          {entryOf(annotation) && !isEntityCard(annotation) ? (
            <SaveWordButton
              entry={annotation.glossary!}
              senseId={pickUsedSenseId(annotation.glossary!, annotation.sense_id)}
              articleId={articleId}
              surface={annotation.surface}
              english={usedMeaning(annotation)}
              variant="icon"
            />
          ) : null}
          {/* Phones have no Escape key: the close control stays (ANN-06). On desktop the card closes on
              Escape, on the outside, or when the pointer leaves it — no × cluttering the D-033 frame. */}
          {isPhone ? (
            <button
              type="button"
              className={styles.close}
              onClick={onClose}
              aria-label="Close"
              data-testid="card-close"
            >
              ×
            </button>
          ) : null}
        </div>
        <CardBody annotation={annotation} />
      </div>
    </div>,
    document.body,
  )
}

/** Custom property that puts the card's arrow under the word it came from. */
const ARROW_VAR = '--card-arrow-left'

/** Person / organization annotations read as name cards; everything else as a term card. */
function isEntityCard(annotation: AnnotationWithSense): boolean {
  if (annotation.glossary) return false
  const kind = annotation.kind
  return (kind === 'person' || kind === 'organization') && annotation.entity !== null && annotation.entity !== undefined
}

/** The card this annotation would open is the name card, i.e. it needs a profiled intro to say anything. */
function showsNameCard(annotation: AnnotationWithSense): boolean {
  return annotation.entity !== null && annotation.entity !== undefined && !annotation.glossary
}

/** A profiled intro is an English background summary with text in it (D-034: the only thing a name card leads with). */
export function hasProfiledIntro(entity: EntityCard | null | undefined): boolean {
  const text = entity?.background?.text_en
  return typeof text === 'string' && text.trim() !== ''
}

/** Does the glossary card for this annotation have a meaning or a note to show? */
function termCardHasCopy(annotation: AnnotationWithSense): boolean {
  const entry = annotation.glossary
  if (!entry) return false
  if (annotation.note?.trim()) return true
  const used = entry.senses.find((s) => s.id === pickUsedSenseId(entry, annotation.sense_id)) ?? entry.senses[0]
  return Boolean(used?.english.trim() || used?.note?.trim())
}

/**
 * Whether an annotation deserves a trigger at all (D-034): the projection drops what it cannot
 * explain, and this is the same rule applied again in the browser, so an annotation that arrives
 * from an older snapshot or a hand-edited fixture still never underlines a word whose card would
 * be empty. An annotation is showable when its card would carry copy:
 *
 * - `uncertain` picks are never shown — a guess is not context;
 * - a name (person/organization) needs its profiled English intro;
 * - a glossary term needs its sense or its note;
 * - anything else needs its own contextual note.
 */
export function isShowable(annotation: AnnotationWithSense): boolean {
  if (annotation.uncertain) return false
  if (showsNameCard(annotation)) return hasProfiledIntro(annotation.entity)
  if (annotation.glossary) return termCardHasCopy(annotation)
  return Boolean(annotation.note?.trim())
}

function entryOf(annotation: AnnotationWithSense): GlossaryEntry | null {
  return annotation.glossary ?? null
}

function usedMeaning(annotation: AnnotationWithSense): string {
  const entry = annotation.glossary
  if (!entry) return ''
  const used = entry.senses.find((s) => s.id === pickUsedSenseId(entry, annotation.sense_id))
  return used?.english ?? entry.senses[0]?.english ?? ''
}

/** Pinyin beside the hanzi in the card's title row (omitted when the entry has none). */
function cardPinyin(annotation: AnnotationWithSense): ReactNode {
  const entry = annotation.glossary
  if (!entry || !entry.pinyin) return null
  return <span className={styles.headPinyin}>{entry.pinyin}</span>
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
  if (entry) {
    return (
      <h2 ref={headingRef} id={headingId} tabIndex={-1} className={styles.headword} lang="zh-Hans">
        {entry.simplified}
      </h2>
    )
  }
  // D-034 name card: English name, Chinese name and pinyin on their own lines. A name the record
  // only has in one language gets one line; nothing is invented to fill the others.
  const nameZh = entity?.name_zh?.trim() || null
  const nameEn = entity?.name_en?.trim() || null
  const first = nameEn ?? nameZh ?? annotation.surface
  const pinyin = nameZh && entity?.name_pinyin?.trim() ? entity.name_pinyin.trim() : null
  return (
    <h2
      ref={headingRef}
      id={headingId}
      tabIndex={-1}
      className={styles.nameHeading}
      data-testid="card-name-heading"
    >
      <span className={styles.nameEn} lang={nameEn ? 'en' : 'zh-Hans'}>
        {first}
      </span>
      {nameZh && nameEn && nameEn !== nameZh && /\p{Script=Han}/u.test(nameZh) ? (
        <span className={styles.nameZh} lang="zh-Hans">
          {nameZh}
        </span>
      ) : null}
      {pinyin ? <span className={styles.namePinyin}>{pinyin}</span> : null}
    </h2>
  )
}

function CardBody({ annotation }: { annotation: AnnotationWithSense }) {
  if (annotation.entity && !annotation.glossary) return <EntityBody entity={annotation.entity} annotation={annotation} />
  if (annotation.glossary) return <GlossaryBody entry={annotation.glossary} annotation={annotation} />
  // Only a contextual note is left; `isShowable` has already refused to open a card without one.
  return (
    <div className={styles.body}>
      {annotation.note ? (
        <>
          <p className={styles.label}>
            Context <span className={styles.tag}>generated note</span>
          </p>
          <p className={styles.note}>{annotation.note}</p>
        </>
      ) : null}
    </div>
  )
}

/**
 * The D-033 term card: the sense used in this passage, the article-specific note, the other
 * readings this entry also has (ANN-05 keeps contextual use apart from them), and the link to the
 * fuller entry. The hanzi, pinyin and bookmark live in the card head.
 */
function GlossaryBody({ entry, annotation }: { entry: GlossaryEntry; annotation: AnnotationWithSense }) {
  const usedId = pickUsedSenseId(entry, annotation.sense_id)
  const used = entry.senses.find((s) => s.id === usedId) ?? null
  const meaning = used?.english ?? entry.senses[0]?.english ?? ''
  const others = entry.senses.filter((s) => s.id !== usedId).map((s) => s.english.trim())
  const note = annotation.note ?? used?.note ?? null

  return (
    <div className={styles.termBody}>
      {meaning ? <p className={styles.termMeaning}>{meaning}</p> : null}

      {note ? (
        <p className={styles.termNote}>
          {note} <span className={styles.tag}>generated note</span>
        </p>
      ) : null}

      {others.length > 0 && (
        <p className={styles.termOther} data-testid="term-other">
          <span className={styles.label}>Also</span>
          {others.join('; ')}
        </p>
      )}

      <SaveWordLimitation entryId={entry.id} />

      <div className={styles.termFoot}>
        <Link to={`/glossary/${entry.id}`} className={styles.termLink} data-testid="card-glossary-link">
          Glossary entry <ArrowRight className={styles.linkArrow} />
        </Link>
      </div>
    </div>
  )
}

/** The host a source lives on, with Wikipedia told apart from its mirrors (D-031). */
function sourceHost(url: string): string {
  try {
    const hostname = new URL(url).hostname.toLowerCase()
    return hostname === 'wikipedia.org' || hostname.endsWith('.wikipedia.org') ? 'wikipedia.org' : hostname
  } catch {
    return url
  }
}

/** Reader-facing source label: `Wikipedia` for any *.wikipedia.org page, else the bare hostname (D-031). */
function sourceLabel(url: string, title: string): string {
  const host = sourceHost(url)
  if (host === 'wikipedia.org') return 'Wikipedia'
  if (host === url) return title.trim() || url // unparseable: the title, else the string we were given
  return host.replace(/^www\./, '')
}

/**
 * The intro's sources, behind one collapsed line (D-034): most readers want the intro, not the
 * bibliography, but the links stay one click away and are read in place when opened. Two sources on
 * one host are told apart by their titles, never by a duplicated hostname (D-031).
 */
function SourcesDisclosure({ sources }: { sources: { title: string; url: string }[] }) {
  const [open, setOpen] = useState(false)
  const listId = useId()
  if (sources.length === 0) return null
  const labelFor = (src: { title: string; url: string }): string =>
    sources.filter((other) => sourceHost(other.url) === sourceHost(src.url)).length > 1
      ? src.title.trim() || sourceLabel(src.url, src.title)
      : sourceLabel(src.url, src.title)
  return (
    <section className={styles.sources} data-testid="entity-sources">
      <button
        type="button"
        className={styles.sourcesToggle}
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={() => setOpen((prev) => !prev)}
        data-testid="entity-sources-toggle"
      >
        {`Sources (${sources.length})`}
        <span className={styles.chevron} aria-hidden="true" data-open={open || undefined} />
      </button>
      {open ? (
        <ul className={styles.sourceList} id={listId}>
          {sources.map((src, index) => (
            <li key={`${src.url}-${index}`}>
              <a
                className={styles.sourceLink}
                href={src.url}
                target="_blank"
                rel="noopener noreferrer"
                data-testid={index === 0 ? 'entity-source' : undefined}
              >
                {`${labelFor(src)} ↗`}
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}

function EntityBody({ entity, annotation }: { entity: EntityCard; annotation: AnnotationWithSense }) {
  const roles = entity.roles ?? []
  const kind = annotation.kind === 'person' || annotation.kind === 'organization' ? annotation.kind : entity.kind
  const summary = kind === 'person' || kind === 'organization' ? (entity.background ?? null) : null
  // An empty summary is no intro at all; `isShowable` already refused to underline such a name.
  const background = summary && summary.text_en.trim() ? summary : null
  const note = entity.context_note ?? annotation.note

  // The legacy single-source fields are the fallback for older snapshots.
  const sourceItems = background
    ? background.sources && background.sources.length > 0
      ? background.sources
      : [{ title: background.source_title, url: background.source_url }]
    : []

  return (
    <div className={styles.body}>
      {background && (
        <section className={styles.block} data-testid="entity-background">
          <p className={styles.bgText}>{background.text_en}</p>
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

      {background ? <SourcesDisclosure sources={sourceItems} /> : null}

      {entity.id !== null && (
        <div className={styles.moreFoot}>
          <Link to={`/people/${entity.id}`} className={styles.more} data-testid="card-person-link">
            Full profile <ArrowRight className={styles.linkArrow} />
          </Link>
        </div>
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
