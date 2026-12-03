// /a/:id — the reading page (READ-01..03, PROV-02/03, VER-05, OPN-02/03, ADM-03/04, UX-04, D-033).
// A black header band (headline + the model's word-by-word Chinese title, "In short" on the right),
// then the translation down the left column with the author, the words and the provenance in a rail.
// The rail blocks and "More from" re-stack under the text on phones.
// Failure states are content too: 404, withdrawn (410) and network errors are all stated plainly,
// with a retry where retrying helps.
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError } from '../api/client'
import { getArticle } from '../api/articles'
import type { ArticleView } from '../api/types'
import { SECTION_NAMES } from '../api/feeds'
import { AnnotationCardProvider } from '../components/annotations/ContextCard'
import { ArticleHeader } from '../components/article/ArticleHeader'
import { CorrectionNotes, RelatedList } from '../components/article/RelatedList'
import { HowThisWasMade } from '../components/article/HowThisWasMade'
import { AuthorBox, WordsInArticle } from '../components/article/Rail'
import { QuoteHighlight } from '../components/article/QuoteHighlight'
import { ReadingView } from '../components/article/ReadingView'
import { SkeletonBar, useDelayedFlag } from '../components/skeleton'
import styles from './ArticlePage.module.css'

type Failure =
  | { status: 'gone'; reason: string }
  | { status: 'missing' }
  | { status: 'error' }

type Result =
  | { attempt: number; status: 'ok'; article: ArticleView }
  | { attempt: number; status: 'gone'; reason: string }
  | { attempt: number; status: 'missing' }
  | { attempt: number; status: 'error' }

function withdrawnReason(body: unknown): string {
  if (body && typeof body === 'object') {
    const reason = (body as { reason?: unknown }).reason
    if (typeof reason === 'string' && reason.trim()) return reason.trim()
  }
  return 'This article has been withdrawn.'
}

function classify(err: unknown): Failure {
  if (err instanceof ApiError && err.status === 410) {
    return { status: 'gone', reason: withdrawnReason(err.body) }
  }
  if (err instanceof ApiError && err.status === 404) return { status: 'missing' }
  return { status: 'error' }
}

const CLAIM_LINE_WIDTHS = [
  ['95%', '72%'],
  ['90%', '62%'],
  ['88%', '54%'],
]

const BODY_PARAGRAPHS = [
  ['98%', '95%', '92%', '64%'],
  ['96%', '98%', '70%'],
  ['95%', '97%', '94%', '52%'],
  ['97%', '91%', '60%'],
]

