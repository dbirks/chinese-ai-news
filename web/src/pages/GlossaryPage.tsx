// /glossary — D-033 glossary browse (VOC-03/04): a black title band with the live term count and
// the search field, then a category-chip row (All + technical/industry/policy/culture) and a
// List/Cards switch. Cards (default) open the word of the day as a 2×2 black tile followed by
// entry cards; List is a table with a Seen-in column. Search (Chinese / toneless pinyin / English)
// and the category live in the URL, so any browse state is shareable and back/forward-safe.
// The count is honest: the API's `total` when it reports one, else the loaded count with a "+"
// while more pages exist — never an invented number.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { getFeaturedWord, getGlossary, categoryLabel } from '../api/glossary'
import type { FeaturedWord, GlossaryEntry } from '../api/types'
import { useWordOfDay } from '../components/home/useWordOfDay'
import { PageBand } from '../components/PageBand'
import { ListHead, TermCard, TermListRow, WodCard, WodListStrip } from '../components/glossary/Cells'
import { CategoryChips, ViewSwitch, type GlossaryView } from '../components/glossary/Filters'
import styles from './GlossaryPage.module.css'

function plural(n: number): string {
  return n === 1 ? 'term' : 'terms'
}

/** "{n} terms" — the API's total when present, else the loaded count with "+" while pages remain. */
function countText(feed: Feed): string {
  if (feed.total != null) return `${feed.total} ${plural(feed.total)}`
  if (feed.cursor) return `${feed.items.length}+ terms`
  return `${feed.items.length} ${plural(feed.items.length)}`
}

function GlossarySkeleton() {
  return (
    <div className={styles.skeleton} data-testid="glossary-loading" aria-busy="true">
      <span className="visually-hidden">Loading glossary…</span>
      {[0, 1, 2, 3, 4, 5].map((row) => (
        <div className={styles.skelCard} key={row} />
      ))}
    </div>
  )
}

type Feed = {
  key: string
  items: GlossaryEntry[]
  cursor: string | null
  total: number | null
  status: 'loading' | 'ready' | 'more' | 'error'
}

