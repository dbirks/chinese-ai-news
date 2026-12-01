import { Link, NavLink } from 'react-router'
import { InlineSearch } from './search/InlineSearch'
import styles from './Masthead.module.css'

const NAV = [
  { label: 'Top', to: '/' },
  { label: 'Latest', to: '/latest' },
  { label: 'Voices', to: '/voices' },
  { label: 'Trending', to: '/trending' },
  { label: 'Glossary', to: '/glossary' },
  { label: 'Saved', to: '/saved' },
]

/**
 * Site masthead (D-032 handoff §1): dark full-bleed bar with title, main nav and inline search, plus the 3px
 * section stripe underneath. The word of the day no longer lives here (it is a home-page box now).
 */
export function Masthead() {
  return (
    <header className={styles.masthead} data-testid="masthead">
      <div className={styles.bar}>
        <Link to="/" className={styles.title}>Chinese AI News</Link>
        <nav aria-label="Main" className={styles.nav} data-testid="nav">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end
              className={({ isActive }) => (isActive ? styles.active : '')}
            >
              {item.label}
            </NavLink>
          ))}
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
