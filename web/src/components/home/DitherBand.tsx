import type { CSSProperties, ReactNode } from 'react'
import styles from './DitherBand.module.css'

/**
 * Dithered decorative art from design 10d.
 * - `stack`: the lead-story "photo" block, five rows from solid colour to sparse dots.
 * - `band`: a section's colour rule with the section label sitting on top of it.
 * `sectionKey` is only used by `band` to pick the --sec-<key> colour.
 */
export function DitherBand({
  variant,
  sectionKey,
  className,
  children,
}: {
  variant: 'stack' | 'band'
  sectionKey?: string
  className?: string
  children?: ReactNode
}) {
  if (variant === 'band') {
    const style = { '--band-color': `var(--sec-${sectionKey})` } as CSSProperties
    return (
      <div className={`${styles.band} ${className ?? ''}`} style={style} data-testid="dither-band">
        {children}
      </div>
    )
  }
  return (
    <div className={`${styles.stack} ${className ?? ''}`} aria-hidden="true">
      <div className={`${styles.row} ${styles.solid}`} />
      <div className={`${styles.row} ${styles.dotsDense}`} />
      <div className={`${styles.row} ${styles.checker}`} />
      <div className={`${styles.row} ${styles.dotsLight}`} />
      <div className={`${styles.row} ${styles.dotsSparse}`} />
    </div>
  )
}
