// Home trends rail sizing (D-034 polish): the side column must not grow past the bottom of the top
// pick, so the number of collapsed trend rows is decided by measuring, not by a fixed cap.
//
// The pure part is `fitCount` (unit-tested with hand-written heights); the hook only feeds it real
// numbers: the height of every collapsed row (read from a hidden measuring copy of the list, so
// rows that are not rendered can still be measured), the top of the visible list, the bottom of the
// top-pick column and the height of the "All trends" link that follows the list.
import { useLayoutEffect, useState, type RefObject } from 'react'

/** Below this width the home page stacks (see HomePage.module.css), so there is nothing to fit into. */
export const FIT_QUERY = '(min-width: 1100px)'

/**
 * How many items fit in `available` pixels, taking them in order and never dropping below `min`.
 * Items past the cut are not rendered, so `itemHeights.length` is also the maximum. A non-finite
 * `available` (nothing measured yet) means "no limit", and a zero-height list fits everything — the
 * caller is expected not to call this at all when the layout is stacked.
 */
export function fitCount(itemHeights: number[], available: number, min: number): number {
  const total = itemHeights.length
  if (total === 0) return 0
  const floor = Math.min(Math.max(Math.trunc(min), 0), total)
  if (!Number.isFinite(available)) return total
  let used = 0
  let n = 0
  for (const height of itemHeights) {
    const h = Number.isFinite(height) && height > 0 ? height : 0
    if (used + h > available) break
    used += h
    n += 1
  }
  return Math.min(Math.max(n, floor), total)
}

function childHeights(node: HTMLElement | null): number[] {
  if (!node) return []
  return Array.from(node.children).map((child) => (child as HTMLElement).offsetHeight)
}

export interface FitCountOptions {
  /** Items in the snapshot; the returned count never exceeds it. */
  total: number
  /** Rows always shown, even when they overflow the limit. */
  min: number
  /** Count rendered on the first paint, before anything has been measured. */
  initial: number
  /** The visible list of collapsed rows — its top is where the items start. */
  listRef: RefObject<HTMLElement | null>
  /** Hidden copy of every row, so the ones that are not rendered can be measured too. */
  measureRef: RefObject<HTMLElement | null>
  /** The element whose bottom edge is the limit (the top-pick column). */
  boundRef?: RefObject<HTMLElement | null>
  /** Rendered below the list and reserved out of the available space (the "All trends" link). */
  footerRef?: RefObject<HTMLElement | null>
  /** false while the reader has a row open: the count then freezes and the column may grow. */
  enabled?: boolean
}

/**
 * Count of collapsed trend rows to render so the rail ends at the bottom of the top pick.
 * Measured in a layout effect (no visible jump), re-measured on resize and once the fonts have
 * loaded; falls back to `initial` on phones and wherever the two columns are stacked, and does
 * nothing when there is no ResizeObserver (jsdom, server shells).
 */
export function useFitCount({
  total,
  min,
  initial,
  listRef,
  measureRef,
  boundRef,
  footerRef,
  enabled = true,
}: FitCountOptions): number {
  const [count, setCount] = useState(() => Math.min(initial, total))
  const wide = useMediaQuery(FIT_QUERY)
  const active = enabled && wide && boundRef !== undefined && typeof ResizeObserver === 'function'

  // The snapshot can get shorter than the current count (a refresh); clamp without measuring.
  useLayoutEffect(() => {
    setCount((prev) => (prev > total ? total : prev))
  }, [total])

  // Phones and the stacked tablet layout have nothing to fit into: the plain first rows (D-034).
  // Without this a count measured while the window was wide would survive the resize.
  useLayoutEffect(() => {
    if (enabled && !wide) setCount(Math.min(initial, total))
  }, [enabled, wide, initial, total])

  useLayoutEffect(() => {
    if (!active) return
    const measure = () => {
      const list = listRef.current
      const bound = boundRef?.current ?? null
      if (!list || !bound) return
      const heights = childHeights(measureRef.current)
      if (heights.length === 0) return
      const footer = footerRef?.current?.offsetHeight ?? 0
      const available =
        bound.getBoundingClientRect().bottom - list.getBoundingClientRect().top - footer
      // A stacked or off-screen layout (available <= 0) is not a limit to fit into: keep the count.
      if (!(available > 0)) return
      const next = fitCount(heights, available, min)
      setCount((prev) => (prev === next ? prev : next))
    }

    measure()
    const observer = new ResizeObserver(measure)
    for (const ref of [listRef, measureRef, boundRef, footerRef]) {
      const node = ref?.current
      if (node) observer.observe(node)
    }
    // Web fonts land after first paint and change every row height.
    const fonts = document.fonts
    if (fonts?.ready?.then) void fonts.ready.then(measure).catch(() => undefined)
    return () => observer.disconnect()
  }, [active, total, min, listRef, measureRef, boundRef, footerRef])

  return count
}

/** CSS media query as a boolean; false when matchMedia is missing (jsdom, non-browser shells). */
function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => readMedia(query))
  useLayoutEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia(query)
    setMatches(mq.matches)
    const onChange = () => setMatches(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [query])
  return matches
}

function readMedia(query: string): boolean {
  return typeof window.matchMedia === 'function' ? window.matchMedia(query).matches : false
}
