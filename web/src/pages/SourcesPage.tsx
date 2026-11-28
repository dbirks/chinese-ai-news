import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { getSources, rightsModeWords, type SourceInfo, type SourcesResponse } from '../api/feeds'
import { FeedState } from '../components/feed/LoadMore'
import { dateHHMM, isoTitle } from '../lib/time'
import styles from '../components/feed/feed.module.css'
import pageStyles from './SourcesPage.module.css'

const STATUS_WORDS: Record<string, string> = {
  active: 'Active',
  paused: 'Paused',
  error: 'Having trouble',
}

/** Split methodology markdown into plain text: '## ' lines → h2, blank lines → paragraphs. No HTML rendering. */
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

void methodologyBlocks

function SourceName({ source }: { source: SourceInfo }) {
  return (
    <>
      {source.name}
      {source.name_zh && source.name_zh !== source.name ? (
        <> <span className={pageStyles.nameZh} lang="zh-Hans">{source.name_zh}</span></>
      ) : null}
    </>
  )
}

function SourceStatus({ source }: { source: SourceInfo }) {
  const word = STATUS_WORDS[source.status] ?? source.status
  const cls = source.status === 'active' ? pageStyles.ok : source.status === 'paused' ? pageStyles.muted : pageStyles.bad
  return (
    <span className={`${pageStyles.status} ${cls}`} data-testid={`source-status-${source.id}`}>
      <span className="visually-hidden">Status: </span>{word}
    </span>
  )
}

function HomeLink({ source }: { source: SourceInfo }) {
  return (
    <a
      className={pageStyles.homeLink}
      href={source.homepage}
      rel="noopener noreferrer"
      target="_blank"
      data-testid={`source-home-${source.id}`}
    >
      Homepage <span aria-hidden="true">↗</span>
      <span className="visually-hidden"> (opens in a new tab)</span>
    </a>
  )
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <p className={pageStyles.cardLine}>
      <span className={pageStyles.cardLabel}>{label}</span> {children}
    </p>
  )
}

/**
 * /sources (RIGHTS-05, ED-05): the monitored-source directory — what each
 * source is, what we're allowed to show, and whether it's healthy — plus the
 * sampling caveat and the methodology rendered as plain text.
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
      <header className={styles.header}>
        <h1 className={styles.h1}>Sources</h1>
        <p className={styles.description}>
          The publications and accounts we monitor, and exactly what we&apos;re allowed to show from each.
        </p>
      </header>
      <FeedState loading={settled === null} error={settled?.status === 'error'} onRetry={() => setAttempt((n) => n + 1)}>
        {data ? (
          <>
            <aside className={pageStyles.caveat} data-testid="sources-caveat">
              These are the sources we monitor. They are not a representative sample of
              Chinese-language opinion; mainland sources operate under censorship and other constraints.
            </aside>
            <div className={pageStyles.methodology} data-testid="methodology">
              {methodologyBlocks(data.methodology_md).map((block, i) => (
                <div key={i}>
                  {block.heading !== null ? <h2 className={pageStyles.methodHeading}>{block.heading}</h2> : null}
                  {block.text ? <p className={pageStyles.methodText}>{block.text}</p> : null}
                </div>
              ))}
            </div>
            <table className={pageStyles.table} data-testid="sources-table">
              <caption className="visually-hidden">Monitored sources</caption>
              <thead>
                <tr>
                  <th scope="col">Source</th>
                  <th scope="col">Type</th>
                  <th scope="col">Topics</th>
                  <th scope="col">Region</th>
                  <th scope="col">What we show</th>
                  <th scope="col">Status</th>
                  <th scope="col">Last checked</th>
                  <th scope="col">Homepage</th>
                </tr>
              </thead>
              <tbody>
                {data.sources.map((s) => (
                  <tr key={s.id} data-testid={`source-row-${s.id}`}>
                    <td>
                      <SourceName source={s} />
                      {s.affiliation ? (
                        <span className={pageStyles.affil} data-testid={`affiliation-${s.id}`}> · {s.affiliation}</span>
                      ) : null}
                    </td>
                    <td className={pageStyles.mono}>{s.source_type}</td>
                    <td>{s.topics?.length ? s.topics.join(', ') : '—'}</td>
                    <td>{s.region ?? 'unknown'}</td>
                    <td>{rightsModeWords(s.rights_mode)}</td>
                    <td><SourceStatus source={s} /></td>
                    <td className={pageStyles.mono} title={isoTitle(s.last_success_at)}>{dateHHMM(s.last_success_at)}</td>
                    <td><HomeLink source={s} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className={pageStyles.cards} data-testid="sources-cards">
              {data.sources.map((s) => (
                <li key={s.id} className={pageStyles.card} data-testid={`source-card-${s.id}`}>
                  <p className={pageStyles.cardName}><SourceName source={s} /></p>
                  <p className={pageStyles.mono}>{s.source_type}</p>
                  <Field label="Topics">{s.topics?.length ? s.topics.join(', ') : '—'}</Field>
                  <Field label="Region">{s.region ?? 'unknown'}</Field>
                  {s.affiliation ? <Field label="Affiliation">{s.affiliation}</Field> : null}
                  <Field label="What we show">{rightsModeWords(s.rights_mode)}</Field>
                  <p className={pageStyles.cardLine}><SourceStatus source={s} /></p>
                  <p className={pageStyles.mono} title={isoTitle(s.last_success_at)}>checked {dateHHMM(s.last_success_at)}</p>
                  <HomeLink source={s} />
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </FeedState>
    </div>
  )
}
