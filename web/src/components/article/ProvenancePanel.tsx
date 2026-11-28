// Reader-facing provenance (PROV-02/03, VER-03/05/06, PROV-05): what ran, which model actually
// answered, when, how completely it was checked — and the standing caveat that a translation
// review is a fidelity check, never a fact-check. Compact by default, details expandable.
import type { Provenance, ReviewInfo, RunInfo } from '../../api/types'
import { dateHHMM, isoTitle } from '../../lib/time'
import styles from './article.module.css'

/** Reader timezone label for "Completed: … (UTC)". */
export function localZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

function completedStamp(completedAt: string | null): { text: string; title?: string } {
  const zone = localZone()
  if (!completedAt) return { text: `not finished (${zone})` }
  return { text: `${dateHHMM(completedAt)} (${zone})`, title: isoTitle(completedAt) }
}

/** Provider / actual model identity — an unreported id stays unknown, never guessed (PROV-01). */
export function modelLabel(run: RunInfo): string {
  const model = run.resolved_model ?? `${run.requested_model} (reported id unavailable)`
  return `${run.provider} / ${model}`
}

const RESULT_COPY: Record<string, { icon: string; label: string }> = {
  passed: { icon: '✓', label: 'Passed' },
  passed_minor: { icon: '✓', label: 'Passed with minor issues' },
  partial: { icon: '◐', label: 'Partial check' },
  sampled: { icon: '◐', label: 'Sampled check (not every segment)' },
  issues: { icon: '✗', label: 'Issues found' },
  failed: { icon: '✗', label: 'Not passed' },
}

export interface ReviewResult {
  icon: string
  label: string
  tone: 'ok' | 'warn' | 'bad' | 'none'
}

/**
 * Status always carries text *and* an icon, never colour alone (PROV-02, NFR-02).
 * The scope of the check is spelled out; "factual claims not independently verified" stays attached.
 */
export function reviewResult(review: ReviewInfo | null): ReviewResult {
  if (!review) return { icon: '—', label: 'Not reviewed', tone: 'none' }
  const known = RESULT_COPY[review.result] ?? { icon: '◐', label: review.result.replace(/_/g, ' '), tone: 'warn' as const }
  let label = known.label
  if (review.result === 'passed_minor') label = `Passed with minor issues (${review.minor_findings})`
  if (review.result === 'passed') label = passedLabel(review.scope)
  const tone: ReviewResult['tone'] =
    review.result === 'passed' || review.result === 'passed_minor'
      ? 'ok'
      : review.result === 'failed' || review.result === 'issues'
        ? 'bad'
        : 'warn'
  return { icon: known.icon, label, tone }
}

/** What a passing check actually covered (VER-01: a sampled check stays labelled sampled). */
function passedLabel(scope: string | null): string {
  switch (scope) {
    case 'full':
      return 'Passed — full supplied-text fidelity check'
    case 'claims':
      return 'Passed — summary claims checked against the original'
    case 'excerpt':
      return 'Passed — supplied excerpts checked against the original'
    case 'sampled':
      return 'Passed — sampled segments only (not every segment)'
    default:
      return `Passed — ${scopeWords(scope)} check`
  }
}

/** What the reviewer looked at, in words a reader can act on (VER-01). */
export function scopeWords(scope: string | null): string {
  switch (scope) {
    case 'full':
      return 'full supplied-text'
    case 'claims':
      return 'claim-attribution and omitted-caveat'
    case 'excerpt':
      return 'supplied-excerpt'
    case 'sampled':
      return 'sampled-segment'
    case null:
    case '':
      return 'unspecified'
    default:
      return scope.replace(/_/g, ' ')
  }
}

export interface ProvenancePanelProps {
  provenance: Provenance
}

export function ProvenancePanel({ provenance }: ProvenancePanelProps) {
  const translation = provenance.translation
  const summary = provenance.summary

  return (
    <section className={styles.provenance} data-testid="provenance" aria-labelledby="provenance-heading">
      <h2 className={styles.blockHeading} id="provenance-heading">
        Translation and review
      </h2>
      <p className={styles.provCaveat}>
        A review compares the English with the Chinese supplied. It does not check whether the
        article&apos;s claims are true.
      </p>

      {translation ? (
        <TranslationBlock translation={translation} />
      ) : (
        <p className={styles.muted} data-testid="provenance-no-translation">
          No translation is published for this article — only the summary and link.
        </p>
      )}

      {summary ? <SummaryBlock summary={summary} /> : null}

      <EventTimes provenance={provenance} />
    </section>
  )
}

function ReviewerLine({ review, noun }: { review: ReviewInfo | null; noun: string }) {
  if (!review) {
    return (
      <div className={styles.provRow}>
        <span className={styles.provKey}>{noun} reviewed by</span>
        <span className={styles.provVal}>
          <span className={styles.statusIcon} aria-hidden="true">
            —
          </span>{' '}
          Not reviewed
        </span>
      </div>
    )
  }
  const result = reviewResult(review)
  const reviewer =
    review.reviewer_kind === 'human'
      ? 'Reviewed by an editor'
      : `${review.reviewer} · ${review.independent ? 'a different model' : 'the same model — not an independent check'}`
  return (
    <>
      <div className={styles.provRow}>
        <span className={styles.provKey}>{noun} reviewed by</span>
        <span className={styles.provVal}>{reviewer}</span>
      </div>
      <div className={styles.provRow}>
        <span className={styles.provKey}>Review result</span>
        <span
          className={styles.provStatus}
          data-tone={result.tone}
          data-testid={`review-result-${noun}`}
        >
          <span className={styles.statusIcon} aria-hidden="true">
            {result.icon}
          </span>{' '}
          {result.label}
        </span>
      </div>
      <div className={styles.provRow}>
        <span className={styles.provKey}>Scope</span>
        <span className={styles.provVal}>
          {scopeDetail(review.scope)}; factual claims not independently verified
        </span>
      </div>
      {review.completed_at ? (
        <div className={styles.provRow}>
          <span className={styles.provKey}>Reviewed</span>
          <span className={styles.provVal} title={isoTitle(review.completed_at)}>
            {completedStamp(review.completed_at).text}
          </span>
        </div>
      ) : null}
    </>
  )
}

