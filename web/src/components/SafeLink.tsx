// An external link whose address came from the database (ANN, ENT, PROV blocks). Untrusted URLs are
// checked by `safeHref` before they reach the DOM; when the address is not an http(s) link the reader
// still sees the label as plain text instead of a link that would navigate somewhere else.
// Every link out carries `rel="noopener noreferrer"` (no opener handle, no referrer leak to a
// third-party source page).
import type { ReactNode } from 'react'
import { safeHref } from '../lib/safe-url'

/** Explains the non-link state without pretending the source vanished. */
export const WITHHELD_TITLE = 'Source address is not a clickable web link.'

export interface SafeLinkProps {
  /** The untrusted address, straight off the API response. */
  url: unknown
  className?: string
  testId?: string
  /** Overrides WITHHELD_TITLE when the block has its own wording. */
  withheldTitle?: string
  children: ReactNode
}

export function SafeLink({ url, className, testId, withheldTitle, children }: SafeLinkProps) {
  const href = safeHref(url)
  if (href === undefined) {
    return (
      <span className={className} data-testid={testId} title={withheldTitle ?? WITHHELD_TITLE}>
        {children}
      </span>
    )
  }
  return (
    <a className={className} href={href} target="_blank" rel="noopener noreferrer" data-testid={testId}>
      {children}
    </a>
  )
}
