// Saved vocabulary (SAVE-01/03/05): anonymous, browser-local, versioned.
// Contract: docs/ARCHITECTURE.md §9 — key `cain.vocab.v1`, `cain:vocab` window event.
// Reads never throw (a corrupt or newer/older document must not break the page); writes throw
// VocabUnavailableError so the UI can say "saving isn't available here" instead of lying (AC-18).
import { useCallback, useState, useSyncExternalStore } from 'react'

export const VOCAB_STORAGE_KEY = 'cain.vocab.v1'
export const VOCAB_EVENT = 'cain:vocab'
export const VOCAB_VERSION = 1

export const VOCAB_UNAVAILABLE_MESSAGE =
  "Saving isn't available in this browser (private mode or storage blocked)."

/** Last answer given in the review deck (D-033): "knew it" or "still learning". */
export type ReviewResult = 'knew' | 'learning'

export interface VocabEntry {
  saved_at: string
  sense_id?: string
  article_id?: string
  surface?: string
  pinyin?: string
  english?: string
  /** D-033 review metadata (optional): the last answer and when it was given. Old documents — and
   *  documents written by a newer build — stay readable: readers ignore unknown keys, and a
   *  missing pair simply means "never reviewed", so the storage format is backward compatible. */
  review_result?: ReviewResult
  reviewed_at?: string
}

/** Saved item as handed back by `list()`: entry plus its canonical glossary id. */
export interface SavedItem extends VocabEntry {
  id: string
}

export interface SaveInput {
  id: string
  surface: string
  pinyin: string
  english: string
  sense_id?: string | null
  article_id?: string | null
}

export class VocabUnavailableError extends Error {
  constructor(message = VOCAB_UNAVAILABLE_MESSAGE) {
    super(message)
    this.name = 'VocabUnavailableError'
  }
}

interface VocabDoc {
  version: number
  entries: Record<string, VocabEntry>
}

function emptyDoc(): VocabDoc {
  // A fresh object every time: `save`/`remove` mutate `doc.entries`, so a shared singleton would
  // leak unsaved entries between reads (and between tests).
  return { version: VOCAB_VERSION, entries: nullProtoRecord<VocabEntry>() }
}

/** A saved-word field is a headword, its pinyin and a short gloss — anything enormous is junk or an
 *  attack on the parser, and is dropped rather than rendered. */
const MAX_FIELD_CHARS = 400
/** Bound on a hand-edited/oversized document; far above what the review deck can show, and read once
 *  per change, so the cap protects every save list from turning into a freeze. */
const MAX_ENTRIES = 5000

/**
 * Keys a stored/accepted id must never have. `doc.entries[id] = entry` with `__proto__` is a prototype
 * setter, not a new word, and `constructor`/`prototype` read back as functions off the prototype chain;
 * a saved-word id is a glossary id (`gl_…`), so refusing these costs nothing and keeps a hand-edited
 * or future document from reaching the object-prototype machinery at all.
 */
const UNSAFE_KEYS = new Set(['__proto__', 'constructor', 'prototype'])

export function isSafeId(id: unknown): id is string {
  return typeof id === 'string' && id !== '' && !UNSAFE_KEYS.has(id)
}

/** A map with no prototype: inherited names cannot be read through it, nor written into it. */
function nullProtoRecord<T>(): Record<string, T> {
  return Object.create(null) as Record<string, T>
}

function storage(): Storage | null {
  try {
    const s = typeof window === 'undefined' ? null : window.localStorage
    return s ?? null
  } catch {
    return null // access itself throws when cookies/storage are disabled
  }
}

/** Probe write/remove: true only when we can actually persist (SAVE-03). */
export function isAvailable(): boolean {
  const s = storage()
  if (!s) return false
  const probe = 'cain.vocab.probe'
  try {
    s.setItem(probe, '1')
    s.removeItem(probe)
    return true
  } catch {
    return false
  }
}

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v.length > 0 && v.length <= MAX_FIELD_CHARS ? v : undefined
}

function coerceEntry(raw: unknown): VocabEntry | null {
  if (!raw || typeof raw !== 'object') return null
  const o = raw as Record<string, unknown>
  const saved_at = str(o.saved_at)
  if (!saved_at) return null
  const entry: VocabEntry = { saved_at }
  for (const key of ['sense_id', 'article_id', 'surface', 'pinyin', 'english', 'reviewed_at'] as const) {
    const v = str(o[key])
    if (v) entry[key] = v
  }
  const review_result = str(o.review_result)
  if (review_result === 'knew' || review_result === 'learning') entry.review_result = review_result
  return entry
}

function coerceDoc(raw: unknown): VocabDoc {
  // Migration hook: any version we don't recognise keeps its entries when they are parseable,
  // otherwise we start empty. Reading must never throw.
  if (!raw || typeof raw !== 'object') return emptyDoc()
  const o = raw as Record<string, unknown>
  const source = o.entries
  if (!source || typeof source !== 'object') return emptyDoc()
  const entries: Record<string, VocabEntry> = nullProtoRecord<VocabEntry>()
  for (const [id, value] of Object.entries(source as Record<string, unknown>)) {
    if (!isSafeId(id) || Object.keys(entries).length >= MAX_ENTRIES) continue
    const entry = coerceEntry(value)
    if (entry) entries[id] = entry
  }
  return { version: VOCAB_VERSION, entries }
}

