// fitCount — the pure half of the home trends rail's "how many rows fit above the bottom of the top
// pick" question (D-034). The measuring (ResizeObserver, hidden row copies, fonts.ready) lives in
// useFitCount and is checked with screenshots; these are the arithmetic cases.
import { describe, expect, it } from 'vitest'
import { fitCount } from './useFitCount'

const ROWS = [48, 48, 48, 48, 48, 48, 48, 48]

describe('fitCount', () => {
  it('takes the rows that fit and drops the rest', () => {
    expect(fitCount(ROWS, 4 * 48, 2)).toBe(4)
    expect(fitCount(ROWS, 2 * 48 + 10, 2)).toBe(2)
    expect(fitCount(ROWS, 48, 0)).toBe(1)
  })

  it('never goes below the minimum, even when that overflows', () => {
    expect(fitCount(ROWS, 0, 2)).toBe(2)
    expect(fitCount(ROWS, 10, 3)).toBe(3)
  })

  it('never claims more rows than the snapshot has', () => {
    expect(fitCount(ROWS.slice(0, 3), 10_000, 2)).toBe(3)
    expect(fitCount(ROWS.slice(0, 3), 0, 5)).toBe(3)
  })

  it('answers nothing for nothing', () => {
    expect(fitCount([], 500, 2)).toBe(0)
  })

  it('treats an unmeasured layout (no number) as "no limit"', () => {
    expect(fitCount(ROWS, Number.NaN, 2)).toBe(ROWS.length)
    expect(fitCount(ROWS, Number.NEGATIVE_INFINITY, 2)).toBe(ROWS.length)
  })

  it('shares the budget by the order of the rows, not by their size', () => {
    // a tall first row costs the short second one its place
    expect(fitCount([300, 20, 20, 20], 100, 1)).toBe(1)
    // a zero-height row costs nothing
    expect(fitCount([0, 0, 60], 60, 0)).toBe(3)
    expect(fitCount([48, 48, 48, 48], 96, 1)).toBe(2)
  })
})
