import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import type { FeedCounts, StoryCard } from '../api/types'
import { MODE_LABELS, SECTION_NAMES, SECTION_ORDER, feedParams, filterQuery, formLabel, getLatest, useFeed } from '../api/feeds'
import { getFeedCounts } from '../api/counts'
import { FeedState, LoadMore } from '../components/feed/LoadMore'
import { PageBand } from '../components/PageBand'
import { hhmm, isoTitle, parseISO } from '../lib/time'
import styles from './LatestPage.module.css'

// --- display vocabulary (prototype d033 lines 138–156 + logic `latest` 411–415) ---

/** Short section word used in the row label ("MODELS · NEWS"); the sidebar spells the name out. */
export const SECTION_SHORT: Record<string, string> = {
  models_research: 'Models',
  voices: 'Voices',
  open_source: 'Open',
  industry_society: 'Industry',
}

/** FORM chips on the `?form=` filter (empty = All). The design's six words, except that "Feature" and "Essay" are
 *  not forms the pipeline assigns (pipeline/schemas.py Form), so those slots show Interview and Engineering blog. */
export const FORM_CHIPS: { label: string; value: string }[] = [
  { label: 'All', value: '' },
  { label: 'News', value: 'news' },
  { label: 'Opinion', value: 'opinion' },
  { label: 'Interview', value: 'interview' },
  { label: 'Research', value: 'research' },
  { label: 'Engineering blog', value: 'engineering_blog' },
]

const WEEKDAYS = ['SUNDAY', 'MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY']
const MONTHS = ['JANUARY', 'FEBRUARY', 'MARCH', 'APRIL', 'MAY', 'JUNE', 'JULY', 'AUGUST', 'SEPTEMBER', 'OCTOBER', 'NOVEMBER', 'DECEMBER']

const HIDE_PARAM = 'hide'

/** Sections the reader has hidden, read back from `?hide=voices,open_source`. */
export function hiddenSections(searchParams: URLSearchParams): string[] {
  return (searchParams.get(HIDE_PARAM) ?? '')
    .split(',')
    .map((s) => s.trim())
    .filter((s) => s !== '')
}

/** The form word to show: the story's first form (the pipeline's primary type). */
export function storyForm(story: StoryCard): string | null {
  const first = (story.forms ?? [])[0]
  return first ? formLabel(first) : null
}

function sectionWord(story: StoryCard): string {
  return story.section
    ? SECTION_SHORT[story.section] ?? SECTION_NAMES[story.section] ?? story.section
    : 'Unfiled'
}

/** Local calendar day of a story (published time, else when we found it). */
export function dayKeyOf(story: StoryCard, now: Date = new Date()): string {
  const d = parseISO(story.published_at ?? story.discovered_at) ?? now
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
}

/** "TODAY · MONDAY 30 NOVEMBER", "YESTERDAY · …", otherwise the weekday and date (year when it differs). */
export function dayLabel(date: Date, now: Date = new Date()): string {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((start(now) - start(date)) / 86_400_000)
  const rest = `${WEEKDAYS[date.getDay()]} ${date.getDate()} ${MONTHS[date.getMonth()]}` +
    (date.getFullYear() === now.getFullYear() ? '' : ` ${date.getFullYear()}`)
  if (days === 0) return `TODAY · ${rest}`
  if (days === 1) return `YESTERDAY · ${rest}`
  return rest
}

export interface DayGroup {
  key: string
  label: string
  items: StoryCard[]
}

/** Group the loaded stories by local day, keeping the API's newest-first order. */
export function groupByDay(stories: StoryCard[], now: Date = new Date()): DayGroup[] {
  const groups: DayGroup[] = []
  const index = new Map<string, DayGroup>()
  for (const story of stories) {
    const d = parseISO(story.published_at ?? story.discovered_at) ?? now
    const key = dayKeyOf(story, now)
    let group = index.get(key)
    if (!group) {
      group = { key, label: dayLabel(d, now), items: [] }
      index.set(key, group)
      groups.push(group)
    }
    group.items.push(story)
  }
  return groups
}

/** True when a filter (server-side or a hidden section) narrows the list. */
export function isFiltered(searchParams: URLSearchParams): boolean {
  const { form, topic, source, section } = feedParams(searchParams)
  return [form, topic, source, section].some((v) => v !== null && v !== '') || hiddenSections(searchParams).length > 0
}

function modeWords(story: StoryCard): string[] {
  const words: string[] = []
  // UX-01: anything we cannot publish in full is marked on the row.
  if (story.mode !== 'full') words.push(MODE_LABELS[story.mode] ?? 'summary')
  if (story.is_archival) words.push('archive')
  return words
}

/** CSS-module class carrying the section's colour as `--sec` (the sidebar swatch + dither). */
const SEC_CLASS: Record<string, string> = {
  models_research: styles.secModelsResearch,
  voices: styles.secVoices,
  open_source: styles.secOpenSource,
  industry_society: styles.secIndustrySociety,
}

// --- week counts for the band and the sidebar -----------------------------

function useWeekCounts(): FeedCounts | null {
  const [counts, setCounts] = useState<FeedCounts | null>(null)
  useEffect(() => {
    let alive = true
    // No retry UI and no error state to show: the counts are decoration on a list that already
    // works without them, so a failed call simply leaves the numbers out (never a made-up total).
    getFeedCounts()
      .then((c) => { if (alive) setCounts(c) })
      .catch(() => { /* counts stay absent */ })
    return () => { alive = false }
  }, [])
  return counts
}

