// Time helpers for meta lines and tooltips (contract: docs/ARCHITECTURE.md §9).
// Ages are shown short ("12m", "3h", "2d"); older items fall back to a date. Exact
// timestamps stay reachable through title= tooltips via isoTitle().
import type { StoryCard } from '../api/types'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export function parseISO(iso: string | null): Date | null {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d
}

function pad(n: number): string {
  return n < 10 ? `0${n}` : String(n)
}

/** "Mar 4" (or "Mar 4 2025" when the year differs from `now`). */
export function shortDate(iso: string | null, now: Date = new Date()): string {
  const d = parseISO(iso)
  if (!d) return 'unknown date'
  const label = `${MONTHS[d.getMonth()]} ${d.getDate()}`
  return d.getFullYear() === now.getFullYear() ? label : `${label} ${d.getFullYear()}`
}

/** "12m", "3h", "2d", a date for anything older than a week, "date unknown" for null/bad input. */
export function relativeAge(iso: string | null, now: Date = new Date()): string {
  const d = parseISO(iso)
  if (!d) return 'date unknown'
  const minutes = Math.floor(Math.max(0, now.getTime() - d.getTime()) / 60000)
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days}d`
  return shortDate(iso, now)
}

/** Local "HH:MM" ("" when there is no timestamp). */
export function hhmm(iso: string | null): string {
  const d = parseISO(iso)
  return d ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : ''
}

/** Local "Nov 28 14:02" ("unknown date" when there is no timestamp). */
export function dateHHMM(iso: string | null, now: Date = new Date()): string {
  const d = parseISO(iso)
  if (!d) return 'unknown date'
  return `${shortDate(iso, now)} ${hhmm(iso)}`
}

/** Exact UTC string for title= tooltips, e.g. "2026-11-28 14:02:07 UTC". */
export function isoTitle(iso: string | null): string | undefined {
  const d = parseISO(iso)
  if (!d) return undefined
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ` +
    `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())} UTC`
}

/** Age for a story card: published time when known, otherwise when it was first found. */
export function storyAge(story: Pick<StoryCard, 'published_at' | 'discovered_at'>, now: Date = new Date()): string {
  if (story.published_at) return relativeAge(story.published_at, now)
  const found = relativeAge(story.discovered_at, now)
  return found === 'date unknown' ? 'date unknown' : `found ${found}`
}
