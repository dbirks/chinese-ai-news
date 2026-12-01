import { useCallback, useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { search, type SearchHit, type SearchResponse } from '../../api/feeds'
import type { GlossaryEntry, PersonHit } from '../../api/types'
import { storyAge } from '../../lib/time'
import styles from './InlineSearch.module.css'

/** Phone layout threshold — must match this module's `@media (max-width: 699px)`. */
const IS_PHONE_QUERY = '(max-width: 699px)'

function subscribePhone(fn: () => void): () => void {
  if (typeof window.matchMedia !== 'function') return () => {}
  const mq = window.matchMedia(IS_PHONE_QUERY)
  mq.addEventListener('change', fn)
  return () => mq.removeEventListener('change', fn)
}

function readPhone(): boolean {
  return typeof window.matchMedia === 'function'
    ? window.matchMedia(IS_PHONE_QUERY).matches
    : typeof window.innerWidth === 'number' && window.innerWidth < 700
}

/** <700px: the search opens as a full-screen sheet instead of the desktop panel. */
function useIsPhone(): boolean {
  return useSyncExternalStore(subscribePhone, readPhone, () => false)
}

/** Suggested queries for the empty-query state (D-033 prototype `sr.tries`). */
const CHIPS = ['生态', '算力', 'kaiyuan', 'agent']

const MAX_TERMS = 3
const MAX_STORIES = 5
const DEBOUNCE_MS = 150
const TABS = ['stories', 'terms', 'people'] as const
type Tab = (typeof TABS)[number]

/** True while the event target is somewhere the user is typing. */
function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || target.tagName === 'INPUT' || target.tagName === 'TEXTAREA'
}

/** True while an IME is composing the key (Chinese/Japanese input): those keys
 * belong to the IME, never to us (D-032 review fix 1). */
function isComposingKey(event: { isComposing?: boolean; keyCode?: number }): boolean {
  return Boolean(event.isComposing) || event.keyCode === 229
}

/** Flat option order for ↑/↓ and Enter: exact first, then stories, terms, people. */
type Option =
  | { kind: 'exact'; entry: GlossaryEntry }
  | { kind: 'story'; hit: SearchHit }
  | { kind: 'term'; entry: GlossaryEntry }
  | { kind: 'person'; hit: PersonHit }

function optionPath(option: Option): string {
  switch (option.kind) {
    case 'exact':
    case 'term':
      return `/glossary/${option.entry.id}`
    case 'story':
      return `/a/${option.hit.id}`
    case 'person':
      return `/people/${option.hit.id}`
  }
}

/**
 * An answer plus the query it answers (D-032 review fix 3). While the user has
 * typed something newer than `q`, the old rows stay on screen dimmed but are not
 * selectable and never count as "no matches" for the pending query.
 */
type Answer = {
  q: string
  exact: GlossaryEntry | null
  terms: GlossaryEntry[]
  people: PersonHit[]
  stories: SearchHit[]
  storyCount: number
}

function toAnswer(q: string, res: SearchResponse): Answer {
  return {
    q,
    exact: res.exact ?? null,
    terms: (res.glossary ?? []).slice(0, MAX_TERMS),
    people: res.people ?? [],
    stories: res.items.slice(0, MAX_STORIES),
    storyCount: typeof res.story_count === 'number' ? res.story_count : res.items.length,
  }
}

const isZh = (s: string) => /[\u4e00-\u9fff]/.test(s)

/** A magnifier glyph, stroked in currentColor. */
function Magnifier({ size = 14 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="11" cy="11" r="8" stroke="currentColor" strokeWidth="2" />
      <path d="m21 21-4.3-4.3" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  )
}

