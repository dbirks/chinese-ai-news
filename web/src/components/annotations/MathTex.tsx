// D-036: one rendered TeX span inside article text.
// KaTeX builds its own DOM through katex.render, so nothing here is ever injected as HTML; if the
// formula cannot be parsed the reader gets the original source back as plain text.
import { useEffect, useRef } from 'react'
import styles from './annotations.module.css'

type Katex = typeof import('katex').default
let katexLoad: Promise<Katex> | null = null

/** KaTeX (~270 KB + its stylesheet) is fetched on the first formula, not with every page. */
function loadKatex(): Promise<Katex> {
  katexLoad ??= Promise.all([import('katex'), import('katex/dist/katex.min.css')]).then(([m]) => m.default)
  return katexLoad
}

export interface MathTexProps {
  /** The formula source, without delimiters. */
  tex: string
  /** Display style (`$$…$$` / `\[…\]`): gets its own line and a horizontal scroll. */
  display: boolean
  /** The original source including delimiters, used when KaTeX fails. */
  raw: string
}

export function MathTex({ tex, display, raw }: MathTexProps) {
  const host = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const el = host.current
    if (!el) return
    // Until KaTeX has loaded (and if it never does) the reader sees the source text.
    el.textContent = raw
    let live = true
    loadKatex()
      .then((katex) => {
        if (!live || !host.current) return
        try {
          katex.render(tex, host.current, {
            displayMode: display,
            throwOnError: false,
            trust: false,
            strict: 'ignore',
            maxSize: 20,
            maxExpand: 500,
            output: 'htmlAndMathml',
          })
        } catch {
          // A formula KaTeX cannot build at all: show exactly what the source said.
          host.current.textContent = raw
        }
      })
      .catch(() => undefined)
    return () => {
      live = false
    }
  }, [tex, display, raw])
  return <span ref={host} className={display ? styles.mathDisplay : styles.math} data-testid="math" />
}
