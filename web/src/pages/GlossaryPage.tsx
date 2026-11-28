// /glossary — standalone glossary (VOC-03) with the featured word on top (VOC-04).
// Search (Chinese / pinyin with or without tones / English) and the category chip live in the URL,
// so any browse state is shareable and back/forward-safe. Pinyin visibility is the reader's
// `prefs.pinyin` switch, shared with the article page (VOC-07).
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { getFeaturedWord, getGlossary, GLOSSARY_CATEGORIES, exampleKindLabel } from '../api/glossary'
import type { FeaturedWord, GlossaryEntry } from '../api/types'
import { useReadingPrefs } from '../lib/prefs'
import { SaveWordButton } from '../components/annotations/SaveWordButton'
import { TermRow, PinyinSwitch } from '../components/glossary/TermRow'
import styles from '../components/glossary/glossary.module.css'
import pageStyles from './GlossaryPage.module.css'

/** Word of the day box (design 6b): a reused approved term says so instead of implying novelty. */
export function FeaturedWordBox({ word }: { word: FeaturedWord }) {
  const entry = word.entry
  const sense = entry.senses[0] ?? null
  const traditional = entry.traditional && entry.traditional !== entry.simplified ? entry.traditional : null
  const reused = word.reason === 'fallback_reuse'
  return (
    <section className={styles.featured} data-testid="featured-word" aria-label="Featured word">
      <div className={styles.featuredMain}>
        <div className={styles.featuredHead}>
          <span className={styles.featuredKicker}>Word of the day</span>
          <Link to={`/glossary/${entry.id}`} className={styles.featuredZh} lang="zh-Hans" data-testid="featured-link">
            {entry.simplified}
          </Link>
          {traditional ? (
            <span className={styles.featuredTrad} lang="zh-Hant">
              {traditional}
            </span>
          ) : null}
          {entry.pinyin ? <span className={styles.featuredPinyin}>{entry.pinyin}</span> : null}
        </div>
        <p className={styles.featuredSense}>{sense?.english ?? 'No English sense recorded yet.'}</p>
        {sense?.example_zh ? (
          <p className={styles.featuredExample}>
            <span className={styles.exampleKind}>{exampleKindLabel(sense.example_kind)}</span>
            <span className={styles.featuredExampleZh} lang="zh-Hans">
              {sense.example_zh}
            </span>
            {sense.example_en ? <span> — {sense.example_en}</span> : null}
          </p>
        ) : null}
      </div>
      <div className={styles.featuredAside}>
        {word.article ? (
          <Link to={`/a/${word.article.id}`} className={styles.featuredLink} data-testid="featured-article">
            Read it in: {word.article.title_en}
          </Link>
        ) : (
          <span className={styles.archive} data-testid="featured-no-article">
            No related article for today&apos;s word
          </span>
        )}
        {reused ? (
          <span className={styles.archive} data-testid="featured-reused">
            From the archive — not a new term
          </span>
        ) : null}
        <SaveWordButton entry={entry} senseId={sense?.id ?? null} articleId={word.article?.id ?? null} />
      </div>
    </section>
  )
}

function GlossarySkeleton() {
  return (
    <div className={styles.skeleton} data-testid="glossary-loading" aria-busy="true">
      <span className="visually-hidden">Loading glossary…</span>
      {[0, 1, 2, 3, 4].map((row) => (
        <div className={styles.bar} key={row} style={{ width: `${72 + (row % 3) * 8}%` }} />
      ))}
    </div>
  )
}

type Feed = { key: string; items: GlossaryEntry[]; cursor: string | null; status: 'loading' | 'ready' | 'more' | 'error' }

export function GlossaryPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const { pinyin } = useReadingPrefs()
  const urlQuery = searchParams.get('q') ?? ''
  const category = searchParams.get('category') ?? ''
  const [term, setTerm] = useState(urlQuery)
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
        if (alive) setFeed({ key: feedKey, items: page.items, cursor: page.next_cursor, status: 'ready' })
      })
      .catch(() => {
        if (alive) setFeed({ key: feedKey, items: [], cursor: null, status: 'error' })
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
            ? { key: feedKey, items: [...base.items, ...page.items], cursor: page.next_cursor, status: 'ready' }
            : prev,
        )
      })
      .catch(() => {
        setFeed((prev) =>
          prev && prev.key === feedKey && prev.status === 'more' ? { key: feedKey, items: base.items, cursor: base.cursor, status: 'error' } : prev,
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

  const settled = feed !== null && feed.key === feedKey && feed.status !== 'error' ? feed : null

  return (
    <div className={pageStyles.page} data-testid="glossary-page">
      <header className={pageStyles.header}>
        <h1 className={pageStyles.h1}>
          Glossary <span className={pageStyles.h1Zh} lang="zh-Hans">词汇</span>
        </h1>
        <p className={pageStyles.description}>
          Mandarin terms learned from the articles we publish, with pinyin, senses and an example each. Search in
          Chinese, pinyin (with or without tones) or English.
        </p>
      </header>

      {featured ? <FeaturedWordBox word={featured} /> : null}

      <div className={styles.filters}>
        <div className={styles.search}>
          <label className="visually-hidden" htmlFor="glossary-search">
            Search the glossary
          </label>
          <input
            id="glossary-search"
            ref={inputRef}
            type="search"
            className={styles.searchInput}
            value={term}
            placeholder="算力 · suànlì · compute"
            onChange={(e) => setTerm(e.target.value)}
            data-testid="glossary-search"
          />
        </div>
        <div className={styles.chips} role="group" aria-label="Category">
          {GLOSSARY_CATEGORIES.map((chip) => (
            <button
              key={chip.value}
              type="button"
              className={category === chip.value ? styles.chipActive : styles.chipBtn}
              aria-pressed={category === chip.value}
              data-testid={`glossary-category-${chip.value || 'all'}`}
              onClick={() => setCategory(chip.value)}
            >
              {chip.label}
            </button>
          ))}
        </div>
        <PinyinSwitch />
      </div>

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
            <div className={styles.state} data-testid="glossary-empty">
              <h2 className={styles.stateTitle}>Nothing matches that search</h2>
              <p className={styles.stateBody}>
                No approved entry matched {urlQuery ? <>“{urlQuery}”</> : 'these filters'}. Try fewer characters, pinyin
                without tones, or the English meaning.{' '}
                <Link className={styles.stateLink} to="/search">
                  Search the articles instead
                </Link>
                .
              </p>
            </div>
          ) : (
            <>
              <ul className={styles.list} data-testid="glossary-list">
                {settled.items.map((entry) => (
                  <TermRow entry={entry} showPinyin={pinyin} key={entry.id} />
                ))}
              </ul>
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
            </>
          )}
        </>
      )}
    </div>
  )
}