export function GlossaryPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const urlQuery = searchParams.get('q') ?? ''
  const category = searchParams.get('category') ?? ''
  const [term, setTerm] = useState(urlQuery)
  const [view, setView] = useState<GlossaryView>('cards')
  const inputRef = useRef<HTMLInputElement | null>(null)
  const [feed, setFeed] = useState<Feed | null>(null)
  const [nonce, setNonce] = useState(0)

  // URL → input on back/forward or a shared link, but never over what the reader is typing.
  useEffect(() => {
    setTerm((prev) => (prev === urlQuery ? prev : document.activeElement === inputRef.current ? prev : urlQuery))
  }, [urlQuery])

  // input → URL after a short pause (replace, so the back button leaves the search alone).
  useEffect(() => {
    if (term === urlQuery) return
    const timer = setTimeout(() => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          const trimmed = term.trim()
          if (trimmed) next.set('q', trimmed)
          else next.delete('q')
          next.delete('cursor')
          return next
        },
        { replace: true },
      )
    }, 250)
    return () => clearTimeout(timer)
  }, [term, urlQuery, setSearchParams])

  const feedKey = `q=${urlQuery}&category=${category}`

  useEffect(() => {
    let alive = true
    getGlossary({ q: urlQuery, category: category || null })
      .then((page) => {
        if (alive)
          setFeed({ key: feedKey, items: page.items, cursor: page.next_cursor, total: page.total ?? null, status: 'ready' })
      })
      .catch(() => {
        if (alive) setFeed({ key: feedKey, items: [], cursor: null, total: null, status: 'error' })
      })
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [feedKey, nonce])

  const loadMore = useCallback(() => {
    if (!feed || feed.key !== feedKey || feed.status !== 'ready' || !feed.cursor) return
    const cursor = feed.cursor
    const base = feed
    setFeed({ ...base, status: 'more' })
    getGlossary({ q: urlQuery, category: category || null, cursor })
      .then((page) => {
        // Drop the response if a filter change or retry replaced this fetch.
        setFeed((prev) =>
          prev && prev.key === feedKey && prev.status === 'more'
            ? {
                key: feedKey,
                items: [...base.items, ...page.items],
                cursor: page.next_cursor,
                total: page.total ?? base.total,
                status: 'ready',
              }
            : prev,
        )
      })
      .catch(() => {
        setFeed((prev) =>
          prev && prev.key === feedKey && prev.status === 'more'
            ? { key: feedKey, items: base.items, cursor: base.cursor, total: base.total, status: 'error' }
            : prev,
        )
      })
  }, [feed, feedKey, urlQuery, category])

  const setCategory = (value: string) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value) next.set('category', value)
      else next.delete('category')
      next.delete('cursor')
      return next
    })
  }

  const [featured, setFeatured] = useState<FeaturedWord | null>(null)
  useEffect(() => {
    let alive = true
    getFeaturedWord()
      .then((word) => {
        if (alive) setFeatured(word)
      })
      .catch(() => {
        if (alive) setFeatured(null)
      })
    return () => {
      alive = false
    }
  }, [])
  // The slot turns at the reader's local midnight, like on the home page (VOC-04).
  const word = useWordOfDay(featured)

  const settled = feed !== null && feed.key === feedKey && feed.status !== 'error' ? feed : null

  // The word of the day leads the unfiltered view and never appears twice (prototype `showWod`).
  const showWod = word !== null && !urlQuery && !category
  const items = settled ? (showWod ? settled.items.filter((entry) => entry.id !== word!.entry.id) : settled.items) : []

  const count = settled ? countText(settled) : null

  return (
    <div className={styles.page} data-testid="glossary-page">
      <PageBand
        testId="glossary-band"
        title={
          <span className={styles.titleRow}>
            Glossary{' '}
            <span className={styles.count} data-testid="glossary-count">
              {count ?? '…'}
            </span>
          </span>
        }
        aside={
          <div className={styles.searchField}>
            <svg className={styles.searchIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
              <circle cx="11" cy="11" r="8" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <label className="visually-hidden" htmlFor="glossary-search">
              Search the glossary
            </label>
            <input
              id="glossary-search"
              ref={inputRef}
              type="search"
              className={styles.searchInput}
              value={term}
              placeholder="Search: 算力 · suanli · compute"
              onChange={(e) => setTerm(e.target.value)}
              data-testid="glossary-search"
            />
          </div>
        }
      />

      <div className={styles.filterBar}>
        <div className={styles.chipRow}>
          <CategoryChips category={category} onPick={setCategory} />
          <ViewSwitch view={view} onChange={setView} />
        </div>
      </div>

      <div className={styles.content}>
        {!settled ? (
          feed?.status === 'error' ? (
            <div className={styles.state} data-testid="glossary-error" role="alert">
              <h2 className={styles.stateTitle}>The glossary couldn&apos;t load</h2>
              <p className={styles.stateBody}>
                Try again in a minute — the entry list comes from the same database as the articles.
              </p>
              <p className={styles.stateBody}>
                <button type="button" className={styles.more} data-testid="glossary-retry" onClick={() => setNonce((n) => n + 1)}>
                  Retry
                </button>
              </p>
            </div>
          ) : (
            <GlossarySkeleton />
          )
        ) : (
          <>
            {settled.items.length === 0 ? (
              <p className={styles.empty} data-testid="glossary-empty">
                {urlQuery ? (
                  <>
                    No term matches “{urlQuery}”. Try pinyin without tones or the English meaning.{' '}
                  </>
                ) : (
                  <>No entries in the “{categoryLabel(category)}” category yet.{' '}</>
                )}
                <Link className={styles.stateLink} to="/search">
                  Search the articles instead
                </Link>
                .
              </p>
            ) : view === 'cards' ? (
              <div className={styles.cards} data-testid="glossary-cards">
                {showWod ? <WodCard word={word!} /> : null}
                {items.map((entry) => (
                  <TermCard entry={entry} key={entry.id} />
                ))}
              </div>
            ) : (
              <div className={styles.list} data-testid="glossary-list">
                <ListHead />
                {showWod ? <WodListStrip word={word!} /> : null}
                {items.map((entry) => (
                  <TermListRow entry={entry} key={entry.id} />
                ))}
              </div>
            )}
            {settled.items.length > 0 ? (
              <div className={styles.moreRow}>
                {settled.cursor ? (
                  <button
                    type="button"
                    className={styles.more}
                    data-testid="glossary-load-more"
                    onClick={loadMore}
                    disabled={settled.status === 'more'}
                    aria-busy={settled.status === 'more' || undefined}
                  >
                    {settled.status === 'more' ? 'Loading…' : 'Load more'}
                  </button>
                ) : (
                  <p className={styles.end} data-testid="glossary-end">
                    That&apos;s every entry in this view.
                  </p>
                )}
              </div>
            ) : null}
          </>
        )}
      </div>
    </div>
  )
}
