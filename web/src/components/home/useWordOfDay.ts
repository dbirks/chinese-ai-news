// Word of the day follows the reader's calendar, not the server's: the slot turns at their local
// midnight. The word from /api/home (or the masthead's own fetch) stays on screen until the local
// day's word arrives, so the slot never blanks or flickers.
import { useEffect, useState } from 'react'
import { fixturesEnabled, getJSON, homeFixture } from '../../api/client'
import type { FeaturedWord } from '../../api/types'

/** The reader's calendar date as YYYY-MM-DD — local fields, never toISOString() (that is UTC). */
export function localDay(now: Date = new Date()): string {
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

/** Milliseconds from `now` until the next local midnight. */
export function msUntilLocalMidnight(now: Date = new Date()): number {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1).getTime() - now.getTime()
}

/** The featured word for one calendar day; the API rejects days more than ±1 from today (UTC). */
export function fetchWordOfDay(day: string): Promise<FeaturedWord | null> {
  if (fixturesEnabled()) return Promise.resolve(homeFixture().featured_word)
  return getJSON<FeaturedWord | null>(`/api/featured-word?day=${day}`)
}

/**
 * The word for the reader's local day, falling back to `initial` while it loads and after a failed
 * load. Refetches two seconds after local midnight, and when a backgrounded tab is revealed on a
 * new day (a laptop that slept through midnight would otherwise show yesterday's word all morning).
 */
export function useWordOfDay(initial: FeaturedWord | null): FeaturedWord | null {
  // undefined = "we haven't heard from the local-day fetch yet", so `initial` is still on screen.
  const [fetched, setFetched] = useState<FeaturedWord | null | undefined>(undefined)

  useEffect(() => {
    let alive = true
    let day = localDay()
    let timer: number | undefined

    const load = () => {
      day = localDay()
      fetchWordOfDay(day)
        .then((word) => {
          if (alive) setFetched(word ?? null)
        })
        .catch(() => {
          /* keep showing what is on screen: `initial` on first load, yesterday's word after one */
        })
    }

    const schedule = () => {
      timer = window.setTimeout(() => {
        load()
        schedule()
      }, msUntilLocalMidnight() + 2000)
    }

    const onVisible = () => {
      if (document.visibilityState === 'visible' && localDay() !== day) load()
    }

    load()
    schedule()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      if (timer !== undefined) window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [])

  return fetched === undefined ? initial : fetched
}
