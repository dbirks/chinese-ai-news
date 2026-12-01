import { useLayoutEffect, useRef } from 'react'
import { useLocation, useNavigationType } from 'react-router'

/**
 * A new page starts at the top: on a link (PUSH/REPLACE) to a different path, scroll to 0 before paint.
 * Back/forward (POP) is left to the browser's own scroll restoration, query-only changes (feed filters) keep
 * the reader's place, and a `#hash` target scrolls itself (e.g. `#seg-…` paragraph links).
 */
export function useScrollReset(): void {
  const { pathname, hash } = useLocation()
  const navigationType = useNavigationType()
  const lastPath = useRef(pathname)
  useLayoutEffect(() => {
    const changed = lastPath.current !== pathname
    lastPath.current = pathname
    if (!changed || navigationType === 'POP' || hash) return
    window.scrollTo(0, 0)
  }, [pathname, hash, navigationType])
}
