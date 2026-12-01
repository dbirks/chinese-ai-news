import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { search, SECTION_NAMES, type SearchResponse } from '../../api/feeds'
import type { GlossaryEntry } from '../../api/types'
import { storyAge } from '../../lib/time'
import styles from './InlineSearch.module.css'

/** Suggested queries for the empty-query state (D-032 handoff §2). */
const CHIPS = ['生态', '推理', 'open weights', 'suanli']

const MAX_GLOSSARY = 3
const MAX_STORIES = 4
const DEBOUNCE_MS = 150

/** True while the event target is somewhere the user is typing. */
function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || target.tagName === 'INPUT' || target.tagName === 'TEXTAREA'
}

/** True while an IME is composing the key (Chinese/Japanese input): those keys
 * belong to the IME, never to us (D-032 review fix 1). */
function isComposing(event: React.KeyboardEvent): boolean {
  return event.nativeEvent.isComposing || event.keyCode === 229
}

/** Flat option order for ↑/↓: glossary rows first, then story rows. */
type Option =
  | { kind: 'glossary'; entry: GlossaryEntry }
  | { kind: 'story'; hit: SearchResponse['items'][number] }

/**
 * An answer plus the query it answers (D-032 review fix 3). While the user has
 * typed something newer than `q`, the old rows stay on screen dimmed but are not
 * selectable and never count as "no matches" for the pending query.
 */
type Answer = { q: string; glossary: GlossaryEntry[]; items: SearchResponse['items'] }

/**
 * Masthead inline search with live dropdown (D-032, handoff §2). No props: the
 * masthead positions the slot; this component fills it (field right-aligned,
 * dropdown under the field) and talks to `search(q)` with a 150ms debounce.
 */
