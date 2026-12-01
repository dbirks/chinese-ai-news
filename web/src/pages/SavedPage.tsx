// /saved — the reader's word list (SAVE-02/03/05, AC-18/19, D-033). Everything here is
// browser-local and the band says so. Cards view (first card black, category swatch, × to remove)
// is the default; the List switch adds the "Saved from" column. The Review button opens the swipe
// deck (components/glossary/ReviewDeck): right = knew it, left = still learning, and words answered
// "still learning" lead the next pass (`lib/vocab.recordReview` + `reviewOrder`).
// If storage is blocked the page says so and stops rather than pretending the collection exists.
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { Link } from 'react-router'
import { ApiError } from '../api/client'
import { categoryLabel, categorySwatch, getEntry, plainPinyin, type GlossaryEntryDetail } from '../api/glossary'
import { shortDate } from '../lib/time'
import {
  isAvailable,
  list,
  recordReview,
  remove,
  reviewOrder,
  subscribe,
  VOCAB_UNAVAILABLE_MESSAGE,
  type ReviewResult,
  type SavedItem,
} from '../lib/vocab'
import { PageBand } from '../components/PageBand'
import { ReviewDeck, type ReviewItem } from '../components/glossary/ReviewDeck'
import styles from './SavedPage.module.css'

const DISCLOSURE = 'Saved in this browser only. Clearing site data removes them.'

type View = 'cards' | 'list'
type Resolved = { status: 'ok'; entry: GlossaryEntryDetail } | { status: 'gone'; redirect_to?: string | null }

/** One saved word with the live gloss merged over the stored snapshot (SAVE-05). */
interface Row {
  id: string
  zh: string
  pinyin: string
  english: string
  category: string
  /** category name once the live entry has been read; null while it is unknown (never guessed). */
  categoryName: string | null
  /** the entry left the glossary: the stored snapshot is all we have and we say so */
  gone: boolean
  redirect_to?: string | null
  articleId: string | null
  /** the article's title when the glossary handed it to us; never invented. */
  articleTitle: string | null
  savedAt: string
  toEntry: string
  /** Last review answer in this browser; decides the order of the next pass (D-033). */
  review_result: ReviewResult | undefined
  /** Example sentence from the live entry, shown on the back of the review card (SAVE-02). */
  exampleZh: string | null
  exampleEn: string | null
  exampleKind: string | null
}

/** Saved rows, kept in sync with `lib/vocab` (this tab, other tabs, retries). */
function useSavedItems(): SavedItem[] {
  const token = useSyncExternalStore(
    subscribe,
    () =>
      list()
        .map((item) => `${item.id}@${item.saved_at}#${item.review_result ?? ''}`)
        .join('|'),
    () => '',
  )
  // `list()` is cheap (one localStorage read); deriving the rows after this change token keeps the
  // useSyncExternalStore snapshot primitive instead of returning a fresh array every call. The
  // token carries saved_at and the last review answer, because those are what the page renders.
  return useMemo(() => (token === '' ? [] : list()), [token])
}

function matches(item: SavedItem, query: string): boolean {
  if (!query) return true
  const q = query.trim().toLowerCase()
  if (!q) return true
  const plain = plainPinyin(query)
  const haystack = [item.surface ?? '', item.pinyin ?? '', item.english ?? '', item.id].join(' ').toLowerCase()
  if (haystack.includes(q)) return true
  return plain.length > 0 && plainPinyin(haystack).includes(plain)
}

function Cross({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </svg>
  )
}

