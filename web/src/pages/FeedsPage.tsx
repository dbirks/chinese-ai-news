import { PageBand } from '../components/PageBand'
import styles from './FeedsPage.module.css'

// /feeds: the public Atom/RSS feeds served by the API (server/src/cain/api/syndication.py, docs/FEEDS.md).
// The list mirrors the server's routes and SECTION_NAMES; the same URLs are autodiscoverable from index.html.

export interface FeedRow {
  key: string
  name: string
  blurb: string
  atom: string
  rss: string
  /** CSS custom property for the section colour stripe; absent for the all-stories feed */
  colour?: string
}

export const FEEDS: FeedRow[] = [
  { key: 'all', name: 'All stories', blurb: 'Every newly published story, newest first.', atom: '/feed.xml', rss: '/rss.xml' },
  { key: 'models_research', name: 'Models & Research', blurb: 'Model releases, papers and lab news.',
    atom: '/feeds/models_research.xml', rss: '/feeds/models_research.rss', colour: 'var(--sec-models_research)' },
  { key: 'voices', name: 'Voices', blurb: 'Essays and posts from independent Chinese AI writers.',
    atom: '/feeds/voices.xml', rss: '/feeds/voices.rss', colour: 'var(--sec-voices)' },
  { key: 'open_source', name: 'Open Source & Engineering', blurb: 'Open models, tools and engineering write-ups.',
    atom: '/feeds/open_source.xml', rss: '/feeds/open_source.rss', colour: 'var(--sec-open_source)' },
  { key: 'industry_society', name: 'Industry & Society', blurb: 'Companies, policy, money and the wider world.',
    atom: '/feeds/industry_society.xml', rss: '/feeds/industry_society.rss', colour: 'var(--sec-industry_society)' },
]

function origin(): string {
  return typeof window !== 'undefined' ? window.location.origin : ''
}

export function FeedsPage() {
  const base = origin()
  return (
    <main className={styles.page} data-testid="feeds-page">
      <PageBand title="Feeds" sub="Follow Chinese AI News in any feed reader. Paste a link below into your reader." />
      <div className={styles.body}>
        <ul className={styles.list}>
          {FEEDS.map((f) => (
            <li key={f.key} className={styles.row} data-testid={`feed-${f.key}`}
                style={f.colour ? { borderTopColor: f.colour } : undefined}>
              <div className={styles.text}>
                <h2 className={styles.name}>{f.name}</h2>
                <p className={styles.blurb}>{f.blurb}</p>
              </div>
              <div className={styles.links}>
                <a className={styles.link} href={f.atom} type="application/atom+xml">Atom</a>
                <a className={styles.link} href={f.rss} type="application/rss+xml">RSS</a>
                <code className={styles.url}>{base}{f.atom}</code>
              </div>
            </li>
          ))}
        </ul>
        <p className={styles.note}>
          Each entry carries the story&apos;s headline, its key points and a credit to the original publisher, and
          links to the full translation here and to the original. Feeds hold the latest 50 stories and update as
          stories are published.
        </p>
      </div>
    </main>
  )
}
