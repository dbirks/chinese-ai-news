// "In short" (D-033/D-034; READ-01.3, SUM-01..03, OPN-03, UX-01): the generated TL;DR claims in the
// right column of the black header band, red square bullets. Opinion claims keep the record's own
// speaker ("The author argues…") — we never restate an argument as settled fact, and the input-scope
// note stays visible: what the summariser was actually given. The summary's own `caveats` are not
// shown (D-034): they read as boilerplate, and the record states one only when the author's own
// limitation changes how a claim reads — which is the claim's business, not a footnote.
import type { Annotation, ArticleView } from '../../api/types'
import { useReadingPrefs } from '../../lib/prefs'
import { AnnotatedText } from '../annotations/AnnotatedText'
import styles from './article.module.css'

type TldrData = NonNullable<ArticleView['tldr']>
type Claim = TldrData['claims'][number]

/** Input-scope notes (SUM-02): what the summariser was actually given. */
/** Summaries are English-only (owner, 2026-11-30): a speaker label still in Chinese is left out; the claim text names them. */
const HAS_CJK = /[\u3400-\u9fff\uf900-\ufaff]/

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
  tldr: TldrData | null
  annotations: Annotation[]
  articleId: string
  facts?: string
}

export function Tldr({ tldr, annotations, articleId, facts }: TldrProps) {
  const prefs = useReadingPrefs()

  const speakers = tldr?.claims.map((claim) => claim.speaker?.trim()) ?? []
  const sharedSpeaker = speakers.length > 0 && speakers[0] && !HAS_CJK.test(speakers[0]) && speakers.every((speaker) => speaker === speakers[0]) ? speakers[0] : null

  return (
    <section className={styles.inShort} data-testid="tldr" aria-labelledby="tldr-heading">
      <div className={styles.inShortLeft}>
      <h2 className={styles.inShortLabel} id="tldr-heading">
        In short
      </h2>

      {!tldr ? (
        <p className={styles.inShortEmpty} data-testid="tldr-empty">
          No summary yet — only the title and link are available.
        </p>
      ) : (
        <>
          {tldr.thesis ? (
            <p className={styles.thesis} data-testid="tldr-thesis">
              {tldr.thesis}
            </p>
          ) : null}

          {scopeNote(tldr.input_scope) ? (
            <p className={styles.scopeNote} data-testid="tldr-scope">
              {scopeNote(tldr.input_scope)}
            </p>
          ) : null}

          {sharedSpeaker ? <p className={styles.sharedSpeaker}>According to {sharedSpeaker}</p> : null}
        </>
      )}
      {facts ? <p className={styles.facts} data-testid="reading-facts">{facts}</p> : null}
      </div>
      {tldr && tldr.claims.length > 0 ? (
            <ul className={styles.claims}>
              {tldr.claims.map((claim, index) => (
                <ClaimBullet
                  claim={claim}
                  index={index}
                  key={`claim-${index}`}
                  annotations={annotations}
                  articleId={articleId}
                  learning={prefs.learning}
                  hideSpeaker={Boolean(sharedSpeaker)}
                />
              ))}
            </ul>
          ) : null}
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
  hideSpeaker,
}: {
  claim: Claim
  index: number
  annotations: Annotation[]
  articleId: string
  learning: boolean
  hideSpeaker: boolean
}) {
  return (
    <li className={styles.claim} data-testid={`tldr-claim-${index}`}>
      <span className={styles.square} aria-hidden="true" />
      <span className={styles.claimBody}>
        {!hideSpeaker && claim.speaker && !HAS_CJK.test(claim.speaker) ? (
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
      </span>
    </li>
  )
}
