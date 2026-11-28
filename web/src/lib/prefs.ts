// Reader preferences for the annotation layer (VOC-05..07): Mandarin highlights + pinyin.
// localStorage key `cain.prefs.v1`; a `cain:prefs` window event plus the cross-tab `storage`
// event keep every view in sync. Degrades to in-memory state when storage is unavailable.
import { useCallback, useSyncExternalStore } from 'react'

export const PREFS_STORAGE_KEY = 'cain.prefs.v1'
export const PREFS_EVENT = 'cain:prefs'

export interface ReadingPrefs {
  learning: boolean
  pinyin: boolean
}

export type BoolOrFn = boolean | ((prev: boolean) => boolean)

export interface ReadingPrefsApi extends ReadingPrefs {
  setLearning: (value: BoolOrFn) => void
  setPinyin: (value: BoolOrFn) => void
}

const DEFAULTS: ReadingPrefs = { learning: false, pinyin: false }

function flag(v: unknown, fallback: boolean): boolean {
  return typeof v === 'boolean' ? v : fallback
}

// In-memory copy for browsers where storage writes fail (private mode): the reader's choices still
// work for this page, they just aren't remembered (SAVE-03-style graceful degradation).
let memory: ReadingPrefs | null = null

export function readPrefs(): ReadingPrefs {
  try {
    const raw = window.localStorage.getItem(PREFS_STORAGE_KEY)
    if (!raw) return memory ?? DEFAULTS
    const o = JSON.parse(raw) as Record<string, unknown>
    const prefs = { learning: flag(o.learning, DEFAULTS.learning), pinyin: flag(o.pinyin, DEFAULTS.pinyin) }
    memory = prefs
    return prefs
  } catch {
    return memory ?? DEFAULTS // storage disabled or corrupt document
  }
}

function writePrefs(prefs: ReadingPrefs): void {
  memory = prefs
  try {
    window.localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(prefs))
  } catch {
    /* private mode: kept in memory for this page only */
  }
  try {
    window.dispatchEvent(new Event(PREFS_EVENT))
  } catch {
    /* SSR */
  }
}

function subscribe(fn: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key === PREFS_STORAGE_KEY) fn()
  }
  window.addEventListener(PREFS_EVENT, fn)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(PREFS_EVENT, fn)
    window.removeEventListener('storage', onStorage)
  }
}

// Snapshot primitives, not objects: `useSyncExternalStore` requires a cached snapshot and re-renders
// whenever getSnapshot returns a new value.
const getLearning = () => readPrefs().learning
const getPinyin = () => readPrefs().pinyin

export function useReadingPrefs(): ReadingPrefsApi {
  const learning = useSyncExternalStore(subscribe, getLearning, getLearning)
  const pinyin = useSyncExternalStore(subscribe, getPinyin, getPinyin)

  const setBoolean = useCallback(
    (key: keyof ReadingPrefs, value: BoolOrFn) => {
      const prev = readPrefs()
      const next = { ...prev, [key]: typeof value === 'function' ? value(prev[key]) : value }
      if (next.learning !== prev.learning || next.pinyin !== prev.pinyin) writePrefs(next)
    },
    [],
  )

  const setLearning = useCallback((value: BoolOrFn) => setBoolean('learning', value), [setBoolean])
  const setPinyin = useCallback((value: BoolOrFn) => setBoolean('pinyin', value), [setBoolean])

  return { learning, pinyin, setLearning, setPinyin }
}