export function InlineSearch() {
  const navigate = useNavigate()
  const location = useLocation()
  const rootRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listboxId = useId()

  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [answer, setAnswer] = useState<Answer | null>(null)
  /** The query whose search failed; an error never describes a different query. */
  const [failedQuery, setFailedQuery] = useState<string | null>(null)
  const [activeIndex, setActiveIndex] = useState(-1)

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
        setActiveIndex(-1)
      }
      return true
    })
    inputRef.current?.focus()
  }, [])

  const closeField = useCallback((blur: boolean) => {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current)
      debounceRef.current = null
    }
    requestRef.current += 1
    setOpen(false)
    setActiveIndex(-1)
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
          setAnswer({ q, glossary: res.glossary ?? [], items: res.items })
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

  // Navigation anywhere in the app dismisses the dropdown (review fix 2).
  useEffect(() => {
    closeField(false)
  }, [location.pathname, location.search, closeField])

  // Global shortcut: `/` or exactly one of ⌘/Ctrl with K opens and focuses the field.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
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
  }, [openField])

  // Pointer down outside the root closes (pointerdown, not mousedown: covers
  // touch and pen, review fix 6).
  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: PointerEvent) => {
      const root = rootRef.current
      if (root && event.target instanceof Node && !root.contains(event.target)) closeField(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [open, closeField])

  const trimmed = query.trim()
  const hasQuery = trimmed !== ''
  const fresh = hasQuery && answer !== null && answer.q === trimmed
  const error = hasQuery && failedQuery !== null && failedQuery === trimmed
  /** Typing something the stored answer does not explain. */
  const pending = hasQuery && !fresh
  const shown = hasQuery ? answer : null
  const glossary = (shown?.glossary ?? []).slice(0, MAX_GLOSSARY)
  const stories = (shown?.items ?? []).slice(0, MAX_STORIES)
  const options: Option[] = [
    ...glossary.map((entry) => ({ kind: 'glossary' as const, entry })),
    ...stories.map((hit) => ({ kind: 'story' as const, hit })),
  ]
  // Only a fresh answer may be selected or reported as "no matches".
  const selectable = fresh
  const showNoResults = fresh && options.length === 0
  const optionId = (index: number) => `${listboxId}-opt-${index}`
  const activeOptionId =
    open && selectable && activeIndex >= 0 && activeIndex < options.length ? optionId(activeIndex) : undefined

  // The active option is dropped whenever what it could point at changes: a new
  // keystroke, a new answer, or an error replacing the rows (review fix 4).
  useEffect(() => {
    setActiveIndex(-1)
  }, [query, answer, error])

  const selectOption = (option: Option) => {
    closeField(true)
    navigate(option.kind === 'glossary' ? `/glossary/${option.entry.id}` : `/a/${option.hit.id}`)
  }

  const seeAll = () => {
    closeField(true)
    navigate(`/search?q=${encodeURIComponent(trimmed)}`)
  }

  /** Enter / click: choose a fresh row, otherwise go to the results page. */
  const activate = (option: Option) => {
    if (selectable) selectOption(option)
    else seeAll()
  }

  const selectChip = (chip: string) => {
    setQuery(chip) // the effect above drops any stale selection
    inputRef.current?.focus()
  }

  /** Focus left the widget entirely (Tab out, clicked elsewhere) → close. */
  const onBlurRoot = (event: React.FocusEvent<HTMLDivElement>) => {
    const root = rootRef.current
    if (!root) return
    const next = event.relatedTarget
    if (next !== null && root.contains(next)) return
    closeField(false)
  }

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (isComposing(event)) return // the IME owns Enter, arrows and Esc while composing
    switch (event.key) {
      case 'Escape':
        event.preventDefault()
        closeField(true)
        break
      case 'ArrowDown':
      case 'ArrowUp': {
        if (!selectable || options.length === 0) break
        event.preventDefault()
        const delta = event.key === 'ArrowDown' ? 1 : -1
        // Clamp (no wrap): before the first row is ↓ into it, past the last is ↓ off the end.
        const next = activeIndex < 0 && delta === 1 ? 0 : activeIndex + delta
        setActiveIndex(Math.max(-1, Math.min(options.length - 1, next)))
        break
      }
      case 'Enter': {
        event.preventDefault()
        if (selectable && activeIndex >= 0 && activeIndex < options.length) selectOption(options[activeIndex])
        else seeAll()
        break
      }
    }
  }

  return (
    <div ref={rootRef} className={styles.root} role="search" onBlur={onBlurRoot}>
      <label className="visually-hidden" htmlFor={`${listboxId}-input`}>
        Search articles, people and terms
      </label>
      <div className={`${styles.field} ${open ? styles.fieldOpen : ''}`} onClick={openField}>
        <button
          type="button"
          className={styles.magnifier}
          tabIndex={-1}
          aria-hidden="true"
          data-testid="inline-search-icon"
        >
          <svg width="13" height="13" viewBox="0 0 13 13" fill="none" aria-hidden="true">
            <circle cx="5.5" cy="5.5" r="4" stroke="currentColor" strokeWidth="1.5" />
            <path d="M8.6 8.6 11.8 11.8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
        </button>
        <input
          id={`${listboxId}-input`}
          ref={inputRef}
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
        <div
          className={styles.dropdown}
          data-testid="inline-search-dropdown"
          // Keep focus in the input while a row, chip or link is pressed: otherwise the input's blur closes the
          // panel on pointerdown and the click never lands.
          onMouseDown={(event) => event.preventDefault()}
        >
          {!hasQuery ? (
            <div className={styles.emptyBox}>
              <p className={styles.emptyLabel}>Try a Chinese term, its pinyin, or English</p>
              <div className={styles.chips}>
                {CHIPS.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    className={styles.chip}
                    lang={/[\u4e00-\u9fff]/.test(chip) ? 'zh-Hans' : undefined}
                    data-testid={`inline-search-chip-${chip}`}
                    onClick={() => selectChip(chip)}
                  >
                    {chip}
                  </button>
                ))}
              </div>
            </div>
          ) : error ? (
            <p className={styles.noResults} data-testid="inline-search-error">
              Search is unavailable right now.
            </p>
          ) : showNoResults ? (
            <p className={styles.noResults} data-testid="inline-search-no-results">
              No matches for “{trimmed}”. Pinyin works without tones, e.g. shengtai.
            </p>
          ) : null}
          <div id={listboxId} role="listbox" aria-label="Search suggestions" aria-busy={pending && !error}>
            {hasQuery && !error && !showNoResults ? (<>
              {glossary.length > 0 ? (
                <div role="group" aria-label="Glossary" className={`${styles.group} ${pending ? styles.stale : ''}`}>
                  <p className={styles.groupHeading} aria-hidden="true">Glossary</p>
                  {glossary.map((entry) => {
                    const index = options.findIndex((o) => o.kind === 'glossary' && o.entry.id === entry.id)
                    return (
                      <div
                        key={entry.id}
                        id={optionId(index)}
                        role="option"
                        aria-selected={index === activeIndex}
                        className={`${styles.row} ${styles.glossaryRow} ${index === activeIndex ? styles.rowActive : ''}`}
                        data-testid={`inline-search-glossary-${entry.id}`}
                        onClick={() => activate({ kind: 'glossary', entry })}
                      >
                        <span className={styles.hanzi} lang="zh-Hans">{entry.simplified}</span>
                        <span className={styles.pinyin}>{entry.pinyin}</span>
                        <span className={styles.sense}>{entry.senses[0]?.english ?? ''}</span>
                      </div>
                    )
                  })}
                </div>
              ) : null}
              {stories.length > 0 ? (
                <div role="group" aria-label="Stories" className={`${styles.group} ${pending ? styles.stale : ''}`}>
                  <p className={styles.groupHeading} aria-hidden="true">Stories</p>
                  {stories.map((hit) => {
                    const index = options.findIndex((o) => o.kind === 'story' && o.hit.id === hit.id)
                    const sectionName = hit.section ? (SECTION_NAMES[hit.section] ?? hit.section) : ''
                    return (
                      <div
                        key={hit.id}
                        id={optionId(index)}
                        role="option"
                        aria-selected={index === activeIndex}
                        className={`${styles.row} ${styles.storyRow} ${index === activeIndex ? styles.rowActive : ''}`}
                        data-testid={`inline-search-story-${hit.id}`}
                        onClick={() => activate({ kind: 'story', hit })}
                      >
                        <p className={styles.storyTitle}>{hit.title_en}</p>
                        <p className={styles.storyMeta}>
                          <span className={styles.secSwatch} style={{ background: `var(--sec-${hit.section ?? ''})` }} aria-hidden="true" />
                          {[sectionName, hit.source.name, storyAge(hit)].filter(Boolean).join(' · ')}
                        </p>
                      </div>
                    )
                  })}
                </div>
              ) : null}
            </>) : null}
          </div>
          <div className={styles.footer}>
            {hasQuery ? (
              <a href={`/search?q=${encodeURIComponent(trimmed)}`} className={styles.footerLink} onClick={(event) => { event.preventDefault(); seeAll() }}>
                ↵ See all results
              </a>
            ) : (
              <span>↵ See all results</span>
            )}
            <span>Esc to close</span>
          </div>
        </div>
      ) : null}
    </div>
  )
}
