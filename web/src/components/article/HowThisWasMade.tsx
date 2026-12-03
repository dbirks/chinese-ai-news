// "How this was made" (PROV-02/03, VER-05, D-033 rail): one compact block in the right rail — who
// translated, who checked, when the source published, and the standing caveat that a fidelity check
// is not a fact-check. Friendly model names only (web/src/lib/models.ts); the audit trail stays
// collapsed; the link out to the original lives here, next to the provenance it belongs to.
import type { ArticleView, Provenance, ReviewInfo, RunInfo } from '../../api/types'
import { modelName, runModelName } from '../../lib/models'
import { hhmm, isoTitle, parseISO, shortDate } from '../../lib/time'
import { articleDomain } from './ArticleHeader'
import { SafeLink } from '../SafeLink'
import styles from './article.module.css'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "Nov 28, 2026" — dates only, never times (owner copy decision for the audit trail). */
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
  // D-035 (owner): a review by a fresh instance of the same model is a real review; no "self-checked" label.
  const checked = `checked by ${line.checker}`
  const date = line.label === 'Translated' ? longDate(line.checkedAt) : null
  return `${maker} · ${checked}${date ? ` on ${date}` : ''}.`
}

/** "Published Nov 28 · 17:45" — the source's own clock, or "found …" when it never told us. */
export function publishedLine(provenance: Provenance): { text: string; stamp: string | null } | null {
  const stamp = provenance.source_published_at
  if (!stamp) return { text: `Found ${shortDate(provenance.discovered_at)}`, stamp: provenance.discovered_at }
  const time = hhmm(stamp)
  return { text: `Published ${shortDate(stamp)}${time ? ` · ${time}` : ''}`, stamp }
}

export interface HowThisWasMadeProps {
  provenance: Provenance
  /** Only the link out is needed here: `original_url` (+ the source, for the hover host). */
  originalUrl: string
}

export function HowThisWasMade({ provenance, originalUrl }: HowThisWasMadeProps) {
  const lines = madeLines(provenance)
  const checked = lines.some((line) => line.checker && line.checker !== 'not checked')
  const published = publishedLine(provenance)
  const domain = articleDomain(originalUrl)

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
      <h2 className={styles.railLabel} id="how-made-heading">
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
      {published ? (
        <p className={styles.madeLine} title={isoTitle(published.stamp)} data-testid="how-made-published">
          {published.text}
        </p>
      ) : null}
      {checked ? (
        <p className={styles.madeCaveat} data-testid="how-made-caveat">
          The check compares the English with the Chinese original; it does not fact-check the article.
        </p>
      ) : null}

      <SafeLink
        url={originalUrl}
        className={styles.madeOriginal}
        testId="original-link"
        withheldTitle="The recorded link to the original is not a web address we can open."
      >
        Original article <span aria-hidden="true">↗</span>
        {domain ? <span className={styles.madeHost}>{domain}</span> : null}
      </SafeLink>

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

/** Convenience for the page: the two fields this block reads off the article. */
export type MadeArticle = Pick<ArticleView, 'provenance' | 'original_url'>
