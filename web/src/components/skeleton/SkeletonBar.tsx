import type { CSSProperties } from 'react'
import styles from './skeleton.module.css'

export interface SkeletonBarProps {
  /** Bar width (e.g. '88%', 120, '100%'). */
  width: number | string
  /** Font size of the text line it stands in for (px if number, or CSS length/token). */
  fontSize: number | string
  /** Line-height of that text line (unitless ratio if number, or CSS length/ratio). */
  lineHeight?: number | string
  /** Set true on dark (--bar) surfaces to use the dark-ground shimmer. */
  onDark?: boolean
  className?: string
}

type SkeletonStyle = CSSProperties & {
  '--sk-fs-prop'?: string
  '--sk-lh-prop'?: string
  '--sk-box-h-prop'?: string
}

/**
 * One text-line placeholder bar (D-036 §4.2–4.4): height = 0.7 × font-size, vertically centred in
 * the line box, 2px radius, viewport-fixed shimmer sweep.
 */
export function SkeletonBar({
  width,
  fontSize,
  lineHeight = 1.35,
  onDark = false,
  className,
}: SkeletonBarProps) {
  const fs = typeof fontSize === 'number' ? `${fontSize}px` : fontSize
  const explicitBoxHeight = typeof lineHeight === 'string' && /[a-z%]/i.test(lineHeight)

  const style: SkeletonStyle = {
    width: typeof width === 'number' ? `${width}px` : width,
    '--sk-fs-prop': fs,
    ...(explicitBoxHeight
      ? { '--sk-box-h-prop': lineHeight }
      : { '--sk-lh-prop': String(lineHeight) }),
  }

  return (
    <span
      className={`${styles.line} ${onDark ? styles.onDark : ''} ${className ?? ''}`}
      style={style}
      aria-hidden="true"
    >
      <span className={styles.bar} />
    </span>
  )
}
