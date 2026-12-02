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

function LoadingArticle() {
  return (
    <div className={styles.loading} data-testid="article-loading" aria-busy="true">
      <span className="visually-hidden">Loading the article…</span>
      <div className={styles.bandSkeleton}>
        <div className={styles.bar} style={{ width: '22%' }} />
        <div className={`${styles.bar} ${styles.barTitle}`} />
        <div className={`${styles.bar} ${styles.barTitle}`} style={{ width: '70%' }} />
        <div className={styles.bar} style={{ width: '34%' }} />
      </div>
      <div className={styles.bodySkeleton}>
        <div className={styles.bar} style={{ width: '92%' }} />
        <div className={styles.bar} style={{ width: '88%' }} />
        <div className={styles.bar} style={{ width: '64%' }} />
        <div className={styles.bar} style={{ width: '90%' }} />
        <div className={styles.bar} style={{ width: '58%' }} />
      </div>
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

  if (!settled) return <LoadingArticle />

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
                The source does not let us publish the text of this piece — what is here is the
                summary and the link.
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