function ArrowRight({ size = 15 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M5 12h14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <path d="m12 5 7 7-7 7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/**
 * Masthead search (D-033): an inline pill that opens a large panel over a blurred
 * page on desktop, or a full-screen tabbed sheet on phones. No props — the masthead
 * positions the slot; this fills it and talks to `search(q)` with a 150ms debounce.
 * The `/search` results page stays the canonical full list ("See all results").
 */
export function InlineSearch() {
  const navigate = useNavigate()
  const location = useLocation()
  const isPhone = useIsPhone()
  const rootRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listboxId = useId()

  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [answer, setAnswer] = useState<Answer | null>(null)
  /** The query whose search failed; an error never describes a different query. */
  const [failedQuery, setFailedQuery] = useState<string | null>(null)
  /** The arrow-key selection, bound to the keystroke and answer it was made on:
   * a new keystroke or a new answer drops it by derivation (D-032 review fix 4).
   * Derived instead of effect-set so a deferred passive effect can never stomp
   * a selection made after it was scheduled. */
  const [selection, setSelection] = useState<{ query: string; answer: Answer | null; index: number }>({
    query: '',
    answer: null,
    index: -1,
  })
  const [tab, setTab] = useState<Tab>('stories')

  const debounceRef = useRef<number | null>(null)
  const requestRef = useRef(0) // stale-response guard

  /** Opening clears the previous query; closing resets everything. */
  const openField = useCallback(() => {
    setOpen((was) => {
      if (!was) {
        requestRef.current += 1
        setQuery('')
        setAnswer(null)
        setFailedQuery(null)
        setTab('stories')
      }
      return true
    })
  }, [])

  const closeField = useCallback((blur: boolean) => {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current)
      debounceRef.current = null
    }
    requestRef.current += 1
    setOpen(false)
    if (blur) inputRef.current?.blur()
  }, [])

  // Debounced live search; stale responses (superseded queries) are ignored and
  // loading keeps the previous results visible (dimmed, see `pending` below).
  useEffect(() => {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current)
      debounceRef.current = null
    }
    requestRef.current += 1 // any in-flight answer is now stale
    const q = query.trim()
    if (!q) return
    const requestId = requestRef.current
    debounceRef.current = window.setTimeout(() => {
      search(q)
        .then((res) => {
          if (requestRef.current !== requestId) return
          setAnswer(toAnswer(q, res))
          setFailedQuery(null)
        })
        .catch(() => {
          if (requestRef.current === requestId) setFailedQuery(q)
        })
    }, DEBOUNCE_MS)
    return () => {
      if (debounceRef.current !== null) window.clearTimeout(debounceRef.current)
    }
  }, [query])

  // Navigation anywhere in the app dismisses the panel/sheet (D-032 review fix 2).
  useEffect(() => {
    closeField(false)
  }, [location.pathname, location.search, closeField])

  // Focus the input on open. On desktop the input is always mounted; on phone the
  // sheet mounts only while open, so focusing here covers both.
  useEffect(() => {
    if (open) inputRef.current?.focus()
  }, [open, isPhone])

  // Body scroll is locked while the phone sheet covers the page.
  useEffect(() => {
    if (!isPhone || !open) return
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = prev
    }
  }, [isPhone, open])

  // Global shortcut: `/` or exactly one of ⌘/Ctrl with K opens and focuses the field.
  // On phone, Esc also closes the sheet wherever focus sits.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && isPhone && open) {
        closeField(true)
        return
      }
      const root = rootRef.current
      const inWidget = root !== null && event.target instanceof Node && root.contains(event.target)
      if (event.key.toLowerCase() === 'k') {
        const exactlyOneMod = (event.ctrlKey || event.metaKey) && !(event.ctrlKey && event.metaKey)
        if (!exactlyOneMod || event.altKey || event.shiftKey) return
        // Never steal the chord from another field (e.g. the results page's own box).
        if (isEditable(event.target) && !inWidget) return
        event.preventDefault()
        openField()
        return
      }
      if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey && !isEditable(event.target)) {
        event.preventDefault()
        openField()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [openField, closeField, isPhone, open])

  // Pointer down outside the root closes (pointerdown, not mousedown: covers touch
  // and pen, D-032 review fix 6). Desktop-only: the phone sheet has no "outside".
  useEffect(() => {
    if (!open || isPhone) return
    const onPointerDown = (event: PointerEvent) => {
      const root = rootRef.current
      if (root && event.target instanceof Node && !root.contains(event.target)) closeField(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [open, isPhone, closeField])

  const trimmed = query.trim()
  const hasQuery = trimmed !== ''
  const fresh = hasQuery && answer !== null && answer.q === trimmed
  const error = hasQuery && failedQuery !== null && failedQuery === trimmed
  /** Typing something the stored answer does not explain. */
  const pending = hasQuery && !fresh
  const shown = hasQuery ? answer : null
  const exact = shown?.exact ?? null
  const stories = shown?.stories ?? []
  const terms = shown?.terms ?? []
  const people = shown?.people ?? []
  const storyCount = shown?.storyCount ?? 0
  const hasBody = stories.length > 0 || terms.length > 0 || people.length > 0
  // Only a fresh answer may be selected or reported as "no matches".
  const selectable = fresh
  const showNoResults = fresh && !exact && !hasBody
  /** Desktop option order: exact → stories → terms → people. */
  const options: Option[] = useMemo(
    () => [
      ...(exact ? [{ kind: 'exact' as const, entry: exact }] : []),
      ...stories.map((hit) => ({ kind: 'story' as const, hit })),
      ...terms.map((entry) => ({ kind: 'term' as const, entry })),
      ...people.map((hit) => ({ kind: 'person' as const, hit })),
    ],
    [exact, stories, terms, people],
  )
  const optionId = (index: number) => `${listboxId}-opt-${index}`
  // The active option is dropped whenever what it could point at changes: a new
  // keystroke, a new answer, or an error replacing the rows (D-032 review fix 4).
  const activeIndex =
    !error && selection.query === query && selection.answer === answer ? selection.index : -1
  const activeOptionId =
    open && selectable && activeIndex >= 0 && activeIndex < options.length ? optionId(activeIndex) : undefined

  const go = useCallback(
    (path: string) => {
      closeField(true)
      navigate(path)
    },
    [closeField, navigate],
  )

  const selectOption = useCallback((option: Option) => go(optionPath(option)), [go])

  const seeAll = useCallback(() => go(`/search?q=${encodeURIComponent(trimmed)}`), [go, trimmed])

  /** Enter with no moved arrow: open the top result (exact → entry, else first
   * story, else first term, else first person), else the results page. */
  const openTopResult = useCallback(() => {
    if (!selectable) {
      seeAll()
      return
    }
    if (exact) go(`/glossary/${exact.id}`)
    else if (stories[0]) go(`/a/${stories[0].id}`)
    else if (terms[0]) go(`/glossary/${terms[0].id}`)
    else if (people[0]) go(`/people/${people[0].id}`)
    else seeAll()
  }, [selectable, exact, stories, terms, people, go, seeAll])

  /** Click / Enter on a rendered row. Superseded rows fall through to see-all. */
  const activate = useCallback(
    (option: Option) => {
      if (selectable) selectOption(option)
      else seeAll()
    },
    [selectable, selectOption, seeAll],
  )

  const selectChip = (chip: string) => {
    setQuery(chip) // the effect above drops any stale selection
    inputRef.current?.focus()
  }

  /** Focus left the widget entirely (Tab out, clicked elsewhere) → close. */
  const onBlurRoot = (event: React.FocusEvent<HTMLDivElement>) => {
    if (isPhone) return // the phone sheet closes on Esc/Cancel/route, not on blur
    const root = rootRef.current
    if (!root) return
    const next = event.relatedTarget
    if (next !== null && root.contains(next)) return
    closeField(false)
  }

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (isComposingKey(event.nativeEvent)) return // the IME owns Enter, arrows and Esc while composing
    switch (event.key) {
      case 'Escape':
        event.preventDefault()
        closeField(true)
        break
      case 'ArrowDown':
      case 'ArrowUp': {
        if (isPhone || !selectable || options.length === 0) break
        event.preventDefault()
        const delta = event.key === 'ArrowDown' ? 1 : -1
        // Clamp (no wrap): before the first row is ↓ into it, past the last is ↓ off the end.
        const next = activeIndex < 0 && delta === 1 ? 0 : activeIndex + delta
        setSelection({ query, answer, index: Math.max(-1, Math.min(options.length - 1, next)) })
        break
      }
      case 'Enter':
        event.preventDefault()
        if (!isPhone && selectable && activeIndex >= 0 && activeIndex < options.length) selectOption(options[activeIndex])
        else openTopResult()
        break
    }
  }

  const emptyState = (
    <div className={styles.emptyBox}>
      <p className={styles.emptyLabel}>Try a Chinese term, its pinyin, or English</p>
      <div className={styles.chips}>
        {CHIPS.map((chip) => (
          <button
            key={chip}
            type="button"
            className={styles.chip}
            lang={isZh(chip) ? 'zh-Hans' : undefined}
            data-testid={`inline-search-chip-${chip}`}
            onClick={() => selectChip(chip)}
          >
            {chip}
          </button>
        ))}
      </div>
    </div>
  )

  // ── phone: full-screen tabbed sheet ──────────────────────────────────
  if (isPhone) {
    return (
      <div ref={rootRef} className={styles.root} role="search">
        {!open ? (
          <button
            type="button"
            className={styles.icon}
            aria-label="Search"
            data-testid="inline-search-icon"
            onClick={openField}
          >
            <span className={styles.iconPill}>
              <Magnifier />
            </span>
          </button>
        ) : (
          <div className={styles.sheet} data-testid="inline-search-dropdown">
            <div className={styles.sheetBar}>
              <span className={styles.sheetField}>
                <Magnifier size={15} />
                <input
                  ref={inputRef}
                  className={styles.sheetInput}
                  type="text"
                  autoComplete="off"
                  placeholder="Terms, pinyin, people, stories"
                  value={query}
                  data-testid="inline-search-input"
                  aria-label="Search articles, people and terms"
                  onChange={(event) => setQuery(event.target.value)}
                  onKeyDown={onKeyDown}
                />
              </span>
              <button type="button" className={styles.cancel} data-testid="inline-search-cancel" onClick={() => closeField(true)}>
                Cancel
              </button>
            </div>
            <div className={styles.sheetGradient} aria-hidden="true" />
            <div className={styles.sheetScroll}>
              {!hasQuery ? emptyState : error ? (
                <p className={styles.noResults} data-testid="inline-search-error">
                  Search is unavailable right now.
                </p>
              ) : (
                <>
                  {exact ? <ExactBanner exact={exact} compact onOpen={() => go(`/glossary/${exact.id}`)} /> : null}
                  {hasBody ? (
                    <>
                      <div className={styles.tabs} role="tablist" aria-label="Search results" data-testid="inline-search-tabs">
                        <TabButton tab="stories" active={tab} onPick={setTab} count={storyCount} />
                        <TabButton tab="terms" active={tab} onPick={setTab} count={terms.length + (exact ? 1 : 0)} />
                        <TabButton tab="people" active={tab} onPick={setTab} count={people.length} />
                      </div>
                      <div className={`${styles.tabList} ${pending ? styles.stale : ''}`}>
                        <TabBody
                          tab={tab}
                          stories={stories}
                          terms={terms}
                          people={people}
                          pending={pending}
                          onStory={(h) => (selectable ? go(`/a/${h.id}`) : seeAll())}
                          onTerm={(e) => (selectable ? go(`/glossary/${e.id}`) : seeAll())}
                          onPerson={(p) => (selectable ? go(`/people/${p.id}`) : seeAll())}
                        />
                      </div>
                    </>
                  ) : showNoResults ? (
                    <p className={styles.noResults} data-testid="inline-search-no-results">
                      No matches for “{trimmed}”. Pinyin works without tones.
                    </p>
                  ) : null}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    )
  }

  // ── desktop: pill + panel over a blurred backdrop ────────────────────
  const message = !hasQuery ? emptyState : error ? (
    <p className={styles.noResults} data-testid="inline-search-error">
      Search is unavailable right now.
    </p>
  ) : showNoResults ? (
    <p className={styles.noResults} data-testid="inline-search-no-results">
      No matches for “{trimmed}”. Pinyin works without tones, e.g. shengtai.
    </p>
  ) : null

  return (
    <div ref={rootRef} className={styles.root} role="search" onBlur={onBlurRoot}>
      <div className={`${styles.field} ${open ? styles.fieldOpen : ''}`} onClick={openField}>
        <span className={styles.magnifier} aria-hidden="true" data-testid="inline-search-icon">
          <Magnifier />
        </span>
        <label className="visually-hidden" htmlFor={`${listboxId}-input`}>
          Search articles, people and terms
        </label>
        <input
          ref={inputRef}
          id={`${listboxId}-input`}
          className={styles.input}
          type="text"
          role="combobox"
          autoComplete="off"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-activedescendant={activeOptionId}
          placeholder={open ? 'Search terms, pinyin, people, stories' : 'Search'}
          value={query}
          data-testid="inline-search-input"
          onFocus={openField}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={onKeyDown}
        />
        {open ? (
          <span className={styles.escChip} aria-hidden="true" data-testid="inline-search-esc">
            esc
          </span>
        ) : null}
      </div>

      {open ? (
        <div className={styles.backdrop} aria-hidden="true" data-testid="inline-search-backdrop" onClick={() => closeField(false)} />
      ) : null}

      {open ? (
        <div
          className={styles.panel}
          data-testid="inline-search-dropdown"
          // Keep focus in the input while a row, chip or link is pressed: otherwise the input's blur closes the
          // panel on pointerdown and the click never lands.
          onMouseDown={(event) => event.preventDefault()}
        >
          {message}
          {/* The listbox is the panel grid: its owned children are the exact option
              (spanning) and the two groups, so it stays axe-clean. */}
          <div
            id={listboxId}
            role="listbox"
            aria-label="Search suggestions"
            aria-busy={pending && !error}
            className={`${styles.body} ${terms.length === 0 && people.length === 0 ? styles.bodyOne : ''} ${pending ? styles.stale : ''}`}
          >
            {hasQuery && !error && (exact !== null || hasBody) ? (
              <>
                {exact ? (
                  <ExactBanner
                    exact={exact}
                    role="option"
                    id={optionId(0)}
                    aria-selected={0 === activeIndex}
                    className={`${styles.exactSpan} ${0 === activeIndex ? styles.rowActive : ''}`}
                    onOpen={() => activate({ kind: 'exact', entry: exact })}
                  />
                ) : null}
                {hasBody ? (
                  <>
                <div role="group" aria-label="Stories" className={styles.storiesCol}>
                  <div className={styles.colHead}>
                    <span className={styles.colHeadLabel}>Stories · {storyCount}</span>
                  </div>
                  {stories.map((hit) => {
                    const index = options.findIndex((o) => o.kind === 'story' && o.hit.id === hit.id)
                    return (
                      <div
                        key={hit.id}
                        id={optionId(index)}
                        role="option"
                        aria-selected={index === activeIndex}
                        className={`${styles.story} ${index === activeIndex ? styles.rowActive : ''}`}
                        data-testid={`inline-search-story-${hit.id}`}
                        onClick={() => activate({ kind: 'story', hit })}
                      >
                        <p className={styles.storyTitle}>{hit.title_en}</p>
                        {hit.teaser.length > 0 ? <p className={styles.teaser}>{hit.teaser.join(' ')}</p> : null}
                        <p className={styles.meta}>
                          <span className={styles.swatch} style={{ background: `var(--sec-${hit.section ?? ''})` }} aria-hidden="true" />
                          <span>{[hit.source.name, storyAge(hit)].filter(Boolean).join(' · ')}</span>
                        </p>
                      </div>
                    )
                  })}
                  {stories.length === 0 ? <p className={styles.noStories}>No stories match.</p> : null}
                </div>
                {terms.length > 0 || people.length > 0 ? (
                <div role="group" aria-label="Related terms and people" className={styles.rightCol}>
                  {terms.length > 0 ? (
                    <div className={styles.rightGroup}>
                      <p className={styles.colHeadLabel} aria-hidden="true">Related terms</p>
                      {terms.map((entry) => {
                        const index = options.findIndex((o) => o.kind === 'term' && o.entry.id === entry.id)
                        return (
                          <div
                            key={entry.id}
                            id={optionId(index)}
                            role="option"
                            aria-selected={index === activeIndex}
                            className={`${styles.term} ${index === activeIndex ? styles.rowActive : ''}`}
                            data-testid={`inline-search-term-${entry.id}`}
                            onClick={() => activate({ kind: 'term', entry })}
                          >
                            <span className={styles.termTop}>
                              <span className={styles.termHanzi} lang="zh-Hans">{entry.simplified}</span>
                              <span className={styles.termPinyin}>{entry.pinyin}</span>
                            </span>
                            <span className={styles.termSense}>{entry.senses[0]?.english ?? ''}</span>
                          </div>
                        )
                      })}
                    </div>
                  ) : null}
                  {people.length > 0 ? (
                    <div className={styles.rightGroup}>
                      <p className={styles.colHeadLabel} aria-hidden="true">People</p>
                      {people.map((hit) => {
                        const index = options.findIndex((o) => o.kind === 'person' && o.hit.id === hit.id)
                        return (
                          <div
                            key={hit.id}
                            id={optionId(index)}
                            role="option"
                            aria-selected={index === activeIndex}
                            className={`${styles.person} ${index === activeIndex ? styles.rowActive : ''}`}
                            data-testid={`inline-search-person-${hit.id}`}
                            onClick={() => activate({ kind: 'person', hit })}
                          >
                            <span className={styles.personName}>{hit.name_en ?? hit.name_zh}</span>
                            {hit.role ? <span className={styles.personRole}>{hit.role}</span> : null}
                          </div>
                        )
                      })}
                    </div>
                  ) : null}
                </div>
                ) : null}
                  </>
                ) : null}
              </>
            ) : null}
          </div>
          <div className={styles.footer}>
            <span aria-hidden="true">↵ open the top result</span>
            {hasQuery ? (
              // Outside the listbox: a listbox may own only option rows (axe aria-required-children).
              <a
                href={`/search?q=${encodeURIComponent(trimmed)}`}
                className={styles.seeAll}
                data-testid="inline-search-see-all"
                onClick={(event) => {
                  event.preventDefault()
                  seeAll()
                }}
              >
                See all results
              </a>
            ) : (
              <span aria-hidden="true">/ to search from anywhere</span>
            )}
            <span aria-hidden="true">esc to close</span>
          </div>
        </div>
      ) : null}
    </div>
  )
}

/** The black exact-match banner. On desktop it doubles as the first listbox option. */
function ExactBanner(
  props: {
    exact: GlossaryEntry
    onOpen: () => void
    compact?: boolean
  } & React.HTMLAttributes<HTMLDivElement>,
) {
  const { exact, onOpen, compact, className, ...rest } = props
  const sense = exact.senses[0]?.english ?? ''
  return (
    <div {...rest} className={`${styles.exact} ${className ?? ''}`} data-testid={`inline-search-exact-${exact.id}`} onClick={onOpen}>
      <span className={styles.exactHanzi} lang="zh-Hans">{exact.simplified}</span>
      <span className={styles.exactCol}>
        <span className={styles.exactLabel}>{compact ? 'Glossary' : 'Glossary · exact match'}</span>
        <span className={styles.exactGloss}>
          <span className={styles.exactPinyin}>{exact.pinyin}</span>
          {sense ? ` · ${sense}` : ''}
        </span>
      </span>
      <span className={styles.exactOpen} aria-hidden="true">
        {compact ? <ArrowRight size={18} /> : <>Open entry ↵ <ArrowRight /></>}
      </span>
    </div>
  )
}

function TabButton(props: { tab: Tab; count: number; active: Tab; onPick: (t: Tab) => void }) {
  const { tab, count, active, onPick } = props
  const labels: Record<Tab, string> = { stories: 'Stories', terms: 'Terms', people: 'People' }
  const isActive = active === tab
  return (
    <button
      type="button"
      role="tab"
      aria-selected={isActive}
      className={`${styles.tab} ${isActive ? styles.tabActive : ''}`}
      data-testid={`inline-search-tab-${tab}`}
      onClick={() => onPick(tab)}
    >
      {labels[tab]} <span className={styles.tabCount}>{count}</span>
    </button>
  )
}

function TabBody(props: {
  tab: Tab
  stories: SearchHit[]
  terms: GlossaryEntry[]
  people: PersonHit[]
  pending: boolean
  onStory: (h: SearchHit) => void
  onTerm: (e: GlossaryEntry) => void
  onPerson: (p: PersonHit) => void
}) {
  const { tab, stories, terms, people, pending, onStory, onTerm, onPerson } = props
  if (tab === 'stories') {
    return (
      <>
        {stories.map((hit) => (
          <div key={hit.id} className={styles.story} data-testid={`inline-search-story-${hit.id}`} onClick={() => onStory(hit)}>
            <p className={styles.storyTitle}>{hit.title_en}</p>
            <p className={styles.meta}>
              <span className={styles.swatch} style={{ background: `var(--sec-${hit.section ?? ''})` }} aria-hidden="true" />
              <span>{[hit.source.name, storyAge(hit)].filter(Boolean).join(' · ')}</span>
            </p>
          </div>
        ))}
        {stories.length === 0 && !pending ? <p className={styles.noStories}>No stories match.</p> : null}
      </>
    )
  }
  if (tab === 'terms') {
    return (
      <>
        {terms.map((entry) => (
          <div key={entry.id} className={styles.term} data-testid={`inline-search-term-${entry.id}`} onClick={() => onTerm(entry)}>
            <span className={styles.termHanzi} lang="zh-Hans">{entry.simplified}</span>
            <span className={styles.termCol}>
              <span className={styles.termPinyin}>{entry.pinyin}</span>
              <span className={styles.termSense}>{entry.senses[0]?.english ?? ''}</span>
            </span>
          </div>
        ))}
        {terms.length === 0 && !pending ? <p className={styles.noStories}>No terms match.</p> : null}
      </>
    )
  }
  return (
    <>
      {people.map((hit) => (
        <div key={hit.id} className={styles.person} data-testid={`inline-search-person-${hit.id}`} onClick={() => onPerson(hit)}>
          <span className={styles.personName}>{hit.name_en ?? hit.name_zh}</span>
          {hit.role ? <span className={styles.personRole}>{hit.role}</span> : null}
        </div>
      ))}
      {people.length === 0 && !pending ? <p className={styles.noStories}>No people match.</p> : null}
    </>
  )
}
