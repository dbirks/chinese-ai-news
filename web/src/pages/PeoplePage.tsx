// /people/:id (ENT-04, D-033 §People): a black header band with the licence-checked photo (or the
// dithered initials block), the name in both scripts, the newest role and an honest review note; below it
// the 7fr/5fr body — the articles this person appears in on the left, the sourced background and the role
// history on the right. Phone order per ph-people.png: background, articles, roles.
// Nothing here is inferred: no dates the API didn't send, no photo we don't serve, no "reviewed" claim.
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { getPerson, type PersonProfile } from '../api/feeds'
import { PageBand } from '../components/PageBand'
import { SafeLink } from '../components/SafeLink'
import { safeHref } from '../lib/safe-url'
import { parseISO, storyAge } from '../lib/time'
import styles from './PeoplePage.module.css'

type Result =
  | { attempt: number; status: 'ok'; person: PersonProfile | null }
  | { attempt: number; status: 'error' }

/** Month words for "as of Jun 2026" (the design's role wording). */
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** Short section word in the article-row label; the swatch colour is never the only signal. */
const SECTION_WORDS: Record<string, string> = {
  models_research: 'models',
  voices: 'voices',
  open_source: 'open',
  industry_society: 'industry',
}

/**
 * "2026-06-01" → "Jun 2026"; null when there is no readable date (never guessed).
 * A plain date is read from its own digits, so a UTC-midnight value never shifts a month in a
 * western timezone the way `new Date('2026-06-01')` would.
 */
export function monthYear(iso: string | null | undefined): string | null {
  const value = (iso ?? '').trim()
  if (!value) return null
  const parts = /^(\d{4})-(\d{2})-\d{2}/.exec(value)
  if (!parts) return null
  const month = Number(parts[2])
  return month >= 1 && month <= 12 ? `${MONTHS[month - 1]} ${parts[1]}` : null
}

type Role = PersonProfile['roles'][number]

/** Newest dated role first; roles without an as-of date keep their order at the end. */
export function orderedRoles(roles: Role[]): Role[] {
  return roles
    .map((role, i) => ({ role, i, time: parseISO(role.as_of)?.getTime() ?? null }))
    .sort((a, b) => {
      if (a.time === null && b.time === null) return a.i - b.i
      if (a.time === null) return 1
      if (b.time === null) return -1
      return b.time - a.time || a.i - b.i
    })
    .map((row) => row.role)
}

/** One role as the design words it: "Founder & CEO, Example Lab · as of Jun 2026". */
export function roleLine(role: Role): string {
  const org = role.org?.trim()
  const name = org ? `${role.role}, ${org}` : role.role
  const asOf = monthYear(role.as_of)
  return asOf ? `${name} · as of ${asOf}` : name
}

/** The band's role line: the newest recorded role, else the article context we were given. */
export function headlineRole(person: PersonProfile): string | null {
  const [newest] = orderedRoles(person.roles ?? [])
  if (newest) return roleLine(newest)
  const note = person.context_note?.trim()
  return note ? note : null
}

/** The dithered block's initials: two letters of the English name, else the first Chinese glyph. */
export function initials(person: PersonProfile): string {
  const en = person.name_en?.trim()
  if (en) {
    const letters = en
      .split(/\s+/)
      .filter((word) => /^[\p{L}]/u.test(word))
      .map((word) => word.charAt(0).toUpperCase())
    return letters.slice(0, 2).join('')
  }
  const zh = person.name_zh?.trim()
  return zh ? zh.slice(0, 1) : ''
}

/** Honest review wording for the band note (null once an editor approved the profile). */
export function reviewNote(status: string): string | null {
  if (status === 'approved') return null
  if (status === 'retired') return 'This profile has been retired.'
  // 'auto' = the profile came from the D-031 web-sourced intro: say so in words, not with the internal status.
  // D-034 (owner): an automatic profile is the normal state, so it carries no review notice.
  if (status === 'unreviewed' || status === 'auto') return null
  const words = status.replace(/_/g, ' ')
  return `Not yet reviewed by an editor · status: ${words}`
}

