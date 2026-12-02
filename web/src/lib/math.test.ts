// D-036: splitMath finds TeX spans in article text. Pure function; KaTeX is only used by the
// renderer (web/src/components/annotations/MathTex.tsx), never here.
import { describe, expect, it } from 'vitest'
import { splitMath, type MathPart } from './math'

/** Concatenated source of every part — the input, apart from `\$` losing its backslash. */
const source = (parts: MathPart[]) =>
  parts.map((p) => (p.kind === 'math' ? p.raw : p.text)).join('')
/** Plain-text parts only, i.e. what the reader would see if nothing were math. */
const textOf = (parts: MathPart[]) => parts.filter((p) => p.kind === 'text').map((p) => p.text).join('')
const math = (parts: MathPart[]) => parts.filter((p) => p.kind === 'math') as Extract<MathPart, { kind: 'math' }>[]

describe('splitMath (D-036)', () => {
  it('splits an inline $…$ run out of surrounding CJK text', () => {
    const parts = splitMath('设有矩阵$\\boldsymbol{A} = \\boldsymbol{I}-\\boldsymbol{j}\\boldsymbol{k}^{\\top}$，其中')
    expect(parts.map((p) => p.kind)).toEqual(['text', 'math', 'text'])
    const [m] = math(parts)
    expect(m.tex).toBe('\\boldsymbol{A} = \\boldsymbol{I}-\\boldsymbol{j}\\boldsymbol{k}^{\\top}')
    expect(m.display).toBe(false)
    expect(m.raw).toBe('$\\boldsymbol{A} = \\boldsymbol{I}-\\boldsymbol{j}\\boldsymbol{k}^{\\top}$')
    expect(parts[0]).toEqual({ kind: 'text', text: '设有矩阵' })
    expect(parts[2]).toEqual({ kind: 'text', text: '，其中' })
  })

  it('keeps CJK punctuation that follows the closing delimiter in the text', () => {
    expect(splitMath('$x$，其中')).toEqual([
      { kind: 'math', tex: 'x', display: false, raw: '$x$' },
      { kind: 'text', text: '，其中' },
    ])
  })

  it('treats $$…$$ as display math', () => {
    const parts = splitMath('before$$\\frac{a}{b}$$after')
    expect(math(parts)[0]).toMatchObject({ tex: '\\frac{a}{b}', display: true, raw: '$$\\frac{a}{b}$$' })
    expect(source(parts)).toBe('before$$\\frac{a}{b}$$after')
  })

  it('treats \\[…\\] as display math', () => {
    const parts = splitMath('a\\[x^2\\]b')
    expect(math(parts)[0]).toMatchObject({ tex: 'x^2', display: true, raw: '\\[x^2\\]' })
  })

  it('treats \\(…\\) as inline math', () => {
    const parts = splitMath('a\\(x^2\\)b')
    expect(math(parts)[0]).toMatchObject({ tex: 'x^2', display: false, raw: '\\(x^2\\)' })
  })

  it('leaves currency amounts alone', () => {
    const text = 'costs $5 and $10 total'
    expect(math(splitMath(text))).toHaveLength(0)
    expect(textOf(splitMath(text))).toBe(text)
    // a lone dollar, and a dollar at the end of the line, are text too
    for (const t of ['it is $5.', 'spent $ ', 'a $', 'ends with $', '$10 or $20']) {
      expect(math(splitMath(t))).toHaveLength(0)
    }
  })

  it('renders \\$ as a literal dollar and never as a delimiter', () => {
    const parts = splitMath('price \\$5 and \\$10')
    expect(math(parts)).toHaveLength(0)
    expect(textOf(parts)).toBe('price $5 and $10')
    // an escaped dollar cannot open or close a formula
    const mixed = splitMath('a\\$b$x$')
    expect(textOf(mixed)).toBe('a$b')
    expect(math(mixed)[0]).toMatchObject({ tex: 'x', raw: '$x$' })
  })

  it('leaves an unclosed delimiter and the rest of the text as text', () => {
    const text = 'open $x^2 but never closed'
    expect(math(splitMath(text))).toHaveLength(0)
    expect(textOf(splitMath(text))).toBe(text)
    expect(math(splitMath('a $$x^2 b'))).toHaveLength(0)
    expect(math(splitMath('a \\[x^2 b'))).toHaveLength(0)
    expect(math(splitMath('a \\(x^2 b'))).toHaveLength(0)
  })

  it('leaves an empty body and whitespace-bounded dollars as text', () => {
    expect(math(splitMath('a $$ $$ b'))).toHaveLength(0)
    expect(math(splitMath('a $ $ b'))).toHaveLength(0)
    expect(math(splitMath('a $ x $ b'))).toHaveLength(0)
    expect(textOf(splitMath('a $$ b'))).toBe('a $$ b')
  })

  it('keeps a newline out of inline $…$ but allows it in display math', () => {
    expect(math(splitMath('a $x\ny$ b'))).toHaveLength(0)
    const parts = splitMath('$$\nx = 1\n$$')
    expect(math(parts)[0].display).toBe(true)
    expect(source(parts)).toBe('$$\nx = 1\n$$')
  })

  it('prefers the display delimiter when both could match', () => {
    const parts = splitMath('$$a$$')
    expect(math(parts)).toHaveLength(1)
    expect(math(parts)[0]).toMatchObject({ tex: 'a', display: true })
  })

  it('round-trips the source of a mixed run', () => {
    const text = '设有矩阵$A$和$b^2$，见$$c=\\pi r^2$$结束 [not math]'
    const parts = splitMath(text)
    expect(source(parts)).toBe(text)
    expect(math(parts).map((m) => m.tex)).toEqual(['A', 'b^2', 'c=\\pi r^2'])
  })

  it('returns one text part for plain input and nothing for empty input', () => {
    expect(splitMath('no formulas here')).toEqual([{ kind: 'text', text: 'no formulas here' }])
    expect(splitMath('')).toEqual([])
  })
})
