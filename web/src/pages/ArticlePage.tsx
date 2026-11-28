// /a/:id — the reading page (READ-01..03, PROV-02/03, VER-05, OPN-02/03, ADM-03, UX-04).
// One paper column for reading, a right rail for provenance at ≥1100px, provenance collapsed
// at the end and reader toggles in a sticky bar below it. Failure states are content too:
// 404, withdrawn (410) and network errors are all stated plainly, with a retry where retrying helps.
import { useEffect, useState, useSyncExternalStore } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError } from '../api/client'
import { getArticle } from '../api/articles'
import type { ArticleView } from '../api/types'
import { AnnotationCardProvider } from '../components/annotations/ContextCard'
import { ReadingToggles } from '../components/annotations/ReadingToggles'
import { ArticleHeader } from '../components/article/ArticleHeader'
import { Tldr } from '../components/article/Tldr'
import { ReadingView } from '../components/article/ReadingView'
import { ProvenancePanel } from '../components/article/ProvenancePanel'
import { CorrectionForm } from '../components/article/CorrectionForm'
import { CorrectionNotes, RelatedList } from '../components/article/RelatedList'
import styles from './ArticlePage.module.css'

type Failure =
  | { status: 'gone'; reason: string }
  | { status: 'missing' }
  | { status: 'error' }

const WIDE_QUERY = '(min-width: 1100px)'

type Result =
  | { attempt: number; status: 'ok'; article: ArticleView }
  | { attempt: number; status: 'gone'; reason: string }
  | { attempt: number; status: 'missing' }
  | { attempt: number; status: 'error' }

function subscribeWide(fn: () => void): () => void {
  if (typeof window.matchMedia !== 'function') return () => {}
  const mq = window.matchMedia(WIDE_QUERY)
  mq.addEventListener('change', fn)
  return () => mq.removeEventListener('change', fn)
}

function readWide(): boolean {
  if (typeof window.matchMedia !== 'function') return window.innerWidth >= 1100
  return window.matchMedia(WIDE_QUERY).matches
}

/** ≥1100px: provenance + toggles move to the sticky right rail instead of the end of the column. */
function useWide(): boolean {
  return useSyncExternalStore(subscribeWide, readWide, () => false)
}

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
      <div className={styles.headSkeleton}>
        <div className={styles.bar} style={{ width: '28%' }} />
        <div className={`${styles.bar} ${styles.barTitle}`} />
        <div className={`${styles.bar} ${styles.barTitle}`} style={{ width: '70%' }} />
        <div className={styles.bar} style={{ width: '46%' }} />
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

/** The article page. Data states first, then the reading column itself. */
export function ArticlePage() {
  const { id = '' } = useParams()
  const wide = useWide()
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
          We no longer show its text or summary.{' '}
          <Link to="/latest">Go to the latest stories</Link>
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
  const provenance = (
    <ProvenancePanel provenance={article.provenance} />
  )

  return (
    <AnnotationCardProvider>
      <div className={styles.page} data-testid="article-page" data-wide={wide ? 'true' : 'false'}>
        <div className={styles.column}>
          <ArticleHeader article={article} />
          <CorrectionNotes corrections={article.corrections ?? []} />
          <Tldr tldr={article.tldr} annotations={article.annotations ?? []} articleId={article.id} />
          {segments.length > 0 ? (
            <>
              {wide ? null : (
                <div className={styles.togglesBar} data-testid="toggles-bar">
                  <ReadingToggles />
                </div>
              )}
              <ReadingView
                segments={segments}
                annotations={article.annotations ?? []}
                articleId={article.id}
              />
            </>
          ) : null}
          <CorrectionForm articleId={article.id} segments={segments} />
          <RelatedList items={article.related ?? []} />
        </div>

        {wide ? (
          <aside className={styles.rail} aria-label="Translation provenance and reading options">
            <div className={styles.railInner}>
              <ReadingToggles />
              {provenance}
            </div>
          </aside>
        ) : (
          <details className={styles.provFold} data-testid="provenance-fold">
            <summary className={styles.provFoldSummary}>Translation and review details</summary>
            {provenance}
          </details>
        )}
      </div>
    </AnnotationCardProvider>
  )
}
