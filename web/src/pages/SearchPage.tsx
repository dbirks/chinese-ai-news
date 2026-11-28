import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { search, useFeed, type SearchResponse } from '../api/feeds'
import { StoryList } from '../components/feed/StoryList'
import { FeedState, LoadMore } from '../components/feed/LoadMore'
import styles from '../components/feed/feed.module.css'
import pageStyles from './SearchPage.module.css'

/**
 * /search?q= (SEARCH-01): titles, summaries, names and terms — over snapshot
 * search text only where we publish it. Glossary hits lead, story hits follow.
 */
export function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const q = searchParams.get('q') ?? ''
  const [draft, setDraft] = useState<string | null>(null) // edits ahead of the URL; null = follow the URL
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    input.current?.focus()
  }, [q])

  const feed = useFeed<SearchResponse>((cursor) => search(q, cursor), `q=${q}`)
  const glossary: SearchResponse['glossary'] = feed.settled?.pages[0]?.glossary ?? []

  const submit = () => {
    const value = (draft ?? q).trim()
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value) next.set('q', value)
      else next.delete('q')
      return next
    })
  }

  return (
    <div className={`${styles.page} ${pageStyles.page}`} data-testid="search-page">
      <header className={styles.header}>
        <h1 className={styles.h1}>Search</h1>
        <form
          className={pageStyles.form}
          onSubmit={(e) => { e.preventDefault(); submit() }}
          role="search"
          data-testid="search-form"
        >
          <label className="visually-hidden" htmlFor="search-input">
            Search articles, people and terms
          </label>
          <input
            id="search-input"
            ref={input}
            className={pageStyles.input}
            type="search"
            value={draft ?? q}
            placeholder="推理 · tuili · inference"
            autoComplete="off"
            data-testid="search-input"
            onChange={(e) => setDraft(e.target.value)}
          />
          <button type="submit" className={pageStyles.go} data-testid="search-go">Search</button>
        </form>
        <p className={pageStyles.note} data-testid="search-note">
          Searches titles, summaries, names and terms. Full text is searched only where we publish it.
        </p>
      </header>

      {q === '' ? (
        <div className={pageStyles.tips} data-testid="search-tips">
          <p className={styles.description}>Try a Chinese term, its pinyin, or an English word.</p>
          <ul className={pageStyles.tipList}>
            <li><button type="button" className={pageStyles.tipBtn} data-testid="tip-推理" onClick={() => { setDraft('推理'); }}>推理</button></li>
            <li><button type="button" className={pageStyles.tipBtn} onClick={() => setDraft('open source')}>open source</button></li>
            <li><button type="button" className={pageStyles.tipBtn} onClick={() => setDraft('算力')}>算力</button></li>
          </ul>
        </div>
      ) : (
        <div className={pageStyles.results} data-testid="search-results">
          <FeedState loading={feed.loading} error={feed.error} onRetry={feed.retry}>
            {feed.items.length === 0 && glossary.length === 0 ? (
              <p className={styles.empty} data-testid="search-no-results">
                No results for “{q}”.
              </p>
            ) : (
              <>
                {glossary.length > 0 ? (
                  <section className={pageStyles.glossary} data-testid="glossary-hits" aria-label="Glossary matches">
                    <h2 className={pageStyles.band}>Glossary</h2>
                    <ul className={pageStyles.glossaryList}>
                      {glossary.map((entry) => (
                        <li key={entry.id} data-testid={`glossary-hit-${entry.id}`}>
                          <Link to={`/glossary/${entry.id}`} className={pageStyles.glossaryLink}>
                            <span className={pageStyles.termZh} lang="zh-Hans">{entry.simplified}</span>
                            <span className={pageStyles.pinyin}>{entry.pinyin}</span>
                            <span className={pageStyles.sense}>{entry.senses[0]?.english ?? ''}</span>
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : null}
                {feed.items.length > 0 ? (
                  <>
                    <StoryList stories={feed.items} withSnippets />
                    <LoadMore cursor={feed.cursor} loading={feed.settled?.status === 'loading'} onLoadMore={feed.loadMore} />
                  </>
                ) : null}
              </>
            )}
          </FeedState>
        </div>
      )}
    </div>
  )
}
