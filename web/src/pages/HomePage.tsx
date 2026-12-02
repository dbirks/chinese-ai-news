import { useEffect, useRef, useState } from 'react'
import { getHome } from '../api/client'
import type { HomeResponse, SectionKey } from '../api/types'
import { TopPick } from '../components/home/TopPick'
import { TrendingRail } from '../components/home/TrendingRail'
import { WordOfDay } from '../components/home/WordOfDay'
import { useWordOfDay } from '../components/home/useWordOfDay'
import { SectionColumn } from '../components/home/SectionColumn'
import { dateHHMM } from '../lib/time'
import styles from './HomePage.module.css'

type Result =
  | { attempt: number; status: 'ok'; home: HomeResponse }
  | { attempt: number; status: 'error' }

/** Skeleton for the new top: a wide lead column and the 340px side column (word box + rail). */
function LoadingHome() {
  return (
    <div className={styles.loading} data-testid="home-loading" aria-busy="true">
      <span className="visually-hidden">Loading the front page…</span>
      <div className={styles.loadTop}>
        <div className={styles.leadCol}>
          <div className={styles.bar} style={{ width: '22%' }} />
          <div className={`${styles.bar} ${styles.h1}`} />
          <div className={`${styles.bar} ${styles.h1}`} style={{ width: '72%' }} />
          <div className={styles.bar} style={{ width: '34%' }} />
          <div className={styles.points}>
            <div className={styles.bar} style={{ width: '92%' }} />
            <div className={styles.bar} style={{ width: '84%' }} />
            <div className={styles.bar} style={{ width: '60%' }} />
          </div>
        </div>
        <div className={styles.sideCol}>
          <div className={styles.wordBox}>
            <div className={styles.bar} style={{ width: '40%' }} />
            <div className={styles.bar} style={{ width: '88%' }} />
          </div>
          <div className={styles.railCol}>
            <div className={`${styles.bar} ${styles.railHead}`} />
            {[0, 1, 2, 3].map((row) => (
              <div className={styles.railRow} key={row}>
                <div className={styles.bar} style={{ width: '90%' }} />
                <div className={styles.bar} style={{ width: '45%' }} />
              </div>
            ))}
          </div>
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

/**
 * Home page (D-032 §3–4, D-033 home): the top pick beside a 340px side column that holds the word of
 * the day (compact box above the trends on desktop and tablet, tall box below them on phones), then
 * four section columns. With no top pick the side column still fills the row. The lead column is wrapped
 * in a plain div (`styles.pick`) that only serves as the measuring anchor for the trends rail: the rail
 * shows as many collapsed rows as fit above the bottom of that box (D-034).
 */
export function HomePage() {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result | null>(null)
  const pickRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    let alive = true
    getHome()
      .then((home) => { if (alive) setResult({ attempt, status: 'ok', home }) })
      .catch(() => { if (alive) setResult({ attempt, status: 'error' }) })
    return () => { alive = false }
  }, [attempt])

  // loading is derived (also covers an in-flight retry), so no setState inside the effect.
  const settled = result !== null && result.attempt === attempt ? result : null
  const loaded = settled?.status === 'ok' ? settled.home : null

  // Hooks run before the loading/error returns: the slot keeps yesterday's word on screen while the
  // reader's local-day word loads, then the CSS picks which of the two boxes shows.
  const word = useWordOfDay(loaded?.featured_word ?? null)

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
      <div
        className={`${styles.top} ${home.top_pick ? '' : styles.topSolo}`}
        data-testid="home-top"
      >
        {home.top_pick ? (
          <div className={styles.pick} ref={pickRef}>
            <TopPick story={home.top_pick} sectionName={sectionName(home.top_pick.section)} />
          </div>
        ) : null}
        <aside className={styles.side} aria-label="Word of the day and trends">
          <WordOfDay word={word} variant="compact" className={styles.wordCompact} />
          {home.trending ? <TrendingRail trends={home.trending} boundRef={home.top_pick ? pickRef : undefined} /> : null}
          <WordOfDay word={word} variant="tall" className={styles.wordTall} />
        </aside>
      </div>
      <div className={styles.sections}>
        {home.sections.map((section) => <SectionColumn key={section.key} section={section} />)}
      </div>
    </>
  )
}
