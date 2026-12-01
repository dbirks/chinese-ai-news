import { Link } from 'react-router'
import styles from './Footer.module.css'

/** Site footer: what the machine-generated content is, and where it comes from. */
export function Footer() {
  return (
    <footer className={styles.footer}>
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
        <p className={styles.links}>
          <Link to="/sources">Sources</Link>
        </p>
      </div>
    </footer>
  )
}
