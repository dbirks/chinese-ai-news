import type { CSSProperties, ReactNode } from 'react'
import styles from './DitherBand.module.css'

/**
 * A section's dithered colour rule with its label sitting on top of it (design 10d).
 * `sectionKey` picks the --sec-<key> colour. The lead-story `stack` block that used to sit in
 * this file was dropped from the front page; the trending rail occupies that column now.
 */
export function DitherBand({
  sectionKey,
  className,
  children,
}: {
  sectionKey?: string
  className?: string
  children?: ReactNode
}) {
  const style = { '--band-color': `var(--sec-${sectionKey})` } as CSSProperties
  return (
    <div className={`${styles.band} ${className ?? ''}`} style={style} data-testid="dither-band">
      {children}
    </div>
  )
}
