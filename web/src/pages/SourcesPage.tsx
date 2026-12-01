import { useEffect, useState } from 'react'
import { getSources, type SourceInfo, type SourcesResponse } from '../api/feeds'
import { FeedState } from '../components/feed/LoadMore'
import { PageBand } from '../components/PageBand'
import { hhmm, isoTitle, parseISO } from '../lib/time'
import styles from './SourcesPage.module.css'

// --- presentational maps (prototype d033 lines 247–258 / 153–160 + JS 440–441) ---

const STATUS_WORDS: Record<string, string> = {
  active: 'Active',
  paused: 'Paused',
  error: 'Having trouble',
}

const SOURCE_TYPE_LABELS: Record<string, string> = {
  trade_press: 'Trade press',
}

const RIGHTS_LABELS: Record<string, string> = {
  full: 'Full translation',
  excerpt: 'Excerpt',
  summary_only: 'Summary',
  link_only: 'Not published',
}

/** Humanise a source_type code: known codes first, then '_' → ' ' with a capital first letter. */
export function humanizeSourceType(value: string): string {
  if (!value) return '—'
  const known = SOURCE_TYPE_LABELS[value]
  if (known) return known
  const spaced = value.replace(/_/g, ' ').trim()
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

/** Public label for a rights_mode (what we may publish from the source). */
export function rightsLabel(mode: string): string {
  return RIGHTS_LABELS[mode] ?? mode.replace(/_/g, ' ').trim().replace(/^./, (c) => c.toUpperCase())
}

/** CSS-module class for the rights chip: full = filled black, link_only = muted, else outline. */
export function rightsChipClass(mode: string): string {
  if (mode === 'full') return styles.chipFull
  if (mode === 'link_only') return styles.chipMuted
  return styles.chipOutline
}

/** Public status word (falls back to the raw code so nothing is hidden). */
export function statusWord(status: string): string {
  return STATUS_WORDS[status] ?? status
}

/** Colour class for the status dot/word: active = ok, paused = muted, anything else = warn. */
export function statusClass(status: string): string {
  if (status === 'active') return styles.ok
  if (status === 'paused') return styles.muted
  return styles.warn
}

function isSameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
}

/** Checked column: "HH:MM" for today (or a future timestamp), "N days ago" otherwise, "—" for none. */
export function checkedLabel(iso: string | null, now: Date = new Date()): string {
  const d = parseISO(iso)
  if (!d) return '—'
  if (isSameDay(d, now)) return hhmm(iso) || '—'
  const days = Math.round((startOfDay(now) - startOfDay(d)) / 86_400_000)
  if (days <= 0) return hhmm(iso) || '—'
  return days === 1 ? '1 day ago' : `${days} days ago`
}

/** Health counts for the band, derived from the API list (never hard-coded). */
export function sourceCounts(
  sources: SourceInfo[],
): { n: number; l: string; key: string }[] {
  let active = 0
  let trouble = 0
  let paused = 0
  for (const s of sources) {
    if (s.status === 'active') active += 1
    else if (s.status === 'error') trouble += 1
    else if (s.status === 'paused') paused += 1
  }
  return [
    { n: active, l: 'active', key: 'active' },
    { n: trouble, l: 'having trouble', key: 'trouble' },
    { n: paused, l: 'paused', key: 'paused' },
  ]
}

// --- Split methodology markdown into plain text: '## ' lines → h2, blank lines → paragraphs. No HTML. ---
function methodologyBlocks(md: string): { heading: string | null; text: string }[] {
  const blocks: { heading: string | null; text: string }[] = []
  for (const raw of (md ?? '').split(/\n\s*\n/)) {
    const lines = raw.split('\n').map((l) => l.trim()).filter((l) => l !== '')
    if (lines.length === 0) continue
    const heading = lines[0].startsWith('## ') ? lines.shift()!.slice(3) : null
    const text = lines.join(' ')
    if (heading !== null || text) blocks.push({ heading, text })
  }
  return blocks
}

function SourceName({ source }: { source: SourceInfo }) {
  return (
    <span className={styles.name}>
      {source.name}
      {source.name_zh && source.name_zh !== source.name ? (
        <> <span className={styles.nameZh} lang="zh-Hans">{source.name_zh}</span></>
      ) : null}
    </span>
  )
}

function RightsChip({ mode }: { mode: string }) {
  return <span className={`${styles.chip} ${rightsChipClass(mode)}`}>{rightsLabel(mode)}</span>
}

function StatusMark({ status, id }: { status: string; id: string }) {
  const cls = statusClass(status)
  return (
    <span className={`${styles.status} ${cls}`} data-testid={`source-status-${id}`}>
      <span className={styles.dot} aria-hidden="true" />
      <span className={styles.statusText}>{statusWord(status)}</span>
    </span>
  )
}

function Checked({ iso }: { iso: string | null }) {
  return <span className={styles.checked} title={isoTitle(iso)}>{checkedLabel(iso)}</span>
}