function LoadingArticle({ showBody }: { showBody: boolean }) {
  return (
    <div className={styles.loading} aria-busy="true">
      <span className="visually-hidden">Loading the article…</span>
      <div className={styles.bandSkeleton} data-testid="article-band-skeleton">
        <div className={styles.bandInnerSkeleton}>
          <div className={styles.headMainSkeleton}>
            <SkeletonBar onDark width={190} fontSize={12} lineHeight={1.3} className={styles.skKicker} />
            <div className={styles.skLines}>
              <SkeletonBar onDark width="92%" fontSize={46} lineHeight={1.06} className={styles.skTitle} />
              <SkeletonBar onDark width="64%" fontSize={46} lineHeight={1.06} className={styles.skTitle} />
            </div>
            <SkeletonBar onDark width="58%" fontSize={24} lineHeight={1.5} className={styles.skGloss} />
            <SkeletonBar onDark width="36%" fontSize={13} lineHeight={1.5} className={styles.skMeta} />
          </div>

          <div className={styles.inShortSkeleton}>
            <div className={styles.inShortLeftSkeleton}>
              <SkeletonBar onDark width={68} fontSize={11} lineHeight={1.3} />
              <div className={styles.skLines}>
                <SkeletonBar onDark width="94%" fontSize={19} lineHeight={1.45} className={styles.skThesis} />
                <SkeletonBar onDark width="72%" fontSize={19} lineHeight={1.45} className={styles.skThesis} />
              </div>
              <SkeletonBar onDark width={82} fontSize={12.5} lineHeight={1.5} className={styles.skFacts} />
            </div>

            <div className={styles.claimsSkeleton}>
              {CLAIM_LINE_WIDTHS.map((lines, i) => (
                <div className={styles.claimSkeleton} key={i}>
                  <span aria-hidden="true" />
                  <div className={styles.skLines}>
                    {lines.map((w, j) => (
                      <SkeletonBar onDark key={j} width={w} fontSize={15.5} lineHeight={1.5} className={styles.skClaim} />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {showBody ? (
        <div className={styles.grid} data-testid="article-loading">
          <div className={styles.mainCol}>
            <div className={styles.skPanel}>
              {BODY_PARAGRAPHS.map((lines, i) => (
                <div className={styles.skLines} key={i}>
                  {lines.map((w, j) => (
                    <SkeletonBar key={j} width={w} fontSize={19} lineHeight={1.68} className={styles.skBodyLine} />
                  ))}
                </div>
              ))}
            </div>
          </div>

          <aside className={styles.rail}>
            <div className={styles.readingControls}>
              <div className={styles.skReadingBlock}>
                <div className={styles.skReadingHead}>
                  <SkeletonBar width={62} fontSize={11} lineHeight={1.3} />
                </div>
                <div className={styles.skSwitchRow}>
                  <SkeletonBar width={118} fontSize={14.5} lineHeight={1.4} />
                </div>
                <div className={styles.skSwitchRow}>
                  <SkeletonBar width={48} fontSize={14.5} lineHeight={1.4} />
                </div>
              </div>
            </div>

            <div className={styles.railContent}>
              <div className={styles.skAuthorBox}>
                <SkeletonBar onDark width={120} fontSize={11} lineHeight={1.3} />
                <SkeletonBar onDark width="58%" fontSize={17} lineHeight={1.3} />
                <div className={styles.skLines}>
                  <SkeletonBar onDark width="94%" fontSize={14} lineHeight={1.5} />
                  <SkeletonBar onDark width="76%" fontSize={14} lineHeight={1.5} />
                </div>
                <SkeletonBar onDark width={68} fontSize={15.5} lineHeight={1.4} />
              </div>

              <div className={styles.skWords}>
                <SkeletonBar width={136} fontSize={11.5} lineHeight={1.3} />
                {[0, 1, 2].map((row) => (
                  <div className={styles.skWordRow} key={row}>
                    <SkeletonBar width={42} fontSize={20} lineHeight={1.2} />
                    <SkeletonBar width={row === 1 ? '68%' : '82%'} fontSize={13.5} lineHeight={1.4} />
                  </div>
                ))}
              </div>

              <div className={styles.skMade}>
                <SkeletonBar width={122} fontSize={11.5} lineHeight={1.3} />
                <div className={styles.skLines}>
                  <SkeletonBar width="92%" fontSize={13.5} lineHeight={1.5} />
                  <SkeletonBar width="64%" fontSize={13.5} lineHeight={1.5} />
                </div>
              </div>
            </div>
          </aside>

          <div className={styles.moreCol}>
            <div className={styles.skRelated}>
              <SkeletonBar width={148} fontSize={11.5} lineHeight={1.3} />
              {[0, 1].map((row) => (
                <div className={styles.skRelatedRow} key={row}>
                  <SkeletonBar width={row === 0 ? '84%' : '72%'} fontSize={22} lineHeight={1.3} className={styles.skRelatedTitle} />
                  <SkeletonBar width="40%" fontSize={12.5} lineHeight={1.4} />
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}

/** The article page. Data states first, then the band, the column and the rail. */
export function ArticlePage() {
  const { id = '' } = useParams()
  const [controlsTarget, setControlsTarget] = useState<HTMLDivElement | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    let alive = true
    getArticle(id)
      .then((article) => {
        if (alive) setResult({ attempt, status: 'ok', article })
      })
      .catch((err: unknown) => {
        if (!alive) return
        const settled = classify(err)
        setResult({ ...settled, attempt } as Result)
      })
    return () => {
      alive = false
    }
  }, [id, attempt])

  // loading is derived (it also covers an in-flight retry), so no setState inside the effect.
  const settled = result !== null && result.attempt === attempt ? result : null
  const showBody = useDelayedFlag(settled === null, 150)

  if (!settled) return <LoadingArticle showBody={showBody} />

  if (settled.status === 'gone') {
    return (
      <div className={styles.state} data-testid="article-gone" role="status">
        <h1 className={styles.stateTitle}>This article has been withdrawn.</h1>
        {settled.reason && settled.reason !== 'This article has been withdrawn.' ? (
          <p className={styles.stateBody}>{settled.reason}</p>
        ) : null}
        <p className={styles.stateNote}>
          We no longer show its text or summary. <Link to="/latest">Go to the latest stories</Link>
        </p>
      </div>
    )
  }

  if (settled.status === 'missing') {
    return (
      <div className={styles.state} data-testid="article-missing">
        <h1 className={styles.stateTitle}>We couldn&apos;t find that article.</h1>
        <p className={styles.stateBody}>
          It may have been unpublished, or the link may be mistyped.{' '}
          <Link to="/latest">Browse the latest stories</Link> or{' '}
          <Link to="/search">search the archive</Link>.
        </p>
      </div>
    )
  }

  if (settled.status === 'error') {
    return (
      <div className={styles.state} data-testid="article-error" role="alert">
        <h1 className={styles.stateTitle}>This page couldn&apos;t load.</h1>
        <p className={styles.stateBody}>The site may be updating. Try again in a minute.</p>
        <button
          type="button"
          className={styles.retry}
          data-testid="article-retry"
          onClick={() => {
            setResult(null)
            setAttempt((n) => n + 1)
          }}
        >
          Retry
        </button>
      </div>
    )
  }

  const article = settled.article
  const segments = article.reading?.segments ?? []
  const sectionName = article.section ? SECTION_NAMES[article.section] ?? article.section : null

  return (
    <AnnotationCardProvider>
      <div className={styles.page} data-testid="article-page">
        <ArticleHeader article={article} />

        <div className={styles.grid} data-testid="article-grid">
          <div className={styles.mainCol}>
            <CorrectionNotes corrections={article.corrections ?? []} />
            {segments.length > 0 ? (
              <ReadingView
                segments={segments}
                annotations={article.annotations ?? []}
                articleId={article.id}
                controlsTarget={controlsTarget}
              />
            ) : (
              <p className={styles.noText} data-testid="reading-none">
                The source does not let us publish the text of this piece — all we can show is the
                title and the link to the original.
              </p>
            )}
            {/* Mounted once the article is on screen: it looks for a quote the Voices card handed
                over, pulses it, and clears the hand-off either way. `ready` is the article-has-text
                signal — with no reading column there is nothing to pulse. */}
            <QuoteHighlight ready={segments.length > 0} />
          </div>

          <aside className={styles.rail} data-testid="article-rail">
            <div className={styles.readingControls} ref={setControlsTarget} />
            <div className={styles.railContent}>
            <AuthorBox article={article} />
            <WordsInArticle annotations={article.annotations ?? []} articleId={article.id} />
            <HowThisWasMade provenance={article.provenance} originalUrl={article.original_url} />
            </div>
          </aside>

          <div className={styles.moreCol}>
            <RelatedList items={article.related ?? []} section={sectionName} />
          </div>
        </div>
      </div>
    </AnnotationCardProvider>
  )
}
