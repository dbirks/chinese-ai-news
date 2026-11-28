import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { getPerson, type PersonProfile } from '../api/feeds'
import { StoryList } from '../components/feed/StoryList'
import styles from '../components/feed/feed.module.css'
import pageStyles from './PeoplePage.module.css'

/**
 * /people/:id (ENT-04): entity profile — roles with as-of dates and their
 * sources, an honest review-status note, and the articles tied to the person.
 */
export function PeoplePage() {
  const { id } = useParams<{ id: string }>()
  const [attempt, setAttempt] = useState(0)
  type Result = { attempt: number; status: 'ok'; person: PersonProfile | null } | { attempt: number; status: 'error' }
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    let alive = true
    getPerson(id ?? '')
      .then((p) => { if (alive) setResult({ attempt, status: 'ok', person: p }) })
      .catch(() => { if (alive) setResult({ attempt, status: 'error' }) })
    return () => { alive = false }
  }, [id, attempt])

  // loading is derived (also covers an in-flight retry), like HomePage.
  const settled = result !== null && result.attempt === attempt ? result : null

  if (!settled) {
    return (
      <div className={styles.page}>
        <div className={styles.skeleton} data-testid="people-loading" aria-busy="true">
          <span className="visually-hidden">Loading profile…</span>
          <div className={styles.bar} style={{ width: '36%', height: '24px' }} />
          <div className={styles.bar} style={{ width: '55%' }} />
          <div className={styles.bar} style={{ width: '44%' }} />
        </div>
      </div>
    )
  }

  if (settled.status === 'error') {
    return (
      <div className={styles.page} data-testid="people-error">
        <div className={styles.header}>
          <h1 className={styles.h1}>People</h1>
        </div>
        <div className={styles.error} data-testid="feed-error" role="alert">
          <p className={styles.errorText}>The profile couldn&apos;t load. The site may be updating — try again in a minute.</p>
          <button type="button" className={styles.more} data-testid="feed-retry" onClick={() => setAttempt((n) => n + 1)}>
            Retry
          </button>
        </div>
      </div>
    )
  }

  const person = settled.person
  if (person === null) {
    return (
      <div className={styles.page} data-testid="people-missing">
        <div className={styles.header}>
          <h1 className={styles.h1}>People</h1>
        </div>
        <p className={styles.empty} data-testid="people-404">
          We don&apos;t have a profile for this person.
        </p>
        <p className={pageStyles.backLine}>
          <Link to="/latest" className={pageStyles.back}>Browse the latest stories instead</Link>
        </p>
      </div>
    )
  }

  // The contract's PersonResponse.articles is a flat StoryCard[] — it carries no
  // per-article "authored vs mentioned" role, so we show one honest "Articles"
  // list ("the articles this person appears in") and attribute via the author line.
  const articles = person.articles ?? []

  return (
    <div className={styles.page} data-testid="people-page">
      <header className={styles.header}>
        <h1 className={styles.h1} data-testid="person-name">
          {person.name_zh ? (
            <span lang="zh-Hans" className={pageStyles.nameZh}>{person.name_zh}</span>
          ) : null}
          {person.name_zh && person.name_en ? ' ' : null}
          {person.name_en ?? person.name_zh ?? 'Unnamed person'}
        </h1>
        <p className={styles.description} data-testid="person-kind">
          {person.kind === 'person' ? 'Person' : person.kind.replace(/_/g, ' ')}
          {person.context_note ? ` — ${person.context_note}` : ''}
        </p>
        {person.status === 'unreviewed' ? (
          <p className={pageStyles.statusNote} data-testid="person-unreviewed">
            This profile hasn&apos;t been reviewed by an editor yet.
          </p>
        ) : person.status !== 'approved' ? (
          <p className={pageStyles.statusNote} data-testid="person-status">
            Profile status: {person.status.replace(/_/g, ' ')}.
          </p>
        ) : null}
      </header>

      <section className={pageStyles.roles} aria-label="Roles" data-testid="person-roles">
        <h2 className={pageStyles.band}>Roles</h2>
        {(person.roles ?? []).length === 0 ? (
          <p className={styles.empty}>No roles recorded yet.</p>
        ) : (
          <ul className={pageStyles.roleList}>
            {person.roles.map((role, i) => (
              <li key={i} className={pageStyles.role} data-testid={`role-${i}`}>
                <span className={pageStyles.roleName}>
                  {role.role}
                  {role.org ? ` · ${role.org}` : ''}
                </span>
                <span className={styles.meta}>
                  {role.as_of ? `as of ${role.as_of}` : 'as-of date unknown'}
                  {role.source_url ? (
                    <>
                      {' · '}
                      <a href={role.source_url} rel="noopener noreferrer" target="_blank" className={pageStyles.roleSource}>
                        source <span aria-hidden="true">↗</span>
                      </a>
                    </>
                  ) : ''}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={pageStyles.articles} aria-label="Articles" data-testid="person-articles">
        <h2 className={pageStyles.band}>Articles</h2>
        {articles.length === 0 ? (
          <p className={styles.empty}>No published articles reference this person yet.</p>
        ) : (
          <StoryList stories={articles} showAuthor />
        )}
      </section>
    </div>
  )
}
