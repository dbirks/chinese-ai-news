import { Outlet } from 'react-router'
import { Masthead } from './Masthead'
import { Footer } from './Footer'
import styles from './Layout.module.css'
import { useScrollReset } from '../lib/useScrollReset'

/**
 * Public site frame (D-032 §1, D-033 §2): the dark masthead and the dark footer are full-bleed — page-level
 * siblings outside the centred 1280px paper shell — so both bars span the whole window and centre their own
 * content, while page content stays on the paper column between them.
 */
export function Layout() {
  useScrollReset()
  return (
    <>
      <a className={styles.skip} href="#main">Skip to content</a>
      <Masthead />
      <div className={styles.shell}>
        <main id="main" className={styles.main}>
          <Outlet />
        </main>
      </div>
      <Footer />
    </>
  )
}
