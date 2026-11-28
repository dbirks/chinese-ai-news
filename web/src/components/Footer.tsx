import { useState } from 'react'
import { Link } from 'react-router'
import { getTypePair, setTypePair, type TypePair } from '../lib/typePair'
import styles from './Footer.module.css'

/** Site footer: what the machine-generated content is, sources, and the font-pair toggle. */
export function Footer() {
  const [pair, setPair] = useState<TypePair>(getTypePair())

  function choose(next: TypePair) {
    setTypePair(next)
    setPair(next)
  }

  return (
    <footer className={styles.footer}>
      <div className={styles.notes}>
        <p className={styles.note}>
          Summaries and translations are machine-generated and reviewed by a second model.
          Translation review is not fact-checking.
        </p>
        <p className={styles.links}>
          <Link to="/sources">Sources</Link>
        </p>
      </div>
      <div className={styles.typeBox}>
        <span className={styles.typeLabel}>Type</span>
        <div className={styles.toggle} role="group" aria-label="Font pair">
          <button
            type="button"
            className={pair === 'a' ? styles.pressed : undefined}
            aria-pressed={pair === 'a'}
            onClick={() => choose('a')}
            data-testid="type-toggle-a"
          >
            A · Source Serif / Plex
          </button>
          <button
            type="button"
            className={pair === 'b' ? styles.pressed : undefined}
            aria-pressed={pair === 'b'}
            onClick={() => choose('b')}
            data-testid="type-toggle-b"
          >
            B · Literata / Public Sans
          </button>
        </div>
      </div>
    </footer>
  )
}
