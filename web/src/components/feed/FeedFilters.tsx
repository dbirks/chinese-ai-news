import { useSearchParams } from 'react-router'
import type { SourceInfo } from '../../api/feeds'
import { FORM_OPTIONS, SECTION_NAMES, SECTION_ORDER } from '../../api/feeds'
import styles from './feed.module.css'

const FILTER_KEYS = ['section', 'form', 'source', 'topic'] as const

/**
 * Feed filter bar (UX-05): section chips + form/source selects, all persisted
 * in the URL query so any filtered view is shareable and back/forward-safe.
 */
export function FeedFilters({ sources = [] }: { sources?: SourceInfo[] }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const section = searchParams.get('section') ?? ''
  const form = searchParams.get('form') ?? ''
  const source = searchParams.get('source') ?? ''
  const hasFilters = FILTER_KEYS.some((k) => searchParams.get(k))

  const setParam = (key: string, value: string) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value) next.set(key, value)
      else next.delete(key)
      return next
    })
  }

  return (
    <div className={styles.filters} data-testid="feed-filters">
      <div className={styles.chips} role="group" aria-label="Section">
        <button
          type="button"
          className={section === '' ? styles.chipActive : styles.chipBtn}
          aria-pressed={section === ''}
          data-testid="filter-section-all"
          onClick={() => setParam('section', '')}
        >
          All sections
        </button>
        {SECTION_ORDER.map((key) => (
          <button
            key={key}
            type="button"
            className={section === key ? styles.chipActive : styles.chipBtn}
            aria-pressed={section === key}
            data-testid={`filter-section-${key}`}
            onClick={() => setParam('section', key)}
          >
            <span className={styles.chipDot} style={{ background: `var(--sec-${key})` }} aria-hidden="true" />
            {SECTION_NAMES[key]}
          </button>
        ))}
      </div>
      <div className={styles.selects}>
        <label className={styles.selectLabel}>
          Form
          <select
            className={styles.select}
            value={form}
            data-testid="filter-form"
            onChange={(e) => setParam('form', e.target.value)}
          >
            <option value="">All</option>
            {FORM_OPTIONS.map((f) => (
              <option key={f.value} value={f.value}>{f.label}</option>
            ))}
          </select>
        </label>
        <label className={styles.selectLabel}>
          Source
          <select
            className={styles.select}
            value={source}
            data-testid="filter-source"
            onChange={(e) => setParam('source', e.target.value)}
          >
            <option value="">All</option>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </label>
        {hasFilters ? (
          <button
            type="button"
            className={styles.clear}
            data-testid="clear-filters"
            onClick={() => {
              setSearchParams((prev) => {
                const next = new URLSearchParams()
                const keep = prev.get('type') // the font-pair toggle is not a filter
                if (keep) next.set('type', keep)
                return next
              })
            }}
          >
            Clear filters
          </button>
        ) : null}
      </div>
    </div>
  )
}
