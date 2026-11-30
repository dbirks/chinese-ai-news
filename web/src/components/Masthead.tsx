import { useEffect, useState } from 'react'
import { Link, NavLink } from 'react-router'
import type { FeaturedWord } from '../api/types'
import { getFeaturedWord } from '../api/client'
import { WordOfDay } from './home/WordOfDay'
import styles from './Masthead.module.css'

const NAV = [
  { label: 'Top', to: '/' },
  { label: 'Latest', to: '/latest' },
  { label: 'Voices', to: '/voices' },
  { label: 'Trending', to: '/trending' },
  { label: 'Glossary', to: '/glossary' },
  { label: 'Saved', to: '/saved' },
]

/** Site masthead (design 10d): title, main nav, word of the day, search. */
export function Masthead() {
  const [word, setWord] = useState<FeaturedWord | null>(null)

  useEffect(() => {
    let alive = true
    getFeaturedWord()
      .then((w) => { if (alive) setWord(w) })
      .catch(() => { if (alive) setWord(null) })
    return () => { alive = false }
  }, [])

  return (
    <header className={styles.masthead} data-testid="masthead">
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
      <span className={styles.wordSlot}>
        {/* WordOfDay keeps this word on screen until the reader's local-day word arrives. */}
        <WordOfDay word={word} />
      </span>
      <Link to="/search" className={styles.search}>Search</Link>
    </header>
  )
}
