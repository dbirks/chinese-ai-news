// /saved — the reader's word list (SAVE-02/03/05, AC-18/19). Everything here is browser-local:
// that is stated in the first sentence, and if storage is blocked the page says so and stops
// rather than pretending the collection exists.
import { useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { Link } from 'react-router'
import { ApiError } from '../api/client'
import { exampleKindLabel, getEntry, plainPinyin, type GlossaryEntryDetail } from '../api/glossary'
import { useReadingPrefs } from '../lib/prefs'
import { shortDate } from '../lib/time'
import { isAvailable, list, remove, subscribe, VOCAB_UNAVAILABLE_MESSAGE, type SavedItem } from '../lib/vocab'
import { PinyinSwitch } from '../components/glossary/TermRow'
import { ReviewDeck, type ReviewItem } from '../components/glossary/ReviewDeck'
import styles from './SavedPage.module.css'

const DISCLOSURE = 'Saved in this browser only. Clearing site data removes them. Nothing is sent to our server.'

type Resolved = { status: 'ok'; entry: GlossaryEntryDetail } | { status: 'gone'; redirect_to?: string | null }

/** Saved rows, kept in sync with `lib/vocab` (this tab, other tabs, retries). */
function useSavedItems(): SavedItem[] {
  const ids = useSyncExternalStore(
    subscribe,
    () => list().map((item) => item.id).join('|'),
    () => '',
  )
  // `list()` is cheap (one localStorage read); deriving it after the change token keeps the
  // useSyncExternalStore snapshot primitive instead of returning a fresh array every call.
  return useMemo(() => (ids === '' ? [] : list()), [ids])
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

function SavedRow({
  item,
  state,
  checking,
  showPinyin,
  onRemove,
}: {
  item: SavedItem
  state: Resolved | undefined
  /** true while the glossary lookup for this row is in flight (online only) */
  checking: boolean
  showPinyin: boolean
  onRemove: (id: string) => void
}) {
  const entry = state?.status === 'ok' ? state.entry : null
  const zh = entry?.simplified ?? item.surface ?? item.id
  const pinyin = entry?.pinyin ?? item.pinyin ?? ''
  const english = entry?.senses[0]?.english ?? item.english ?? ''
  const traditional = entry?.traditional && entry.traditional !== zh ? entry.traditional : null
  const senseId = entry?.senses[0]?.id ?? item.sense_id ?? null
  const example = entry?.senses.find((s) => s.example_zh || s.example_en) ?? null
  const gone = state?.status === 'gone'
  // The API follows redirect_to, so an entry whose id is not the one we saved means "merged into".
  const mergedInto = entry && entry.id !== item.id ? entry : null

  return (
    <li className={styles.row} data-testid={`saved-row-${item.id}`}>
      <div className={styles.main}>
        <p className={styles.termLine}>
          <Link className={styles.zh} to={entry ? `/glossary/${entry.id}` : `/glossary/${item.id}`} lang="zh-Hans">
            {zh}
          </Link>
          {traditional ? (
            <span className={styles.trad} lang="zh-Hant">
              {traditional}
            </span>
          ) : null}
          {showPinyin && pinyin ? (
            <span className={styles.pinyin} data-testid={`saved-pinyin-${item.id}`}>
              {pinyin}
            </span>
          ) : null}
        </p>
        {gone ? (
          <p className={styles.gone} data-testid={`saved-gone-${item.id}`}>
            No longer in the glossary.{' '}
            {state.redirect_to ? (
              <>
                Editors moved it to{' '}
                <Link className={styles.link} to={`/glossary/${state.redirect_to}`}>
                  {state.redirect_to}
                </Link>
                .{' '}
              </>
            ) : null}
            {item.english ? <span className={styles.snapshot}>Saved meaning: {item.english}.</span> : null}
          </p>
        ) : (
          <p className={styles.english}>
            {english || 'No English meaning saved yet.'}
            {checking ? <span className={styles.checking}> checking the glossary…</span> : null}
          </p>
        )}
        {example?.example_zh ? (
          <p className={styles.example}>
            <span className={styles.kind}>{exampleKindLabel(example.example_kind)}</span>
            <span className={styles.exampleZh} lang="zh-Hans">
              {example.example_zh}
            </span>
            {example.example_en ? <span> — {example.example_en}</span> : null}
          </p>
        ) : null}
        {mergedInto ? (
          <p className={styles.merged} data-testid={`saved-merged-${item.id}`}>
            Editors merged this id into{' '}
            <Link className={styles.link} to={`/glossary/${mergedInto.id}`}>
              {mergedInto.simplified}
            </Link>
            ; your save still resolves (SAVE-05).
          </p>
        ) : null}
        {item.article_id ? (
          <p className={styles.origin}>
            Saved while reading{' '}
            <Link className={styles.link} to={`/a/${item.article_id}`} data-testid={`saved-article-${item.id}`}>
              that article
            </Link>
          </p>
        ) : null}
        <p className={styles.savedAt} title={item.saved_at}>
          saved {shortDate(item.saved_at)}
          {senseId && entry ? ` · sense ${entry.senses.findIndex((s) => s.id === senseId) + 1 || 1} of ${entry.senses.length}` : ''}
        </p>
      </div>
      <div className={styles.side}>
        <button
          type="button"
          className={styles.remove}
          onClick={() => onRemove(item.id)}
          data-testid={`saved-remove-${item.id}`}
        >
          Remove
        </button>
      </div>
    </li>
  )
}

export function SavedPage() {
  const { pinyin } = useReadingPrefs()
  const items = useSavedItems()
  const [query, setQuery] = useState('')
  const [states, setStates] = useState<Record<string, Resolved>>({})
  const [reviewing, setReviewing] = useState(false)
  // Probed once per mount: blocked storage must be explained, not silently treated as an empty list.
  const available = useMemo(() => isAvailable(), [])
  // Offline? keep the stored snapshot and say nothing about the glossary, instead of claiming
  // the words vanished (SAVE-05).
  const online = typeof navigator === 'undefined' || navigator.onLine !== false

  const ids = items.map((item) => item.id)
  const idKey = ids.join('|')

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

  const filtered = useMemo(() => items.filter((item) => matches(item, query)), [items, query])

  const reviewItems: ReviewItem[] = useMemo(
    () =>
      filtered.map((item) => {
        const state = states[item.id]
        const entry = state?.status === 'ok' ? state.entry : null
        const sense = entry?.senses[0] ?? null
        const withExample = entry?.senses.find((s) => s.example_zh || s.example_en) ?? null
        return {
          id: item.id,
          zh: entry?.simplified ?? item.surface ?? item.id,
          pinyin: entry?.pinyin ?? item.pinyin ?? null,
          english: entry ? sense?.english ?? '' : item.english ?? '',
          exampleZh: withExample?.example_zh ?? null,
          exampleEn: withExample?.example_en ?? null,
          exampleKind: withExample?.example_kind ?? null,
        }
      }),
    [filtered, states],
  )

  const onRemove = (id: string) => remove(id)

  if (!available) {
    return (
      <div className={styles.page} data-testid="saved-page">
        <header className={styles.header}>
          <h1 className={styles.h1}>Saved words</h1>
          <div className={styles.notice} role="status" data-testid="saved-unavailable">
            <p className={styles.noticeTitle}>This browser won&apos;t keep saved words.</p>
            <p className={styles.noticeBody}>
              {VOCAB_UNAVAILABLE_MESSAGE} Saving needs browser storage; private windows and blocked site data stop it.
              Reading, glossary search and every other part of the site still work.
            </p>
          </div>
        </header>
      </div>
    )
  }

  return (
    <div className={styles.page} data-testid="saved-page">
      <header className={styles.header}>
        <h1 className={styles.h1}>Saved words</h1>
        <p className={styles.disclosure} data-testid="saved-disclosure">
          {DISCLOSURE}
        </p>
      </header>

      {items.length === 0 ? (
        <div className={styles.empty} data-testid="saved-empty">
          <p className={styles.emptyBody}>No saved words yet. Tap a dotted word in any article and choose Save.</p>
          <p className={styles.emptyLink}>
            Or start in the{' '}
            <Link className={styles.link} to="/glossary">
              glossary
            </Link>
            .
          </p>
        </div>
      ) : (
        <>
          <div className={styles.controls}>
            <div className={styles.search}>
              <label className="visually-hidden" htmlFor="saved-search">
                Filter saved words
              </label>
              <input
                id="saved-search"
                type="search"
                className={styles.searchInput}
                value={query}
                placeholder="Filter by 中文, pinyin or English"
                onChange={(e) => setQuery(e.target.value)}
                data-testid="saved-search"
              />
            </div>
            <PinyinSwitch />
            <button
              type="button"
              className={styles.review}
              onClick={() => setReviewing(true)}
              disabled={filtered.length === 0}
              data-testid="saved-review"
            >
              Review ({filtered.length})
            </button>
          </div>

          {filtered.length === 0 ? (
            <p className={styles.noMatch} data-testid="saved-no-match">
              No saved word matches “{query}”.
            </p>
          ) : (
            <ul className={styles.list} data-testid="saved-list">
              {filtered.map((item) => (
                <SavedRow
                  item={item}
                  state={states[item.id]}
                  checking={online && !states[item.id]}
                  showPinyin={pinyin}
                  onRemove={onRemove}
                  key={item.id}
                />
              ))}
            </ul>
          )}
        </>
      )}

      {reviewing && reviewItems.length > 0 ? (
        <ReviewDeck items={reviewItems} showPinyin={pinyin} exampleLabel={exampleKindLabel} onExit={() => setReviewing(false)} />
      ) : null}
    </div>
  )
}