/**
 * /latest (UX-01/UX-02/UX-05, D-033 §Latest): everything published, newest first, grouped by
 * local day. The sidebar toggles whole sections off (client-side, kept in the URL as `?hide=`)
 * and narrows to one form; source/topic/section URLs still work and are honoured by the API.
 */
export function LatestPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const query = filterQuery(searchParams)
  const feed = useFeed((cursor) => getLatest({ ...feedParams(searchParams), cursor }), query)
  const counts = useWeekCounts()

  const form = searchParams.get('form') ?? ''
  const hidden = hiddenSections(searchParams)
  const hiddenSet = new Set(hidden)

  const setParam = (key: string, value: string) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value) next.set(key, value)
      else next.delete(key)
      return next
    })
  }

  const toggleSection = (key: string) => {
    const next = hiddenSet.has(key) ? hidden.filter((k) => k !== key) : [...hidden, key]
    setParam(HIDE_PARAM, next.join(','))
  }

  const shown = feed.items.filter((s) => !(s.section && hiddenSet.has(s.section)))
  const groups = groupByDay(shown)

  return (
    <div className={styles.page} data-testid="latest-page">
      <PageBand
        title="Latest"
        aside={
          counts
            ? <span className={styles.weekTotal} data-testid="week-total">{counts.week_total} stories this week</span>
            : undefined
        }
      />
      <div className={styles.body}>
        <aside className={styles.sidebar} aria-label="Filters">
          <div className={styles.group}>
            <span className={styles.groupLabel} id="latest-sections-label">Sections</span>
            <div className={styles.secList} role="group" aria-labelledby="latest-sections-label">
              {SECTION_ORDER.map((key) => {
                const off = hiddenSet.has(key)
                const n = counts?.by_section[key]
                return (
                  <button
                    key={key}
                    type="button"
                    className={`${styles.secRow} ${SEC_CLASS[key] ?? ''} ${off ? styles.secOff : ''}`}
                    // Pressed = the section is shown; the visible name and count are the accessible name.
                    aria-pressed={!off}
                    data-testid={`section-toggle-${key}`}
                    onClick={() => toggleSection(key)}
                  >
                    <span className={styles.swatch} aria-hidden="true" />
                    <span className={styles.secName}>{SECTION_NAMES[key]}</span>
                    {n !== undefined ? <span className={styles.secCount}>{n}</span> : null}
                  </button>
                )
              })}
            </div>
          </div>
          <div className={styles.group}>
            <span className={styles.groupLabel} id="latest-forms-label">Form</span>
            <div className={styles.chips} role="group" aria-labelledby="latest-forms-label">
              {FORM_CHIPS.map((chip) => {
                const active = form === chip.value
                return (
                  <button
                    key={chip.label}
                    type="button"
                    className={`${styles.chip} ${active ? styles.chipActive : ''}`}
                    aria-pressed={active}
                    data-testid={`form-chip-${chip.value || 'all'}`}
                    onClick={() => setParam('form', chip.value)}
                  >
                    {chip.label}
                  </button>
                )
              })}
            </div>
          </div>
        </aside>

        <div className={styles.list}>
          <FeedState loading={feed.loading} error={feed.error} onRetry={feed.retry}>
            {shown.length === 0 ? (
              <p className={styles.empty} data-testid="feed-empty">
                {isFiltered(searchParams)
                  ? 'Nothing matches these filters.'
                  : 'No new stories yet. Sources are checked about every hour.'}
              </p>
            ) : (
              <>
                {groups.map((group) => (
                  <section className={styles.dayGroup} key={group.key} data-testid={`day-${group.key}`}>
                    <h2 className={styles.dayLabel}>{group.label}</h2>
                    {group.items.map((story) => (
                      <article className={styles.row} key={story.id} data-testid="story-row">
                        <div className={styles.rowMain}>
                          <div className={styles.rowLabel}>
                            {story.section ? (
                              <span
                                className={styles.dot}
                                style={{ background: `var(--sec-${story.section})` }}
                                aria-hidden="true"
                              />
                            ) : null}
                            <span className={styles.labelText}>
                              {sectionWord(story)}
                              {/* desktop: "{SECTION} · {FORM}"; phone moves the form word to the mono line */}
                              {storyForm(story) ? <span className={styles.labelForm}> · {storyForm(story)}</span> : null}
                            </span>
                          </div>
                          <h3 className={styles.title}>
                            <Link to={`/a/${story.id}`} className={styles.titleLink}>
                              {story.title_en}
                            </Link>
                          </h3>
                          {story.teaser?.[0] ? <p className={styles.tease}>{story.teaser[0]}</p> : null}
                          <p className={styles.src} data-testid={`row-src-${story.id}`}>
                            {story.source?.name ?? 'Unknown source'}
                            {storyForm(story) ? <span className={styles.srcForm}> · {storyForm(story)}</span> : null}
                            {modeWords(story).map((word) => (
                              <span key={word} className={styles.modeWord}> · {word}</span>
                            ))}
                          </p>
                        </div>
                        <div className={styles.rowTime}>
                          <span title={isoTitle(story.published_at)}>{hhmm(story.published_at) || '—'}</span>
                        </div>
                      </article>
                    ))}
                  </section>
                ))}
                <LoadMore cursor={feed.cursor} loading={feed.settled?.status === 'loading'} onLoadMore={feed.loadMore} />
              </>
            )}
          </FeedState>
        </div>
      </div>
    </div>
  )
}