function scopeDetail(scope: string): string {
  switch (scope) {
    case 'full':
      return 'Scope: meaning, terminology, completeness'
    case 'claims':
      return 'Scope: claim attribution, omitted caveats, unsupported additions'
    case 'excerpt':
      return 'Scope: meaning, terminology, completeness of the supplied excerpts'
    case 'sampled':
      return 'Scope: sampled segments only (not a full check)'
    default:
      return `Scope: ${scope.replace(/_/g, ' ') || 'not recorded'}`
  }
}

function RunRows({ run, verb }: { run: RunInfo; verb: string }) {
  const completed = completedStamp(run.completed_at)
  return (
    <>
      <div className={styles.provRow}>
        <span className={styles.provKey}>{verb} by</span>
        <span className={styles.provVal}>{modelLabel(run)}</span>
      </div>
      <div className={styles.provRow}>
        <span className={styles.provKey}>Completed</span>
        <span className={styles.provVal} title={completed.title}>
          {completed.text}
        </span>
      </div>
    </>
  )
}

function TranslationBlock({ translation }: { translation: NonNullable<Provenance['translation']> }) {
  return (
    <div className={styles.provBlock} data-testid="provenance-translation">
      <p className={styles.provLead}>Translated from Simplified Chinese</p>
      <RunRows run={translation.run} verb="Translated" />
      {translation.status && translation.status !== 'complete' ? (
        <p className={styles.provWarn} data-testid="translation-status">
          Text coverage: {translation.status.replace(/_/g, ' ')} — some segments are missing from the
          original we were given.
        </p>
      ) : null}
      <ReviewerLine review={translation.review} noun="Translation" />
      <div className={styles.provRow}>
        <span className={styles.provKey}>Version</span>
        <span className={styles.provVal} data-testid="translation-version">
          Translation version {translation.version} · source revision {translation.source_revision}
        </span>
      </div>
      <RunDetails run={translation.run} />
    </div>
  )
}

function SummaryBlock({ summary }: { summary: NonNullable<Provenance['summary']> }) {
  return (
    <div className={styles.provBlock} data-testid="provenance-summary">
      <p className={styles.provLead}>The TL;DR is machine-written — a summary, not a translation.</p>
      <RunRows run={summary.run} verb="Summary written" />
      <ReviewerLine review={summary.review} noun="Summary" />
      <div className={styles.provRow}>
        <span className={styles.provKey}>Version</span>
        <span className={styles.provVal}>Summary version {summary.version}</span>
      </div>
      <RunDetails run={summary.run} />
    </div>
  )
}

/** PROV-01's audit fields, one click away instead of in the reader's way (PROV-02). */
function RunDetails({ run }: { run: RunInfo }) {
  return (
    <details className={styles.runDetails} data-testid="run-details">
      <summary className={styles.runSummary}>Processing details</summary>
      <dl className={styles.runList}>
        <dt>Stage</dt>
        <dd>{run.stage}</dd>
        <dt>Requested model</dt>
        <dd>{run.requested_model}</dd>
        <dt>Reported model</dt>
        <dd>{run.resolved_model ?? 'not reported by the provider'}</dd>
        <dt>Started</dt>
        <dd title={isoTitle(run.started_at)}>{completedStamp(run.started_at).text}</dd>
        <dt>Completed</dt>
        <dd title={isoTitle(run.completed_at)}>{completedStamp(run.completed_at).text}</dd>
        <dt>Prompt</dt>
        <dd>{run.prompt_id ?? 'not recorded'}</dd>
      </dl>
    </details>
  )
}

/** Distinct events, in their own chronology — processing time never impersonates recency (PROV-03). */
function EventTimes({ provenance }: { provenance: Provenance }) {
  const translated = provenance.translation?.run.completed_at ?? null
  const reviewed =
    provenance.translation?.review?.completed_at ?? provenance.summary?.review?.completed_at ?? null
  const rows: { key: string; label: string; at: string | null }[] = [
    { key: 'source', label: 'Source published', at: provenance.source_published_at },
    { key: 'found', label: 'Found by us', at: provenance.discovered_at },
    { key: 'translated', label: 'Translated', at: translated },
    { key: 'reviewed', label: 'Reviewed', at: reviewed },
    { key: 'updated', label: 'Last updated', at: provenance.last_updated_at },
  ]
  return (
    <dl className={styles.times} data-testid="provenance-times">
      {rows.map((row) => {
        const stamp = completedStamp(row.at)
        return (
          <div className={styles.timeRow} key={row.key} data-testid={`time-${row.key}`}>
            <dt>{row.label}</dt>
            <dd title={stamp.title}>{row.at ? stamp.text : 'unknown'}</dd>
          </div>
        )
      })}
    </dl>
  )
}