/** Parse the stored document; tolerates missing, corrupt and foreign-version payloads. */
export function read(): VocabDoc {
  const s = storage()
  if (!s) return emptyDoc()
  let raw: string | null = null
  try {
    raw = s.getItem(VOCAB_STORAGE_KEY)
  } catch {
    return emptyDoc()
  }
  if (!raw) return emptyDoc()
  try {
    return coerceDoc(JSON.parse(raw))
  } catch {
    return emptyDoc()
  }
}

function write(doc: VocabDoc): void {
  const s = storage()
  if (!s) throw new VocabUnavailableError()
  try {
    s.setItem(VOCAB_STORAGE_KEY, JSON.stringify({ version: VOCAB_VERSION, entries: doc.entries }))
  } catch {
    // quota exceeded, private mode, disabled storage — say so rather than pretend (AC-18)
    throw new VocabUnavailableError()
  }
  emit()
}

function emit(): void {
  try {
    window.dispatchEvent(new Event(VOCAB_EVENT))
  } catch {
    /* no window (SSR): nothing to sync */
  }
}

/** Saved items, newest first. */
export function list(): SavedItem[] {
  return Object.entries(read().entries)
    .map(([id, entry]) => ({ id, ...entry }))
    .sort((a, b) => (a.saved_at < b.saved_at ? 1 : a.saved_at > b.saved_at ? -1 : a.id < b.id ? -1 : 1))
}

export function isSaved(id: string): boolean {
  if (!isSafeId(id)) return false
  return Object.prototype.hasOwnProperty.call(read().entries, id)
}

/** Idempotent: a repeated save keeps the original saved_at and only fills in metadata (SAVE-01). */
export function save(input: SaveInput): void {
  // The id normally comes from a glossary entry, but it is still data: never let it name a prototype
  // slot, where `doc.entries[id] = entry` would write onto `Object.prototype`.
  if (!isSafeId(input.id)) throw new Error('This word cannot be saved in this browser.')
  const doc = read()
  const existing = doc.entries[input.id]
  const entry: VocabEntry = existing ?? { saved_at: new Date().toISOString() }
  const sense_id = str(input.sense_id)
  const article_id = str(input.article_id)
  const surface = str(input.surface)
  const pinyin = str(input.pinyin)
  const english = str(input.english)
  if (sense_id) entry.sense_id = sense_id
  if (article_id) entry.article_id = article_id
  if (surface) entry.surface = surface
  if (pinyin) entry.pinyin = pinyin
  if (english) entry.english = english
  doc.entries[input.id] = entry
  write(doc)
}

export function remove(id: string): void {
  const doc = read()
  if (!isSafeId(id) || !Object.prototype.hasOwnProperty.call(doc.entries, id)) return
  delete doc.entries[id]
  write(doc)
}

/**
 * Record the answer the reader gave for a word in the review deck (D-033). Idempotent per answer,
 * never touches `saved_at`, and says nothing about words that are no longer saved (a card can be
 * removed in another tab while the deck is open).
 */
export function recordReview(id: string, knew: boolean): void {
  const doc = read()
  const entry = doc.entries[id]
  if (!entry) return
  entry.review_result = knew ? 'knew' : 'learning'
  entry.reviewed_at = new Date().toISOString()
  write(doc)
}

/**
 * Deck order (D-033): words answered "still learning" come back first, then words never reviewed
 * in this browser, then words already known. Inside each group the `list()` order (newest saved
 * first) is kept, so the queue is stable and honest rather than shuffled.
 */
export function reviewOrder<T extends { review_result?: ReviewResult | undefined }>(items: T[]): T[] {
  const rank = (item: T): number =>
    item.review_result === 'learning' ? 0 : item.review_result === 'knew' ? 2 : 1
  return items
    .map((item, at) => ({ item, at, rank: rank(item) }))
    .sort((a, b) => a.rank - b.rank || a.at - b.at)
    .map(({ item }) => item)
}

/** Re-render on our own changes (window event) and on other tabs' changes (storage event). */
export function subscribe(fn: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key === VOCAB_STORAGE_KEY) fn()
  }
  window.addEventListener(VOCAB_EVENT, fn)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(VOCAB_EVENT, fn)
    window.removeEventListener('storage', onStorage)
  }
}

export type SaveToggle = (entry?: SaveInput) => void

/** [saved, toggle, errorMessage] — toggle() saves `entry` or removes it when already saved. */
export function useSaved(id: string): [boolean, SaveToggle, string | null] {
  // Snapshot is a primitive, so useSyncExternalStore caches it and re-syncs when `id` changes
  // (one SaveWordButton that gets a different entry must not show the old saved state).
  const snapshot = useCallback(() => isSaved(id), [id])
  const saved = useSyncExternalStore(subscribe, snapshot, snapshot)
  const [error, setError] = useState<string | null>(null)

  const toggle = useCallback<SaveToggle>(
    (entry) => {
      try {
        if (isSaved(id)) {
          remove(id)
        } else if (!entry) {
          throw new Error('This card has no glossary entry to save.')
        } else {
          save(entry)
        }
        setError(null)
      } catch (e) {
        setError(e instanceof Error ? e.message : VOCAB_UNAVAILABLE_MESSAGE)
      }
    },
    [id],
  )

  return [saved, toggle, error]
}
