import { Outlet } from 'react-router'
import { Masthead } from './Masthead'
import { Footer } from './Footer'
import styles from './Layout.module.css'

/**
 * Public site frame (D-032 §1): the dark masthead is full-bleed — outside the centred 1280px shell, so the bar
 * spans the whole window and centres its own content — then the paper column, then the footer.
 */
export function Layout() {
  return (
    <>
      <a className={styles.skip} href="#main">Skip to content</a>
      <Masthead />
      <div className={styles.shell}>
        <main id="main" className={styles.main}>
          <Outlet />
        </main>
        <Footer />
      </div>
    </>
  )
}
