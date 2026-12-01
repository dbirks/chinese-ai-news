import type { ReactNode } from 'react'
import styles from './PageBand.module.css'

/**
 * Black page-title band under the masthead (D-033, prototype "Page headers become black bands"): title, optional
 * one-line description, optional right-hand slot (counts, view switches, a search field, the word of the day).
 * `children` render inside the band below the title row when a page needs more (e.g. the glossary search).
 */
export function PageBand({
  title,
  sub,
  aside,
  children,
  testId = 'page-band',
}: {
  title: ReactNode
  sub?: ReactNode
  aside?: ReactNode
  children?: ReactNode
  testId?: string
}) {
  return (
    <div className={styles.band} data-testid={testId}>
      <div className={styles.inner}>
        <div className={styles.text}>
          <h1 className={styles.title}>{title}</h1>
          {sub ? <p className={styles.sub}>{sub}</p> : null}
          {children}
        </div>
        {aside ? <div className={styles.aside}>{aside}</div> : null}
      </div>
    </div>
  )
}
