// TL;DR block (READ-01.3, SUM-01..03, OPN-02/03, UX-01): clearly generated, clearly attributed.
// Opinion claims keep the model's own attribution wording ("The author argues…") — we never
// restate an argument as settled fact, and we show who is speaking when the record says so.
import type { Annotation, ArticleView } from '../../api/types'
import { useReadingPrefs } from '../../lib/prefs'
import { AnnotatedText } from '../annotations/AnnotatedText'
import styles from './article.module.css'

type Tldr = NonNullable<ArticleView['tldr']>
type Claim = Tldr['claims'][number]

/** Per-claim labels (OPN-03): only claim kinds that are somebody's view get tagged. */
const CLAIM_TAGS: Record<string, string> = {
  author_claim: 'author’s claim',
  attributed_opinion: 'attributed opinion',
  research_claim: 'claimed finding',
  announcement: 'announcement',
}

/** Input-scope notes (SUM-02): what the summariser was actually given. */
export function scopeNote(inputScope: string | null | undefined): string | null {
  switch (inputScope) {
    case 'feed_excerpt':
      return 'Summarized from the feed excerpt only — the full text was not available to the summariser.'
    case 'partial_text':
      return 'Summarized from part of the article text, not the whole piece.'
    case 'title_only':
      return 'Only the title and link were available — this is limited metadata, not a summary.'
    default:
      return null
  }
}

export interface TldrProps {
  tldr: Tldr | null
  annotations: Annotation[]
  articleId: string
}

export function Tldr({ tldr, annotations, articleId }: TldrProps) {
  const prefs = useReadingPrefs()

  return (
    <section className={styles.tldr} data-testid="tldr" aria-labelledby="tldr-heading">
      <h2 className={styles.blockHeading} id="tldr-heading">
        TL;DR
      </h2>
      <p className={styles.blockLabel}>Generated summary — not a translation</p>

      {!tldr ? (
        <p className={styles.muted} data-testid="tldr-empty">
          No summary yet — only the title and link are available.
        </p>
      ) : (
        <>
          {scopeNote(tldr.input_scope) ? (
            <p className={styles.scopeNote} data-testid="tldr-scope">
              {scopeNote(tldr.input_scope)}
            </p>
          ) : null}

          {tldr.thesis ? (
            <p className={styles.thesis}>
              <span className={styles.thesisLabel}>The argument</span>
              <span className={styles.thesisText}>{tldr.thesis}</span>
            </p>
          ) : null}

          <ul className={styles.claims}>
            {tldr.claims.map((claim, index) => (
              <ClaimBullet
                claim={claim}
                index={index}
                key={claim.segment_ids[0] ?? `claim-${index}`}
                annotations={annotations}
                articleId={articleId}
                learning={prefs.learning}
              />
            ))}
          </ul>

          {tldr.caveats.length > 0 ? (
            <div className={styles.caveats}>
              <p className={styles.caveatsHeading}>Caveats the author gives</p>
              <ul className={styles.caveatList}>
                {tldr.caveats.map((caveat, index) => (
                  <li key={index} data-testid="tldr-caveat">
                    {caveat}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      )}
    </section>
  )
}

/**
 * Summary-layer annotations target the claim they sit on (SUM-02 keys them by the claim's own
 * segment_ids); the reader renders each claim as segment `c{i}`, so we re-key them here. Spans
 * that no longer match the claim text are dropped downstream by splitByAnnotations (ANN-02).
 */
export function summaryAnnotations(annotations: Annotation[], claim: Claim, index: number): Annotation[] {
  const target = `c${index}`
  const ids = new Set(claim.segment_ids ?? [])
  return annotations
    .filter((ann) => ann.layer === 'summary')
    .map((ann) => (ids.has(ann.segment_id) ? { ...ann, segment_id: target } : ann))
}

function ClaimBullet({
  claim,
  index,
  annotations,
  articleId,
  learning,
}: {
  claim: Claim
  index: number
  annotations: Annotation[]
  articleId: string
  learning: boolean
}) {
  const tag = CLAIM_TAGS[claim.claim_type] ?? null
  const evidence = claim.segment_ids.length > 0 ? claim.segment_ids.map(paragraphNumber).join(', ') : null
  return (
    <li className={styles.claim} data-testid={`tldr-claim-${index}`}>
      <span className={styles.dot} aria-hidden="true">
        •
      </span>
      <span className={styles.claimBody}>
        {claim.speaker ? (
          <span className={styles.speaker} data-testid={`tldr-speaker-${index}`}>
            {claim.speaker}
          </span>
        ) : null}
        <AnnotatedText
          text={claim.text}
          annotations={summaryAnnotations(annotations, claim, index)}
          layer="summary"
          learning={learning}
          lang="en"
          segmentId={`c${index}`}
          articleId={articleId}
          pinyin={false}
        />
        {tag || evidence ? (
          <span className={styles.claimMeta}>
            {tag ? (
              <>
                <span className={styles.claimTag}>{tag}</span>
                {evidence ? <span className="visually-hidden">{' — see source paragraphs ' + evidence}</span> : null}
              </>
            ) : null}
            {evidence ? (
              <span
                className={styles.evidence}
                title={`Source segments this claim is drawn from: ${evidence}`}
              >
                <span className="visually-hidden">{'Source segments this claim is drawn from: '}</span>
                {claim.segment_ids.map((id) => `¶${paragraphNumber(id)}`).join(' ')}
              </span>
            ) : null}
          </span>
        ) : null}
      </span>
    </li>
  )
}

/** Readers see paragraph numbers ("rev_x:s3" or "s3" → "3"), never internal revision ids. */
function paragraphNumber(id: string): string {
  const m = /(?:^|:)s(\d+)$/.exec(id)
  return m ? m[1] : id
}
