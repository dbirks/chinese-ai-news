import { useEffect, useState } from 'react'
import { getHome } from '../api/client'
import type { HomeResponse, SectionKey } from '../api/types'
import { TopPick } from '../components/home/TopPick'
import { TrendingRail } from '../components/home/TrendingRail'
import { SectionColumn } from '../components/home/SectionColumn'
import { dateHHMM } from '../lib/time'
import styles from './HomePage.module.css'

type Result =
  | { attempt: number; status: 'ok'; home: HomeResponse }
  | { attempt: number; status: 'error' }

function LoadingHome() {
  return (
    <div className={styles.loading} data-testid="home-loading" aria-busy="true">
      <span className="visually-hidden">Loading the front page…</span>
      <div className={styles.loadTop}>
        <div className={styles.leadCol}>
          <div className={styles.bar} style={{ width: '38%' }} />
          <div className={`${styles.bar} ${styles.h1}`} />
          <div className={`${styles.bar} ${styles.h1}`} style={{ width: '72%' }} />
          <div className={styles.bar} style={{ width: '46%' }} />
        </div>
        <div className={styles.bulletCol}>
          <div className={styles.bar} style={{ width: '92%' }} />
          <div className={styles.bar} style={{ width: '84%' }} />
          <div className={styles.bar} style={{ width: '60%' }} />
        </div>
        <div className={styles.railCol}>
          <div className={`${styles.bar} ${styles.railHead}`} />
          {[0, 1, 2, 3, 4].map((row) => (
            <div className={styles.railRow} key={row}>
              <div className={styles.bar} style={{ width: '90%' }} />
              <div className={styles.bar} style={{ width: '45%' }} />
            </div>
          ))}
        </div>
      </div>
      <div className={styles.loadRow}>
        {[0, 1, 2, 3].map((col) => (
          <div className={styles.loadCol} key={col}>
            <div className={styles.bandBar} />
            <div className={styles.bar} />
            <div className={styles.bar} style={{ width: '80%' }} />
            <div className={styles.bar} />
            <div className={styles.bar} style={{ width: '65%' }} />
          </div>
        ))}
      </div>
    </div>
  )
}

/** Home page (design 10d): top pick with the trending rail beside it, then four section columns. */
export function HomePage() {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    let alive = true
    getHome()
      .then((home) => { if (alive) setResult({ attempt, status: 'ok', home }) })
      .catch(() => { if (alive) setResult({ attempt, status: 'error' }) })
    return () => { alive = false }
  }, [attempt])

  // loading is derived (also covers an in-flight retry), so no setState inside the effect.
  const settled = result !== null && result.attempt === attempt ? result : null

  if (!settled) return <LoadingHome />

  if (settled.status === 'error') {
    return (
      <div className={styles.error} data-testid="home-error">
        <p className={styles.errorText}>
          The front page couldn&apos;t load. The site may be updating — try again in a minute.
        </p>
        <button type="button" className={styles.retry} onClick={() => setAttempt((n) => n + 1)}>
          Retry
        </button>
      </div>
    )
  }

  const home = settled.home

  const sectionName = (key: SectionKey | null): string | null =>
    home.sections.find((s) => s.key === key)?.name ?? null

  return (
    <>
      {home.pipeline?.stale ? (
        <p className={styles.stale} role="status">
          Sources haven&apos;t been checked since {dateHHMM(home.pipeline.last_poll_at)}.
          Stories may be out of date.
        </p>
      ) : null}
      {home.top_pick ? (
        <TopPick
          story={home.top_pick}
          sectionName={sectionName(home.top_pick.section)}
          trends={home.trending}
        />
      ) : home.trending ? (
        <div className={styles.trendingAlone}>
          <TrendingRail trends={home.trending} />
        </div>
      ) : null}
      <div className={styles.sections}>
        {home.sections.map((section) => <SectionColumn key={section.key} section={section} />)}
      </div>
    </>
  )
}