const ARROW = (
  <svg className={styles.reviewIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M5 12h14" />
    <path d="m12 5 7 7-7 7" />
  </svg>
)

const CARDS_ICON = (
  <svg className={styles.switchIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <rect width="7" height="7" x="3" y="3" rx="1" />
    <rect width="7" height="7" x="14" y="3" rx="1" />
    <rect width="7" height="7" x="14" y="14" rx="1" />
    <rect width="7" height="7" x="3" y="14" rx="1" />
  </svg>
)

const LIST_ICON = (
  <svg className={styles.switchIcon} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M3 12h.01" />
    <path d="M3 18h.01" />
    <path d="M3 6h.01" />
    <path d="M8 12h13" />
    <path d="M8 18h13" />
    <path d="M8 6h13" />
  </svg>
)

export function SavedPage() {
  const items = useSavedItems()
  const [view, setView] = useState<View>('cards')
  const [query, setQuery] = useState('')
  const [states, setStates] = useState<Record<string, Resolved>>({})
  /** Frozen deck order while the review overlay is open (null = closed); answers must not reshuffle it. */
  const [deckIds, setDeckIds] = useState<string[] | null>(null)
  const [storageError, setStorageError] = useState<string | null>(null)
  // Probed once per mount: blocked storage must be explained, not silently treated as an empty list.
  const available = useMemo(() => isAvailable(), [])
  // Offline? keep the stored snapshot and say nothing about the glossary, instead of claiming
  // the words vanished (SAVE-05).
  const online = typeof navigator === 'undefined' || navigator.onLine !== false

  const idKey = items
    .map((item) => item.id)
    .join('|')

  // Refresh the saved snapshot against the live glossary (SAVE-05). Rows without an entry in
  // `states` still render their stored snapshot, so nothing flickers while a lookup is in flight.
  useEffect(() => {
    const pending = idKey.split('|').filter((id) => id !== '' && !states[id])
    if (pending.length === 0 || !online) return
    let alive = true
    for (const id of pending) {
      getEntry(id)
        .then((entry) => {
          if (!alive) return
          // A retired entry that could not be followed is a removed state, not a live definition.
          const retired = entry.status === 'retired' && (entry.id === id || !entry.redirect_to)
          setStates((prev) => ({
            ...prev,
            [id]: retired ? { status: 'gone', redirect_to: entry.redirect_to } : { status: 'ok', entry },
          }))
        })
        .catch((err) => {
          if (!alive) return
          if (err instanceof ApiError && err.status === 404) setStates((prev) => ({ ...prev, [id]: { status: 'gone' } }))
          // any other failure: keep the snapshot, stay quiet, stay removable
        })
    }
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idKey, online])

  const rows: Row[] = useMemo(
    () =>
      items.map((item) => {
        const state = states[item.id]
        const entry = state?.status === 'ok' ? state.entry : null
        const from = item.article_id ?? null
        const article = entry && from ? entry.related_articles.find((a) => a.id === from) ?? null : null
        const withExample = entry?.senses.find((s) => s.example_zh || s.example_en) ?? null
        return {
          id: item.id,
          zh: entry?.simplified ?? item.surface ?? item.id,
          pinyin: entry?.pinyin ?? item.pinyin ?? '',
          english: entry?.senses[0]?.english ?? item.english ?? '',
          category: entry?.category ?? '',
          categoryName: entry ? categoryLabel(entry.category) : null,
          gone: state?.status === 'gone',
          redirect_to: state?.status === 'gone' ? (state.redirect_to ?? null) : null,
          articleId: from,
          articleTitle: article?.title_en ?? null,
          savedAt: item.saved_at,
          review_result: item.review_result,
          toEntry: `/glossary/${entry?.id ?? item.id}`,
          exampleZh: withExample?.example_zh ?? null,
          exampleEn: withExample?.example_en ?? null,
          exampleKind: withExample?.example_kind ?? null,
        }
      }),
    [items, states],
  )

  const filtered = useMemo(() => {
    const byId = new Map(rows.map((row) => [row.id, row]))
    return items.filter((item) => matches(item, query)).map((item) => byId.get(item.id)!)
  }, [items, rows, query])

  const reviewItems: ReviewItem[] = useMemo(() => {
    if (deckIds === null) return []
    const byId = new Map(rows.map((row) => [row.id, row]))
    return deckIds
      .map((id) => byId.get(id))
      .filter((row): row is Row => Boolean(row))
      .map((row) => ({
        id: row.id,
        zh: row.zh,
        pinyin: row.pinyin,
        english: row.english,
        exampleZh: row.exampleZh,
        exampleEn: row.exampleEn,
        exampleKind: row.exampleKind,
      }))
  }, [deckIds, rows])

  const onRemove = useCallback((id: string) => {
    try {
      remove(id)
      setStorageError(null)
    } catch (err) {
      setStorageError(err instanceof Error ? err.message : VOCAB_UNAVAILABLE_MESSAGE)
    }
  }, [])

  // Words answered "still learning" in an earlier pass lead this one (D-033). The order is frozen
  // for the whole pass so recording an answer cannot move the card out from under the reader.
  const startReview = () => setDeckIds(reviewOrder(filtered).map((row) => row.id))

  const onAnswer = useCallback((id: string, knew: boolean) => {
    try {
      recordReview(id, knew)
    } catch {
      /* the deck still works; the answer is simply not remembered (storage is blocked) */
    }
  }, [])

  if (!available) {
    return (
      <div className={styles.page} data-testid="saved-page">
        <PageBand testId="saved-band" title="Saved words" sub={DISCLOSURE} />
        <div className={styles.content}>
          <div className={styles.notice} role="status" data-testid="saved-unavailable">
            <p className={styles.noticeTitle}>This browser won&apos;t keep saved words.</p>
            <p className={styles.noticeBody}>
              {VOCAB_UNAVAILABLE_MESSAGE} Saving needs browser storage; private windows and blocked site data stop it.
              Reading, glossary search and every other part of the site still work.
            </p>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className={styles.page} data-testid="saved-page">
      <PageBand
        testId="saved-band"
        title="Saved words"
        sub={<span data-testid="saved-disclosure">{DISCLOSURE}</span>}
        aside={
          items.length > 0 ? (
            <>
              <span className={styles.switch} role="group" aria-label="Saved words view">
                <button
                  type="button"
                  className={view === 'cards' ? styles.switchOn : styles.switchBtn}
                  aria-pressed={view === 'cards'}
                  aria-label="Cards view"
                  onClick={() => setView('cards')}
                  data-testid="saved-view-cards"
                >
                  {CARDS_ICON}
                  <span className={styles.switchLabel}>Cards</span>
                </button>
                <button
                  type="button"
                  className={view === 'list' ? styles.switchOn : styles.switchBtn}
                  aria-pressed={view === 'list'}
                  aria-label="List view"
                  onClick={() => setView('list')}
                  data-testid="saved-view-list"
                >
                  {LIST_ICON}
                  <span className={styles.switchLabel}>List</span>
                </button>
              </span>
              <button
                type="button"
                className={styles.review}
                onClick={startReview}
                disabled={filtered.length === 0}
                data-testid="saved-review"
              >
                Review {filtered.length} {filtered.length === 1 ? 'word' : 'words'}
                {ARROW}
              </button>
            </>
          ) : null
        }
      >
        {items.length > 0 ? (
          <span className={styles.filter}>
            <label className="visually-hidden" htmlFor="saved-search">
              Filter saved words
            </label>
            <input
              id="saved-search"
              type="search"
              className={styles.filterInput}
              value={query}
              placeholder="Filter: 内卷 · neijuan · competition"
              onChange={(e) => setQuery(e.target.value)}
              data-testid="saved-search"
            />
          </span>
        ) : null}
      </PageBand>

      <div className={styles.content}>
        {storageError ? (
          <p className={styles.storageError} role="alert" data-testid="saved-error">
            {storageError}
          </p>
        ) : null}

        {items.length === 0 ? (
          <div className={styles.empty} data-testid="saved-empty">
            <p className={styles.emptyTitle}>No saved words yet.</p>
            <p className={styles.emptyBody}>
              Hover a dotted word in any article and click the bookmark, or save words from the{' '}
              <Link className={styles.link} to="/glossary">
                glossary
              </Link>
              .
            </p>
          </div>
        ) : filtered.length === 0 ? (
          <p className={styles.noMatch} data-testid="saved-no-match">
            No saved word matches “{query}”. Clear the filter to see all {items.length}.
          </p>
        ) : view === 'cards' ? (
          <ul className={styles.cards} data-testid="saved-cards">
            {filtered.map((row, i) => (
              <li
                className={i === 0 ? `${styles.card} ${styles.cardLead}` : styles.card}
                key={row.id}
                data-testid={`saved-row-${row.id}`}
                title={row.savedAt ? `Saved ${shortDate(row.savedAt)}` : undefined}
              >
                <span className={styles.cardHead}>
                  <span
                    className={styles.swatch}
                    style={{ background: categorySwatch(row.category) }}
                    aria-hidden="true"
                  />
                  {row.categoryName ? (
                    <span className="visually-hidden">Category: {row.categoryName}.</span>
                  ) : null}
                  <button
                    type="button"
                    className={styles.cardX}
                    onClick={() => onRemove(row.id)}
                    aria-label={`Remove ${row.zh} from saved words`}
                    title="Remove"
                    data-testid={`saved-remove-${row.id}`}
                  >
                    <Cross className={styles.crossIcon} />
                  </button>
                </span>
                <Link className={styles.cardLink} to={row.toEntry}>
                  <span className={styles.cardZh} lang="zh-Hans">
                    {row.zh}
                  </span>
                  {row.pinyin ? <span className={styles.cardPinyin}>{row.pinyin}</span> : null}
                  <span className={styles.cardSense}>{row.english || 'No English meaning saved yet.'}</span>
                  {row.gone ? (
                    <span className={styles.gone} data-testid={`saved-gone-${row.id}`}>
                      No longer in the glossary — showing the meaning saved in this browser.
                      {row.redirect_to ? ` Editors moved it to ${row.redirect_to}.` : ''}
                    </span>
                  ) : null}
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <div className={styles.list} data-testid="saved-list">
            <div className={styles.listHead} aria-hidden="true">
              <span>中文</span>
              <span>Pinyin</span>
              <span>Meaning</span>
              <span>Saved from</span>
              <span />
            </div>
            {filtered.map((row) => (
              <div className={styles.listRow} key={row.id} data-testid={`saved-row-${row.id}`} title={row.savedAt ? `Saved ${shortDate(row.savedAt)}` : undefined}>
                <Link className={styles.listZh} to={row.toEntry} lang="zh-Hans">
                  {row.zh}
                </Link>
                <span className={styles.listPinyin}>{row.pinyin || '—'}</span>
                <span className={styles.listSense}>
                  {row.english || 'No English meaning saved yet.'}
                  {row.gone ? (
                    <span className={styles.gone} data-testid={`saved-gone-${row.id}`}>
                      {' '}
                      No longer in the glossary — showing the meaning saved in this browser.
                    </span>
                  ) : null}
                </span>
                <span className={styles.listFrom}>
                  {row.articleId ? (
                    <Link
                      className={styles.listFromLink}
                      to={`/a/${row.articleId}`}
                      title={row.articleTitle ?? undefined}
                      data-testid={`saved-article-${row.id}`}
                    >
                      {row.articleTitle ?? 'Open the article'}
                    </Link>
                  ) : null}
                </span>
                <span className={styles.listRemove}>
                  <button
                    type="button"
                    className={styles.remove}
                    onClick={() => onRemove(row.id)}
                    aria-label={`Remove ${row.zh} from saved words`}
                    data-testid={`saved-remove-${row.id}`}
                  >
                    Remove
                  </button>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {deckIds !== null && reviewItems.length > 0 ? (
        <ReviewDeck items={reviewItems} onAnswer={onAnswer} onExit={() => setDeckIds(null)} />
      ) : null}
    </div>
  )
}
