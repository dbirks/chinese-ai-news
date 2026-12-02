// D-036: find TeX spans in article text so the reader sees formulas, not source.
// Some sources (e.g. kexue.fm) write `$…$` / `$$…$$` inline; the translation keeps those spans.
// Pure string work — no KaTeX here, so the split can be unit tested and the renderer stays lazy.

export type MathPart =
  | { kind: 'text'; text: string }
  | { kind: 'math'; tex: string; display: boolean; raw: string }

const isWhitespace = (ch: string) => /\s/.test(ch)
const isDigit = (ch: string) => ch >= '0' && ch <= '9'

/** Index of the next `$` (or of a `$$` pair, with `pair`) after `from` that is not escaped as `\$`; -1 when absent. */
function findDollar(text: string, from: number, pair = false): number {
  let i = from
  while (i < text.length) {
    if (text[i] === '\\') {
      i += 2 // a `\$` (or any other escape) — never a delimiter
      continue
    }
    if (text[i] === '$' && (!pair || text[i + 1] === '$')) return i
    i += 1
  }
  return -1
}

/**
 * Split text into plain runs and math runs.
 * Delimiters, highest priority first: `$$…$$` and `\[…\]` (display), `$…$` and `\(…\)` (inline).
 * `\$` is always a literal dollar (never a delimiter) and is returned as `$`.
 * An inline `$…$` needs a non-space after the opener, a non-space before the closer, no newline in
 * the body, and no digit right after the closer — so "costs $5 and $10" stays text.
 * Unclosed or empty bodies stay text. Joining every part's source gives the input back, apart from
 * `\$` losing its backslash.
 */
export function splitMath(text: string): MathPart[] {
  const parts: MathPart[] = []
  let out = ''
  let i = 0

  const flush = () => {
    if (out) {
      parts.push({ kind: 'text', text: out })
      out = ''
    }
  }
  const push = (tex: string, display: boolean, raw: string) => {
    if (!tex.trim()) return false
    flush()
    parts.push({ kind: 'math', tex, display, raw })
    return true
  }

  while (i < text.length) {
    const ch = text[i]

    // `\$` — a dollar the author meant literally.
    if (ch === '\\' && text[i + 1] === '$') {
      out += '$'
      i += 2
      continue
    }

    // `$$…$$` display.
    if (ch === '$' && text[i + 1] === '$') {
      const end = findDollar(text, i + 2, true)
      if (end > -1 && push(text.slice(i + 2, end), true, text.slice(i, end + 2))) {
        i = end + 2
        continue
      }
      out += ch
      i += 1
      continue
    }

    // `\[…\]` display.
    if (ch === '\\' && text[i + 1] === '[') {
      const end = text.indexOf('\\]', i + 2)
      if (end > -1 && push(text.slice(i + 2, end), true, text.slice(i, end + 2))) {
        i = end + 2
        continue
      }
      out += ch
      i += 1
      continue
    }

    // `\(…\)` inline.
    if (ch === '\\' && text[i + 1] === '(') {
      const end = text.indexOf('\\)', i + 2)
      if (end > -1 && push(text.slice(i + 2, end), false, text.slice(i, end + 2))) {
        i = end + 2
        continue
      }
      out += ch
      i += 1
      continue
    }

    // `$…$` inline, with the currency guards.
    if (ch === '$') {
      const next = text[i + 1]
      const end = findDollar(text, i + 1)
      const body = end > -1 ? text.slice(i + 1, end) : ''
      const after = end > -1 ? text[end + 1] : undefined
      const looksLikeMath =
        end > -1 &&
        next !== undefined &&
        !isWhitespace(next) &&
        body.length > 0 &&
        !body.includes('\n') &&
        !isWhitespace(text[end - 1]) &&
        (after === undefined || !isDigit(after))
      if (looksLikeMath && push(body, false, text.slice(i, end + 1))) {
        i = end + 1
        continue
      }
      out += ch
      i += 1
      continue
    }

    out += ch
    i += 1
  }

  flush()
  return parts
}