/**
 * /sources (RIGHTS-05, ED-05): the monitored-source directory — what each source is, what we're allowed to
 * publish from it, and whether it's healthy — plus the sampling caveat and the methodology as plain text.
 * Desktop renders a table, phone renders stacked cards (prototype p-/ph-sources.png).
 */
export function SourcesPage() {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<
    { attempt: number; status: 'ok'; data: SourcesResponse } | { attempt: number; status: 'error' } | null
  >(null)

  useEffect(() => {
    let alive = true
    getSources()
      .then((res) => { if (alive) setResult({ attempt, status: 'ok', data: res }) })
      .catch(() => { if (alive) setResult({ attempt, status: 'error' }) })
    return () => { alive = false }
  }, [attempt])

  const settled = result !== null && result.attempt === attempt ? result : null
  const data = settled?.status === 'ok' ? settled.data : null

  return (
    <div className={styles.page} data-testid="sources-page">
      <PageBand
        title="Sources"
        sub={
          <>
            <span className={styles.subFull}>
              The publications and accounts we monitor, and what we&apos;re allowed to publish from each.
            </span>
            <span className={styles.subShort}>What we monitor and what we&apos;re allowed to publish.</span>
          </>
        }
        aside={
          data ? (
            <div className={styles.counts} data-testid="source-counts">
              {sourceCounts(data.sources).map((c) => (
                <div key={c.key} className={styles.count}>
                  <span className={styles.countNum}>{c.n}</span>
                  <span className={styles.countLabel}>{c.l}</span>
                </div>
              ))}
            </div>
          ) : undefined
        }
      />
      <div className={styles.body}>
        <FeedState loading={settled === null} error={settled?.status === 'error'} onRetry={() => setAttempt((n) => n + 1)}>
          {data ? (
            <>
              <div className={styles.note} data-testid="sources-note">
                <span className={styles.noteLabel}>Note</span>
                <span className={styles.noteText}>
                  These are the sources we monitor. They are not a representative sample of Chinese-language opinion;
                  mainland sources operate under censorship and other constraints.
                </span>
              </div>

              <table className={styles.table} data-testid="sources-table">
                <caption className="visually-hidden">Monitored sources</caption>
                <thead>
                  <tr>
                    <th scope="col">Source</th>
                    <th scope="col">Type</th>
                    <th scope="col">Topics</th>
                    <th scope="col">We publish</th>
                    <th scope="col">Status</th>
                    <th scope="col">Checked</th>
                  </tr>
                </thead>
                <tbody>
                  {data.sources.map((s) => (
                    <tr key={s.id} data-testid={`source-row-${s.id}`}>
                      <td><SourceName source={s} /></td>
                      <td className={styles.cellText}>{humanizeSourceType(s.source_type)}</td>
                      <td className={styles.cellText}>{s.topics?.length ? s.topics.join(', ') : '—'}</td>
                      <td><RightsChip mode={s.rights_mode} /></td>
                      <td><StatusMark status={s.status} id={s.id} /></td>
                      <td><Checked iso={s.last_success_at} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <ul className={styles.cards} data-testid="sources-cards">
                {data.sources.map((s) => (
                  <li key={s.id} className={styles.card} data-testid={`source-card-${s.id}`}>
                    <div className={styles.cardTop}>
                      <SourceName source={s} />
                      <StatusMark status={s.status} id={s.id} />
                    </div>
                    <p className={styles.cardMeta}>
                      {humanizeSourceType(s.source_type)}
                      {s.topics?.length ? ` · ${s.topics.join(', ')}` : ''}
                    </p>
                    <div className={styles.cardBottom}>
                      <RightsChip mode={s.rights_mode} />
                      <span className={styles.cardChecked}>
                        checked <Checked iso={s.last_success_at} />
                      </span>
                    </div>
                  </li>
                ))}
              </ul>

              <div className={styles.methodology} data-testid="methodology">
                {methodologyBlocks(data.methodology_md).map((block, i) => (
                  <div key={i}>
                    {block.heading !== null ? <h2 className={styles.methodHeading}>{block.heading}</h2> : null}
                    {block.text ? <p className={styles.methodText}>{block.text}</p> : null}
                  </div>
                ))}
              </div>
            </>
          ) : null}
        </FeedState>

        {/* D-034: the honest notices left the footer and live here, at the bottom of the page that
            explains what we publish. Static text — it shows even when the directory failed to load. */}
        <section className={styles.notices} data-testid="source-notices" aria-labelledby="notices-heading">
          <h2 className={styles.noticesHeading} id="notices-heading">Notices</h2>
          <p className={styles.noticesText}>
            Summaries and translations are machine-generated and reviewed by a second model.
            Translation review is not fact-checking.
          </p>
          <p className={styles.noticesText}>
            Chinese is set in KingHwa OldSong (<span lang="zh-Hant">京華老宋体</span>) by TerryWang,
            used under the author&apos;s{' '}
            <a className={styles.noticesLink} href="/fonts/LICENSE-KingHwaOldSong.txt">free-use licence</a>.
          </p>
        </section>
      </div>
    </div>
  )
}