function Band({ person }: { person: PersonProfile }) {
  const [photoBroken, setPhotoBroken] = useState(false)
  // The photo is served by our own API (`/api/people/<id>/photo`); an address that is not an http(s)
  // link or a same-origin path never reaches `src` — the initials block stands in.
  const photoUrl = safeHref(person.photo?.url)
  const photo = photoBroken || photoUrl === undefined ? null : person.photo ?? null
  const name = person.name_en ?? person.name_zh ?? 'Unnamed person'
  const zh = person.name_zh && person.name_en ? person.name_zh : null
  const role = headlineRole(person)
  const note = reviewNote(person.status)
  const kind = person.kind && person.kind !== 'person' ? person.kind.replace(/_/g, ' ') : null
  const credit = photo
    ? [photo.credit?.trim(), photo.license?.trim()].filter(Boolean).join(', ')
    : ''

  return (
    <div className={styles.band} data-testid="people-band">
      <div className={styles.bandInner}>
        {photo ? (
          <div className={styles.photoFrame}>
            <img
              className={styles.photo}
              src={photoUrl}
              alt={`${name} — photo`}
              width={150}
              height={180}
              loading="lazy"
              onError={() => setPhotoBroken(true)}
              data-testid="person-photo"
            />
            {/* our own dither over the photo: the same 4px dot grid as the placeholder */}
            <span className={styles.photoDots} aria-hidden="true" />
          </div>
        ) : (
          <div className={styles.photoBlock} aria-hidden="true" data-testid="person-photo-placeholder">
            <span className={styles.initials}>{initials(person)}</span>
          </div>
        )}

        <div className={styles.bandText}>
          {kind ? <span className={styles.kind}>{kind}</span> : null}
          <div className={styles.nameRow}>
            <h1 className={styles.name} data-testid="person-name">
              {name}
            </h1>
            {zh ? (
              <span lang="zh-Hans" className={styles.nameZh}>
                {zh}
              </span>
            ) : null}
          </div>
          {role ? (
            <p className={styles.roleLine} data-testid="person-role">
              {role}
            </p>
          ) : null}
          {note || credit ? (
            <p className={styles.noteRow}>
              {note ? (
                <span className={styles.review} data-testid="person-unreviewed">
                  {note}
                </span>
              ) : null}
              {photo && credit ? (
                <SafeLink
                  url={photo.file_page_url}
                  className={styles.credit}
                  testId="person-photo-credit"
                  withheldTitle="The file page for this photo is not a clickable web link."
                >
                  {`Photo: ${credit}`} <span aria-hidden="true">↗</span>
                </SafeLink>
              ) : null}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  )
}

/** Module-load clock: the ages in the article list are approximate; tests pass their own data. */
const NOW = new Date()

/**
 * One article row. Desktop (p-people.png): section swatch + word, the title (the link) and the
 * first summary bullet. Phone (ph-people.png): the title with "source · age" under it.
 */
function ArticleRow({ story }: { story: PersonProfile['articles'][number] }) {
  const section = story.section ?? null
  const word = section ? SECTION_WORDS[section] ?? section : 'unfiled'
  const teaser = story.teaser?.[0]?.trim()
  const source = story.source?.name?.trim() || 'Unknown source'
  return (
    <article className={styles.articleRow} data-testid={`person-article-${story.id}`}>
      <p className={styles.rowLabel}>
        <span
          className={styles.swatch}
          style={{ background: section ? `var(--sec-${section})` : 'var(--muted)' }}
          aria-hidden="true"
        />
        {word}
      </p>
      <h3 className={styles.articleTitle}>
        <Link to={`/a/${story.id}`} className={styles.articleLink}>
          {story.title_en}
        </Link>
      </h3>
      {teaser ? <p className={styles.articleTease}>{teaser}</p> : null}
      <p className={styles.rowSrc}>
        {source} · {storyAge(story, NOW)}
      </p>
    </article>
  )
}

/**
 * /people/:id (ENT-04): the minimal profile a name link leads to. Roles carry their as-of date and
 * their source, the background says which page it was summarised from (and by which model), and an
 * unapproved profile says so. 404 is a stated absence, never an empty profile.
 */
export function PeoplePage() {
  const { id } = useParams<{ id: string }>()
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    let alive = true
    getPerson(id ?? '')
      .then((person) => {
        if (alive) setResult({ attempt, status: 'ok', person })
      })
      .catch(() => {
        if (alive) setResult({ attempt, status: 'error' })
      })
    return () => {
      alive = false
    }
  }, [id, attempt])

  // loading is derived (also covers an in-flight retry), like HomePage.
  const settled = result !== null && result.attempt === attempt ? result : null

  if (!settled) {
    return (
      <div className={styles.page}>
        <PageBand title="People" />
        <div className={styles.loading} data-testid="people-loading" aria-busy="true">
          <span className="visually-hidden">Loading profile…</span>
          <div className={styles.bar} style={{ width: '36%' }} />
          <div className={styles.bar} style={{ width: '55%' }} />
          <div className={styles.bar} style={{ width: '44%' }} />
        </div>
      </div>
    )
  }

  if (settled.status === 'error') {
    return (
      <div className={styles.page} data-testid="people-error">
        <PageBand title="People" />
        <div className={styles.state} role="alert" data-testid="feed-error">
          <p className={styles.stateText}>
            The profile couldn&apos;t load. The site may be updating — try again in a minute.
          </p>
          <button type="button" className={styles.retry} data-testid="feed-retry" onClick={() => setAttempt((n) => n + 1)}>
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
        <PageBand title="People" />
        <div className={styles.state}>
          <p className={styles.stateText} data-testid="people-404">
            We don&apos;t have a profile for this person.
          </p>
          <p className={styles.stateText}>
            <Link to="/latest" className={styles.link}>
              Browse the latest stories instead
            </Link>
          </p>
        </div>
      </div>
    )
  }

  const roles = orderedRoles(person.roles ?? [])
  const articles = person.articles ?? []
  const background = person.background ?? null
  const extraSources = (background?.sources ?? []).filter((s) => s.url !== background?.source_url)

  return (
    <div className={styles.page} data-testid="people-page">
      <Band person={person} />

      <div className={styles.body} data-testid="people-body">
        <section className={styles.articles} aria-label="Articles" data-testid="person-articles">
          <h2 className={styles.label}>{`Articles · ${articles.length}`}</h2>
          {articles.length === 0 ? (
            <p className={styles.empty}>No published articles reference this person yet.</p>
          ) : (
            articles.map((story) => <ArticleRow key={story.id} story={story} />)
          )}
        </section>

        <section className={styles.background} aria-label="Background" data-testid="person-background">
          <h2 className={styles.label}>Background</h2>
          {background?.text_en ? (
            <>
              <p className={styles.bgText}>{background.text_en}</p>
              {background.source_url ? (
                <p className={styles.bgSource}>
                  <SafeLink
                    url={background.source_url}
                    className={styles.bgLink}
                    withheldTitle="The source page for this intro is not a clickable web link."
                  >
                    {`Summarised from ${background.source_title?.trim() || 'the source page'}`}{' '}
                    <span aria-hidden="true">↗</span>
                  </SafeLink>
                </p>
              ) : (
                <p className={styles.bgSource}>Summarised by our pipeline; no source page recorded.</p>
              )}
              {extraSources.length > 0 ? (
                <ul className={styles.srcList} data-testid="person-bg-sources">
                  {extraSources.map((source) => (
                    <li key={source.url}>
                      <SafeLink url={source.url} className={styles.bgLink}>{source.title || source.url} <span aria-hidden="true">↗</span></SafeLink>
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          ) : (
            <p className={styles.empty} data-testid="person-bg-empty">
              No sourced background for this profile yet.
            </p>
          )}
        </section>

        <section className={styles.roles} aria-label="Roles" data-testid="person-roles">
          <h2 className={styles.label}>Roles</h2>
          {roles.length === 0 ? (
            <p className={styles.empty}>No roles recorded yet.</p>
          ) : (
            <ul className={styles.roleList}>
              {roles.map((role, i) => (
                <li key={`${role.role}-${i}`} className={styles.roleRow} data-testid={`person-role-${i}`}>
                  <span className={styles.roleName}>{[role.role, role.org].filter(Boolean).join(', ')}</span>
                  <span className={styles.roleWhen}>
                    {role.as_of ? `as of ${monthYear(role.as_of) ?? role.as_of}` : 'as-of date unknown'}
                    {role.source_url ? (
                      <>
                        {' · '}
                        <SafeLink
                          url={role.source_url}
                          className={styles.bgLink}
                          testId={`role-source-${i}`}
                        >
                          source <span aria-hidden="true">↗</span>
                        </SafeLink>
                      </>
                    ) : null}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  )
}
