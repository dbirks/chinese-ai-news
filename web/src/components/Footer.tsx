import { Link } from 'react-router'
import styles from './Footer.module.css'

/**
 * Site footer (D-034 owner polish): one slim dark row at every width — the wordmark on the left and
 * the Sources and Feeds links inline to its right. There is no About page and no font notice here; both the
 * machine-generated disclaimer and the KingHwa OldSong credit now live in the Notices section on
 * /sources, so the bar stays one line on a phone as well as on a desktop.
 */
export function Footer() {
  return (
    <footer className={styles.footer} data-testid="site-footer">
      <div className={styles.inner}>
        <Link to="/" className={styles.brand}>Chinese AI News</Link>
        {/* Underlined: two links side by side on a dark block is exactly where axe's
            link-in-text-block wants more than colour to mark the link. */}
        <Link to="/sources" className={styles.link}>Sources</Link>
        <Link to="/feeds" className={styles.link}>Feeds</Link>
      </div>
    </footer>
  )
}
