// The Voices quote jump (D-034 owner polish). A /voices card whose line is a verbatim `pull_quote`
// hands that sentence to the article page in router state; here we find it in the English reading
// text, scroll it to about a third of the way down the viewport and pulse it yellow.
//
// Two rules shape this file:
// * the quote lives in history only for the one arrival — the state is cleared as soon as it has
//   been looked at, so a reload or Back/Forward cannot replay the highlight;
// * the article's own DOM is never touched. The highlight is a set of absolutely positioned boxes
//   in document coordinates (one per client rect of the matched Range), painted in a portal, so the
//   reading column keeps its markup, its annotation buttons and its selection.
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useLocation, useNavigate } from 'react-router'
import styles from './QuoteHighlight.module.css'

/** How far a quote is remembered when the published text drifted: a 60-character opening still lands. */
const PREFIX_CHARS = 60
/** Air around each box, in CSS pixels. */
const PAD = 2
/** Total on screen with motion allowed (fade in 150ms, two ~600ms pulses, hold, fade out). */
const PULSE_MS = 2_600
/** Reduced motion: no pulses — 1.5s on, 300ms off. */
const STILL_MS = 1_800

const CURLY: Record<string, string> = {
  '‘': "'",
  '’': "'",
  '‚': "'",
  '‛': "'",
  '“': '"',
  '”': '"',
  '„': '"',
  '‟': '"',
}

/** One character in its comparable form. */
function foldChar(char: string): string {
  return CURLY[char] ?? char
}

/**
 * The comparable form of a piece of text: typographic quotes count as their plain twins and every run
 * of whitespace counts as one space. Case is kept — "AI" is not "ai".
 */
export function normalise(text: string): string {
  let out = ''
  for (const char of Array.from(text)) out += foldChar(char)
  return out.replace(/\s+/g, ' ').trim()
}

/** The quote a Voices card carried over, or null on every other arrival. */
export function quoteFromState(state: unknown): string | null {
  if (typeof state !== 'object' || state === null) return null
  const value = (state as { highlightQuote?: unknown }).highlightQuote
  return typeof value === 'string' && value.trim() !== '' ? value : null
}

/** One paragraph, folded for comparison, with a mark telling us where each character came from. */
interface Folded {
  text: string
  marks: { node: Text; offset: number }[]
}

/**
 * Text nodes of the paragraph, skipping anything inside an open annotation card: that card is
 * rendered inside the paragraph element and its gloss is not part of the sentence.
 */
function paragraphTextNodes(root: Element): Text[] {
  const doc = root.ownerDocument
  const nodes: Text[] = []
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) => {
      const text = node as Text
      const el = text.parentElement
      if (text.data === '' || el === null || el.closest('[role="dialog"]') !== null) {
        return NodeFilter.FILTER_REJECT
      }
      return NodeFilter.FILTER_ACCEPT
    },
  })
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
    nodes.push(node as Text)
  }
  return nodes
}

/**
 * The paragraph's text as one comparable string. One paragraph is several text nodes because every
 * annotated word is a `<button>`, so matching has to run over the concatenation and map the offsets
 * back to the nodes the Range must start and end in.
 */
function foldParagraph(nodes: Text[]): Folded {
  let text = ''
  const marks: Folded['marks'] = []
  let pendingSpace: Folded['marks'][number] | null = null
  for (const node of nodes) {
    const data = node.data
    for (let i = 0; i < data.length; i += 1) {
      const char = data[i] as string
      if (/\s/.test(char)) {
        pendingSpace ??= { node, offset: i }
        continue
      }
      // A run of whitespace contributes one space, and only between words: no leading, no trailing.
      if (pendingSpace !== null) {
        if (text !== '') {
          text += ' '
          marks.push(pendingSpace)
        }
        pendingSpace = null
      }
      text += foldChar(char)
      marks.push({ node, offset: i })
    }
  }
  return { text, marks }
}

/** The English paragraphs of the reading column — the Chinese original is not what we quoted. */
function englishParagraphs(root: Element): Element[] {
  return Array.from(root.querySelectorAll('[lang="en"]')).filter(
    (el) => el.closest('[data-segment-id]') !== null,
  )
}

function rangeOf(folded: Folded, needle: string): Range | null {
  const at = folded.text.indexOf(needle)
  if (at < 0) return null
  const start = folded.marks[at]
  const end = folded.marks[at + needle.length - 1]
  if (!start || !end) return null
  const range = start.node.ownerDocument.createRange()
  range.setStart(start.node, start.offset)
  range.setEnd(end.node, end.offset + 1)
  return range
}

/**
 * Where `quote` sits in the English text under `root`, as a DOM Range — or null when the published
 * translation no longer holds it. The whole quote is tried first, then its first 60 characters, so a
 * sentence that lost its tail still gets the reader to the right place.
 */
export function findQuoteRange(root: Element, quote: string): Range | null {
  const needle = normalise(quote)
  if (needle === '') return null
  const folded = englishParagraphs(root).map((el) => foldParagraph(paragraphTextNodes(el)))
  const attempts = [needle]
  const prefix = Array.from(needle).slice(0, PREFIX_CHARS).join('')
  if (prefix !== needle) attempts.push(prefix)
  for (const attempt of attempts) {
    for (const paragraph of folded) {
      const range = rangeOf(paragraph, attempt)
      if (range !== null) return range
    }
  }
  return null
}

