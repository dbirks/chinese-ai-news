// "How this was made" (PROV-02/03, VER-05): one compact, plain-text box at the end of the article
// column — who translated, who checked, and the standing caveat that a fidelity check is not a
// fact-check. Friendly model names only (web/src/lib/models.ts); the audit trail stays collapsed.
import type { Provenance, ReviewInfo, RunInfo } from '../../api/types'
import { modelName, runModelName } from '../../lib/models'
import { isoTitle, parseISO } from '../../lib/time'
import styles from './article.module.css'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "Nov 28, 2026" — dates only, never times (owner copy decision). */
export function longDate(iso: string | null): string | null {
  const d = parseISO(iso)
  if (!d) return null
  return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}`
}

export interface MadeLine {
  /** Reader-facing verb phrase: "Translated" / "Summary". */
  label: string
  maker: string | null
  checker: string | null
  selfChecked: boolean
  /** Date shown next to the check (the review date, else when the run finished). */
  checkedAt: string | null
}

function makerOf(run: RunInfo): string | null {
  return runModelName(run)
}

function checkerOf(review: ReviewInfo | null): { name: string; selfChecked: boolean } | null {
  if (!review) return null
  if (review.reviewer_kind === 'human') return { name: 'an editor', selfChecked: false }
  const name = modelName(review.reviewer)
  if (!name) return null
  return { name, selfChecked: !review.independent }
}

/** One line per generated part that is actually published; an absent part gets no sentence. */
export function madeLines(provenance: Provenance): MadeLine[] {
  const lines: MadeLine[] = []
  const translation = provenance.translation
  const summary = provenance.summary
  if (translation) {
    const checker = checkerOf(translation.review)
    lines.push({
      label: 'Translated',
      maker: makerOf(translation.run),
      checker: checker?.name ?? 'not checked',
      selfChecked: checker?.selfChecked ?? false,
      checkedAt: translation.review?.completed_at ?? translation.run.completed_at,
    })
  }
  if (summary) {
    const checker = checkerOf(summary.review)
    lines.push({
      label: 'Summary',
      maker: makerOf(summary.run),
      checker: checker?.name ?? 'not checked',
      selfChecked: checker?.selfChecked ?? false,
      checkedAt: summary.review?.completed_at ?? summary.run.completed_at,
    })
  }
  return lines.filter((line) => line.maker !== null)
}

function sentence(line: MadeLine): string {
  const maker = `${line.label} by ${line.maker}`
  if (!line.checker) return `${maker}.`
  const checked = `checked by ${line.checker}${line.selfChecked ? ' (self-checked)' : ''}`
  const date = line.label === 'Translated' ? longDate(line.checkedAt) : null
  return `${maker} · ${checked}${date ? ` on ${date}` : ''}.`
}

export function HowThisWasMade({ provenance }: { provenance: Provenance }) {
  const lines = madeLines(provenance)
  const checked = lines.some((line) => line.checker && line.checker !== 'not checked')

  const times: { key: string; label: string; at: string | null }[] = [
    { key: 'published', label: 'Source published', at: provenance.source_published_at },
    { key: 'found', label: 'Found by us', at: provenance.discovered_at },
    { key: 'translated', label: 'Translated', at: provenance.translation?.run.completed_at ?? null },
    {
      key: 'reviewed',
      label: 'Reviewed',
      at: provenance.translation?.review?.completed_at ?? provenance.summary?.review?.completed_at ?? null,
    },
    // PROV-03: the fifth distinct event; never used to fake recency elsewhere.
    { key: 'updated', label: 'Last updated', at: provenance.last_updated_at },
  ]

  return (
    <section className={styles.made} data-testid="how-made" aria-labelledby="how-made-heading">
      <h2 className={styles.madeHeading} id="how-made-heading">
        How this was made
      </h2>
      {lines.length === 0 ? (
        <p className={styles.madeLine} data-testid="how-made-none">
          Nothing here was translated or summarised for us — only the link to the original is shown.
        </p>
      ) : (
        lines.map((line) => (
          <p className={styles.madeLine} key={line.label} data-testid={`how-made-${line.label.toLowerCase()}`}>
            {sentence(line)}
          </p>
        ))
      )}
      {checked ? (
        <p className={styles.madeCaveat} data-testid="how-made-caveat">
          The check compares the English with the Chinese original; it does not fact-check the article.
        </p>
      ) : null}

      {lines.length > 0 ? (
        <details className={styles.madeDetails} data-testid="how-made-details">
          <summary className={styles.madeSummary}>Details</summary>
          <dl className={styles.madeTimes}>
            {times.map((row) =>
              row.at ? (
                <div className={styles.madeTimeRow} key={row.key}>
                  <dt>{row.label}</dt>
                  <dd title={isoTitle(row.at)}>{longDate(row.at) ?? 'unknown'}</dd>
                </div>
              ) : null,
            )}
          </dl>
        </details>
      ) : null}
    </section>
  )
}
