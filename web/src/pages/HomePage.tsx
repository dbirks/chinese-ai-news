import { useEffect, useRef, useState } from 'react'
import { getHome } from '../api/client'
import type { HomeResponse, SectionKey } from '../api/types'
import { TopPick } from '../components/home/TopPick'
import { TrendingRail } from '../components/home/TrendingRail'
import { WordOfDay } from '../components/home/WordOfDay'
import { useWordOfDay } from '../components/home/useWordOfDay'
import { SectionColumn } from '../components/home/SectionColumn'
import { SkeletonBar, useDelayedFlag } from '../components/skeleton'
import { dateHHMM } from '../lib/time'
import styles from './HomePage.module.css'

type Result =
  | { attempt: number; status: 'ok'; home: HomeResponse }
  | { attempt: number; status: 'error' }

const LEAD_BULLETS = [
  ['96%', '64%'],
  ['92%', '56%'],
  ['94%', '48%'],
]

const RAIL_ROWS = [
  ['92%', '56%'],
  ['88%'],
  ['84%'],
  ['90%', '48%'],
]

const COLUMN_STORIES = [
  ['94%', '72%'],
  ['90%', '58%'],
  ['96%', '66%'],
]

/** Skeleton for the home page: top pick + side column (word box + trends) + four section columns. */
function LoadingHome() {
  return (
    <div className={styles.loading} data-testid="home-loading" aria-busy="true">
      <span className="visually-hidden">Loading the front page…</span>
      <div className={styles.top}>
        <div className={styles.pick}>
          <div className={styles.skLead}>
            <SkeletonBar width={190} fontSize={12} lineHeight={1.3} className={styles.skLeadKicker} />
            <div className={styles.skLeadTitleWrap}>
              <SkeletonBar width="94%" fontSize={54} lineHeight={1.06} className={styles.skLeadTitle} />
              <SkeletonBar width="72%" fontSize={54} lineHeight={1.06} className={styles.skLeadTitle} />
            </div>
            <SkeletonBar width="36%" fontSize={13} lineHeight={1.4} />
            <div className={styles.points}>
              {LEAD_BULLETS.map((lines, i) => (
                <div className={styles.skBullet} key={i}>
                  <span aria-hidden="true" />
                  <div className={styles.skLines}>
                    {lines.map((w, j) => (
                      <SkeletonBar key={j} width={w} fontSize={16.5} lineHeight={1.45} className={styles.skBulletLine} />
                    ))}
                  </div>
                </div>
              ))}
            </div>
            <div className={styles.skLeadMore}>
              <SkeletonBar width={190} fontSize={14} lineHeight={1.3} />
            </div>
          </div>
        </div>

        <aside className={styles.side} aria-hidden="true">
          <div className={`${styles.skWordCompact} ${styles.wordCompact}`}>
            <SkeletonBar onDark width={72} fontSize={40} lineHeight={1} />
            <div className={styles.skWordRight}>
              <SkeletonBar onDark width="66%" fontSize={13.5} lineHeight={1.3} />
              <div className={styles.skLines}>
                <SkeletonBar onDark width="95%" fontSize={13.5} lineHeight={1.4} />
                <SkeletonBar onDark width="76%" fontSize={13.5} lineHeight={1.4} />
              </div>
            </div>
          </div>

          <div className={styles.railCol}>
            <div className={styles.skRailHead}>
              <SkeletonBar width={58} fontSize={12} lineHeight={1.3} />
              <SkeletonBar width={92} fontSize={12} lineHeight={1.3} />
            </div>
            {RAIL_ROWS.map((lines, row) => (
              <div className={styles.railRow} key={row}>
                <div className={styles.skLines}>
                  {lines.map((w, j) => (
                    <SkeletonBar key={j} width={w} fontSize={15} lineHeight={1.35} />
                  ))}
                </div>
                <SkeletonBar width="54%" fontSize={12.5} lineHeight={1.35} />
              </div>
            ))}
            <div className={styles.skRailMore}>
              <SkeletonBar width={78} fontSize={13.5} lineHeight={1.3} />
            </div>
          </div>

          <div className={`${styles.skWordTall} ${styles.wordTall}`}>
            <SkeletonBar onDark width={96} fontSize={48} lineHeight={1} />
            <SkeletonBar onDark width={84} fontSize={15} lineHeight={1.3} />
            <div className={styles.skLines}>
              <SkeletonBar onDark width="92%" fontSize={14.5} lineHeight={1.45} />
              <SkeletonBar onDark width="68%" fontSize={14.5} lineHeight={1.45} />
            </div>
            <div className={styles.skWordFoot}>
              <SkeletonBar onDark width={108} fontSize={13} lineHeight={1.3} />
            </div>
          </div>
        </aside>
      </div>

      <div className={styles.sections}>
        {[0, 1, 2, 3].map((col) => (
          <div className={styles.skSecCol} key={col}>
            <div className={styles.skBand}>
              <div className={styles.skBandLabel}>
                <SkeletonBar width={110} fontSize={15} lineHeight={1.3} className={styles.skSecLabelBar} />
              </div>
            </div>
            {COLUMN_STORIES.map((lines, row) => (
              <div className={styles.skStoryItem} key={row}>
                <div className={styles.skLines}>
                  {lines.map((w, j) => (
                    <SkeletonBar key={j} width={w} fontSize={18} lineHeight={1.25} className={styles.skStoryTitle} />
                  ))}
                </div>
                <SkeletonBar width="52%" fontSize={12.5} lineHeight={1.35} className={styles.skStoryMeta} />
              </div>
            ))}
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
  const showSkeleton = useDelayedFlag(settled === null, 150)

  // Hooks run before the loading/error returns: the slot keeps yesterday's word on screen while the
  // reader's local-day word loads, then the CSS picks which of the two boxes shows.
  const word = useWordOfDay(loaded?.featured_word ?? null)

  if (!settled) return showSkeleton ? <LoadingHome /> : null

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
