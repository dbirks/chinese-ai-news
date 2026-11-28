import { Outlet } from 'react-router'
import { Masthead } from './Masthead'
import { Footer } from './Footer'
import styles from './Layout.module.css'

/** Public site frame: masthead, page content, footer, on a centred 1280px paper column. */
export function Layout() {
  return (
    <div className={styles.shell}>
      <a className={styles.skip} href="#main">Skip to content</a>
      <Masthead />
      <main id="main" className={styles.main}>
        <Outlet />
      </main>
      <Footer />
    </div>
  )
}
