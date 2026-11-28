// Font pair A (Source Serif 4 + IBM Plex) / B (Literata + Public Sans). ?type=a|b overrides and is remembered.
export type TypePair = 'a' | 'b'
const KEY = 'cain.type'

export function getTypePair(): TypePair {
  return document.documentElement.dataset.type === 'b' ? 'b' : 'a'
}

export function setTypePair(p: TypePair): void {
  document.documentElement.dataset.type = p
  try { localStorage.setItem(KEY, p) } catch { /* storage unavailable: still applies for this page */ }
}

export function initTypePair(): void {
  const q = new URLSearchParams(location.search).get('type')
  let p: string | null = q
  if (!p) { try { p = localStorage.getItem(KEY) } catch { p = null } }
  setTypePair(p === 'b' ? 'b' : 'a')
}
