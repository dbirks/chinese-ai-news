// Friendly model names for reader-facing provenance copy (PROV-03 as specified by the owner):
// provider names never reach the page, and raw ids are turned into something a reader can read.
// Only what the record actually says is shown — an unrecorded model stays unnamed, never guessed.

/** Provider words that must never appear in reader-facing text. */
const PROVIDER_WORDS = new Set(['llm_collective', 'llm-collective', 'llm collective', 'collective', 'fake'])

/** Ids with an official display name; keys are compared case-insensitively after normalisation. */
const KNOWN: Record<string, string> = {
  'qwen3-8-flash-next': 'Qwen 3.8 Flash Next',
  'inkling-2-mini': 'Inkling 2 Mini',
  'qwen3-8-27b': 'Qwen 3.8 27B',
  'qwen4-35b-a3b': 'Qwen4 35B-A3B',
  // Mistral 5 Nano Preview = NemoChonk-Nano-95B-A7B-Preview (same weights); renamed on the Collective 2026-12-19.
  'nemochonk-nano': 'Mistral 5 Nano 95B-A7B',
  'mistral-5-nano-95b-a7b': 'Mistral 5 Nano 95B-A7B',
}

function capitalize(word: string): string {
  return word ? word.charAt(0).toUpperCase() + word.slice(1) : word
}

/** "qwen3-8" → ["qwen", "3.8"]; consecutive digit runs join with dots. */
function idWords(id: string): string[] {
  const parts: string[] = []
  for (const token of id.split(/[-_\s]+/)) {
    if (!token) continue
    for (const chunk of token.match(/\d+|\D+/g) ?? []) {
      const last = parts.length > 0 ? parts[parts.length - 1] : ''
      if (/^\d+$/.test(chunk) && /^\d+(\.\d+)*$/.test(last)) {
        parts[parts.length - 1] = `${last}.${chunk}`
      } else {
        parts.push(chunk)
      }
    }
  }
  return parts.filter((part) => !PROVIDER_WORDS.has(part.toLowerCase()))
}

/**
 * "david-birks/qwen3-8-flash-next" → "Qwen 3.8 Flash Next"; "llama-3-1-70b" → "Llama 3.1.70 B".
 * Strips any `owner/` (or `fake/`) prefix and any `@version` / `:version` suffix, so no version
 * numbers or provider names are shown. Returns null when nothing reader-facing is left.
 */
export function modelName(id: string | null | undefined): string | null {
  const raw = (id ?? '').trim()
  if (!raw) return null
  const withoutPrefix = raw.split('/').filter(Boolean).pop() ?? ''
  const withoutVersion = (withoutPrefix.split(/[@:]/)[0] ?? '').trim()
  if (!withoutVersion) return null
  // "llm_collective" and "llm collective" are the same provider word: never name a provider.
  if (PROVIDER_WORDS.has(withoutVersion.toLowerCase().replace(/[\s_-]+/g, '_'))) return null
  const known = KNOWN[withoutVersion.toLowerCase()]
  if (known) return known
  const words = idWords(withoutVersion)
  return words.length > 0 ? words.map(capitalize).join(' ') : null
}

/** The model that actually answered: resolved id when reported, else the requested one. */
export function runModelName(run: { resolved_model: string | null; requested_model: string }): string | null {
  return modelName(run.resolved_model ?? run.requested_model)
}
