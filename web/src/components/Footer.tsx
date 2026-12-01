import { Link } from 'react-router'
import styles from './Footer.module.css'

/**
 * Site footer (D-033 §2): dark full-bleed bar. Left — wordmark and the Sources / About links; right — the honest
 * note (machine-generated disclaimer + the KingHwa OldSong credit and licence). There is no /about route yet
 * (routes.tsx), so About points at the About anchor on /sources.
 */
export function Footer() {
  return (
    <footer className={styles.footer} data-testid="site-footer">
      <div className={styles.inner}>
        <Link to="/" className={styles.brand}>Chinese AI News</Link>
        <span className={styles.links}>
          <Link to="/sources">Sources</Link>
          <Link to="/sources#about">About</Link>
        </span>
        <span className={styles.spacer} aria-hidden="true" />
        <div className={styles.notes}>
          <p className={styles.note}>
            Summaries and translations are machine-generated and reviewed by a second model.
            Translation review is not fact-checking.
          </p>
          <p className={styles.note}>
            Chinese is set in KingHwa OldSong (<span lang="zh-Hant">京華老宋体</span>) by TerryWang,
            used under the author&apos;s{' '}
            <a href="/fonts/LICENSE-KingHwaOldSong.txt">free-use licence</a>.
          </p>
        </div>
      </div>
    </footer>
  )
}
