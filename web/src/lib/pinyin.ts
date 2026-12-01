// Ruby pinyin for the Chinese reading layer (D-034, VOC-07).
//
// Two libraries do the work, and neither one is loaded until a reader asks for it:
//
// * `pinyin-pro` turns text into tone-marked syllables, one entry per character, and reads
//   polyphones from the words around them (银行很重要 → yín háng…, not xíng), so the readings come
//   from the whole run rather than character by character.
// * `Intl.Segmenter` (built into every current browser, absent in older ones) decides where the
//   words are, so the gloss sits over 采访 rather than over 采 and 访 separately. Without it the
//   layer degrades to one ruby per character, which is still correct, just busier.
//
// pinyin-pro is the biggest thing in the app, so it is pulled in with a dynamic `import()` the
// first time Pinyin is switched on, behind a cached Promise. Until that chunk arrives the text
// renders without ruby — the paragraph is never blank and never re-flowed away.
import { useEffect, useState } from 'react'

/** One renderable piece of Chinese text: a word (or plain run) and the gloss above it. */
export interface PinyinToken {
  text: string
  /** Tone-marked pinyin for a Han word, syllables separated; null for punctuation and Latin runs. */
  pinyin: string | null
}

/** Function shape the lazy chunk provides; one call annotates a whole run of text. */
export type PinyinSegmenter = (text: string) => PinyinToken[]

/** Han, including Extension A and the compatibility ideographs. CJK punctuation is not Han. */
const HAN = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u{20000}-\u{2a6df}]/u

type SegmenterCtor = new (locales?: string, options?: { granularity: string }) => {
  segment(text: string): Iterable<{ segment: string }>
}

/** The browser's own word segmenter, when this runtime has one. */
const WordSegmenter: SegmenterCtor | null =
  typeof Intl !== 'undefined' && typeof (Intl as { Segmenter?: unknown }).Segmenter === 'function'
    ? ((Intl as unknown as { Segmenter: SegmenterCtor }).Segmenter)
    : null

/** The dynamic import, created once. `null` = nothing requested yet; a resolved `null` = load failed. */
let segmenterPromise: Promise<PinyinSegmenter | null> | null = null

/** Readings are deterministic and re-rendered on every toggle, so one cache per text is enough. */
const cache = new Map<string, PinyinToken[]>()

function isHan(text: string): boolean {
  return HAN.test(text)
}

/** Word boundaries for `text`; one word per character where the runtime has no segmenter. */
function words(text: string): string[] {
  if (!WordSegmenter) return Array.from(text)
  try {
    return Array.from(new WordSegmenter('zh-Hans', { granularity: 'word' }).segment(text), (s) => s.segment)
  } catch {
    return Array.from(text) // a locale this ICU does not know: fall back to per-character ruby
  }
}

async function loadSegmenter(): Promise<PinyinSegmenter | null> {
  if (segmenterPromise) return segmenterPromise
  segmenterPromise = (async () => {
    try {
      const { pinyin } = await import('pinyin-pro')
      return (text: string): PinyinToken[] => {
        const hit = cache.get(text)
        if (hit) return hit
        // One syllable per character, with the polyphones read in the context of the whole run.
        const syllables = pinyin(text, { type: 'array' })
        const tokens: PinyinToken[] = []
        let offset = 0
        for (const word of words(text)) {
          const chars = Array.from(word)
          const readings = syllables.slice(offset, offset + chars.length)
          offset += chars.length
          // A character the dictionary does not know comes back as itself (𠮷 → 𠮷). One miss and the
          // whole word loses its gloss rather than showing half a word — and an annotated word still
          // gets its reading from the glossary entry, which knows it.
          const known =
            chars.length > 0 &&
            isHan(word) &&
            readings.length === chars.length &&
            readings.every((reading, i) => Boolean(reading?.trim()) && reading !== chars[i])
          // One ruby per character (orchestrator, D-034 screenshot review): a word-wide gloss such as
          // "shì lì shì yàn shì" ran into its neighbours' glosses; per-character readings sit centred
          // over their own hanzi and the ruby margin keeps a visible gap between syllables.
          if (known) chars.forEach((ch, i) => tokens.push({ text: ch, pinyin: readings[i] }))
          else tokens.push({ text: word, pinyin: null })
        }
        if (tokens.length === 0) tokens.push({ text, pinyin: null })
        if (cache.size > 400) cache.clear()
        cache.set(text, tokens)
        return tokens
      }
    } catch {
      return null // offline or blocked chunk: the Chinese layer simply renders without ruby
    }
  })()
  return segmenterPromise
}

/** Test seam: forget the cached chunk so a mocked import can be swapped in between cases. */
export function resetPinyinLoader(): void {
  segmenterPromise = null
  cache.clear()
}

/**
 * The segmenter once the reader has asked for pinyin, `null` while the chunk is still on its way
 * (or if it never arrived). Every Han word then renders as ruby; anything else stays plain text.
 */
export function usePinyinSegmenter(active: boolean): PinyinSegmenter | null {
  const [segmenter, setSegmenter] = useState<PinyinSegmenter | null>(null)
  useEffect(() => {
    if (!active) return
    let alive = true
    loadSegmenter().then((fn) => {
      if (alive && fn) setSegmenter(() => fn)
    })
    return () => {
      alive = false
    }
  }, [active])
  if (!active) return null
  return segmenter
}

/** Ruby-split `text` when a segmenter is at hand; `null` means "render the text as it is". */
export function annotateWithPinyin(text: string, segmenter: PinyinSegmenter | null): PinyinToken[] | null {
  if (!segmenter) return null
  const tokens = segmenter(text).filter((token) => token.text !== '')
  return tokens.length > 0 ? tokens : null
}