function prefersReducedMotion(): boolean {
  return (
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  )
}

interface Box {
  key: number
  left: number
  top: number
  width: number
  height: number
}

type Rect = { left: number; top: number; width: number; height: number }

/**
 * One rect per visual line. A Range reports a rect per text node and per inline element (every
 * annotated word is a button), and overlapping multiply-blended boxes paint darker slivers, so rects
 * whose vertical middles are within 4px are unioned into one line box.
 */
export function mergeLines(rects: Rect[]): Rect[] {
  const lines: Rect[] = []
  for (const r of rects.filter((x) => x.width > 0 && x.height > 0)) {
    const mid = r.top + r.height / 2
    const line = lines.find((l) => Math.abs(l.top + l.height / 2 - mid) <= 4)
    if (!line) {
      // copied field by field: a DOMRect's fields are prototype getters, so `{ ...rect }` is empty
      lines.push({ left: r.left, top: r.top, width: r.width, height: r.height })
      continue
    }
    const left = Math.min(line.left, r.left)
    const right = Math.max(line.left + line.width, r.left + r.width)
    const top = Math.min(line.top, r.top)
    const bottom = Math.max(line.top + line.height, r.top + r.height)
    Object.assign(line, { left, top, width: right - left, height: bottom - top })
  }
  return lines
}

/** Boxes for the lines of the match, in document coordinates plus the air around the text. */
function boxesFor(rects: DOMRect[], scrollX: number, scrollY: number): Box[] {
  return mergeLines(rects).map((rect, index) => ({
    key: index,
    left: rect.left + scrollX - PAD,
    top: rect.top + scrollY - PAD,
    width: rect.width + PAD * 2,
    height: rect.height + PAD * 2,
  }))
}

/**
 * The pulse itself. Mounted by the article page once its text is on screen; it draws nothing until
 * a quote has actually been found, and it takes the quote out of history either way.
 */
export function QuoteHighlight({ ready }: { ready: boolean }) {
  const location = useLocation()
  const navigate = useNavigate()
  const quote = quoteFromState(location.state)
  const [boxes, setBoxes] = useState<Box[]>([])

  // Find the sentence, put it a third of the way down the page, then forget the quote. Measured after
  // a couple of frames so the scroll reset of the navigation has already run and the paragraph has
  // its final position; `requestAnimationFrame` is also what puts us after the browser's own layout.
  useEffect(() => {
    if (!ready || quote === null) return
    let cancelled = false
    let raf = 0
    const land = () => {
      if (cancelled) return
      const root = document.querySelector('[data-testid="reading-view"]')
      const range = root instanceof Element ? findQuoteRange(root, quote) : null
      if (range !== null) {
        const scrollX = window.scrollX
        const scrollY = window.scrollY
        const rects = Array.from(range.getClientRects()).filter(
          (rect) => rect.width > 0 && rect.height > 0,
        )
        if (rects.length > 0) {
          // The sentence about a third of the way down the window, so the reader sees its context.
          const top = Math.max(0, scrollY + rects[0]!.top - window.innerHeight / 3)
          window.scrollTo({
            top,
            behavior: prefersReducedMotion() ? 'auto' : 'smooth',
          })
          setBoxes(boxesFor(rects, scrollX, scrollY))
        }
      }
      // Looked at, so no longer kept: replaying a highlight on Back/Forward would be a lie about
      // having just arrived from the quotation.
      navigate(location.pathname, { replace: true, state: null })
    }
    const start = () => {
      // Two frames: the first lets the layout settle after the text mounts.
      raf = window.requestAnimationFrame(() => {
        raf = window.requestAnimationFrame(land)
      })
    }
    // Web fonts move the text; measuring before they land would pulse the wrong line.
    const fonts = document.fonts
    if (fonts && typeof fonts.ready?.then === 'function') {
      fonts.ready.then(start, start)
    } else {
      start()
    }
    return () => {
      cancelled = true
      if (raf !== 0) window.cancelAnimationFrame(raf)
    }
  }, [ready, quote, navigate, location.pathname])

  // The overlays unmount themselves when their animation is over; nothing listens for scroll or
  // resize, because the boxes were placed in document coordinates and stay where the sentence is.
  useEffect(() => {
    if (boxes.length === 0) return
    const timer = window.setTimeout(
      () => setBoxes([]),
      prefersReducedMotion() ? STILL_MS : PULSE_MS,
    )
    return () => window.clearTimeout(timer)
  }, [boxes])

  if (boxes.length === 0) return null
  return createPortal(
    <div className={styles.layer} data-testid="quote-highlight-layer" aria-hidden="true">
      {boxes.map((box) => (
        <span
          key={box.key}
          className={styles.box}
          data-testid="quote-highlight"
          style={{ left: box.left, top: box.top, width: box.width, height: box.height }}
        />
      ))}
    </div>,
    document.body,
  )
}
