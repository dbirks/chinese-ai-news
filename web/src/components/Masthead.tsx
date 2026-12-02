import { Link, useLocation } from 'react-router'
import { InlineSearch } from './search/InlineSearch'
import styles from './Masthead.module.css'

type NavItem = { label: string; to: string; match: (path: string) => boolean }

/**
 * Main nav (D-033 §1, six tabs since the trends page got its link; D-036 §2.1 orders Trends before Voices):
 * "Top" covers the home landing and the ranked /top page, "Glossary" covers the index and every entry, "Trends"
 * is the /trending page; nothing is active on article / people / sources / search.
 */
const NAV: NavItem[] = [
  { label: 'Top', to: '/', match: (p) => p === '/' || p === '/top' },
  { label: 'Latest', to: '/latest', match: (p) => p === '/latest' },
  { label: 'Trends', to: '/trending', match: (p) => p === '/trending' },
  { label: 'Voices', to: '/voices', match: (p) => p === '/voices' },
  { label: 'Glossary', to: '/glossary', match: (p) => p === '/glossary' || p.startsWith('/glossary/') },
  { label: 'Saved', to: '/saved', match: (p) => p === '/saved' },
]

/** Normalise the current path: drop a trailing slash (except root) so /latest/ matches /latest. */
function currentPath(pathname: string): string {
  return pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname
}

/**
 * Site masthead (D-032 bar, D-033 five-tab nav): dark full-bleed sticky bar with title, main nav and inline
 * search, plus the 3px section stripe underneath. The word of the day lives on the home page, not here.
 */
export function Masthead() {
  const path = currentPath(useLocation().pathname)
  return (
    <header className={styles.masthead} data-testid="masthead">
      <div className={styles.bar}>
        <Link to="/" className={styles.title}>Chinese AI News</Link>
        <nav aria-label="Main" className={styles.nav} data-testid="nav">
          {NAV.map((item) => {
            const active = item.match(path)
            return (
              <Link
                key={item.to}
                to={item.to}
                aria-current={active ? 'page' : undefined}
                className={active ? styles.active : ''}
              >
                {item.label}
              </Link>
            )
          })}
        </nav>
        <span className={styles.spacer} aria-hidden="true" />
        <div className={styles.searchSlot}>
          <InlineSearch />
        </div>
      </div>
      <div className={styles.stripe} aria-hidden="true" data-testid="masthead-stripe" />
    </header>
  )
}
