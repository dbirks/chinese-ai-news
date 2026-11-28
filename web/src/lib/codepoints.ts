// Unicode code-point helpers for annotation spans (docs/ARCHITECTURE.md §6, ANN-02/08).
// Offsets in the public API are code points (Python str indices). JS string indices are UTF-16
// code units, so anything touching spans must go through Array.from(text) — astral characters
// such as 𠮷 occupy two code units and would otherwise split a glyph in half.
import type { Annotation } from '../api/types'

/** Code-point slice: `sliceCp('a𠮷b', 1, 2) === '𠮷'`. */
export function sliceCp(text: string, start: number, end: number): string {
  return Array.from(text).slice(start, end).join('')
}

/** Number of Unicode code points in `text` (the unit the stored offsets use). */
export function cpLength(text: string): number {
  return Array.from(text).length
}

export interface TextChunk {
  text: string
  /** Set on a chunk that is an annotation surface; the plain-text chunk before it ends where this span starts. */
  ann?: Annotation
}

const warned = new Set<string>()

/** Log once per annotation id so a stale span doesn't flood the console on every re-render. */
function warnOnce(id: string, message: string): void {
  if (warned.has(id)) return
  warned.add(id)
  console.warn(`[annotations] ${message}`)
}

/**
 * Validate + deconflict spans, then split `text` into renderable chunks (ANN-02/08).
 *
 * - A span whose slice is not exactly `surface` is dropped (the publisher should have dropped it too;
 *   the text changed underneath it).
 * - Overlaps are resolved greedily: earlier start wins, longer surface wins at the same start.
 */
export function splitByAnnotations(text: string, anns: readonly Annotation[]): TextChunk[] {
  const cps = Array.from(text)
  const usable: Annotation[] = []
  for (const ann of anns) {
    const { start, end } = ann
    if (
      !Number.isInteger(start) ||
      !Number.isInteger(end) ||
      start < 0 ||
      end > cps.length ||
      cps.slice(start, end).join('') !== ann.surface
    ) {
      warnOnce(ann.id, `dropped stale span ${ann.id}: text[${start}:${end}] !== surface "${ann.surface}"`)
      continue
    }
    usable.push(ann)
  }

  const ordered = [...usable].sort(
    (a, b) => a.start - b.start || b.end - b.start - (a.end - a.start) || (a.id < b.id ? -1 : 1),
  )

  const chunks: TextChunk[] = []
  let pos = 0
  for (const ann of ordered) {
    if (ann.start < pos) {
      warnOnce(ann.id, `dropped overlapping span ${ann.id} (kept the earlier/longer one)`)
      continue
    }
    if (ann.start > pos) chunks.push({ text: cps.slice(pos, ann.start).join('') })
    chunks.push({ text: ann.surface, ann })
    pos = ann.end
  }
  if (pos < cps.length) chunks.push({ text: cps.slice(pos).join('') })
  return chunks
}
