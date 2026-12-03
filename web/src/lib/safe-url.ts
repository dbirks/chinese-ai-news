// One decision about URLs, made in one place.
//
// Every address the reader can click arrives as JSON from the database: a scraped feed link, a
// citation the entity pipeline collected, a Wikimedia file page, a photo endpoint we serve ourselves.
// The server filters what it can (adapters and the entity projection keep http(s)), but the browser
// must not depend on that — a `javascript:` or `data:text/html` value put into an `href` is a stored
// XSS on the reader's machine, and an `<img src>` is the same hole one attribute over.
//
// Policy: an absolute URL is accepted only for `http:`/`https:`; a relative reference is accepted
// only when it resolves against our own document to one of those two schemes (which covers our own
// `/api/...` photo and feed paths). Everything else — `javascript:`, `data:`, `vbscript:`, `file:`,
// `blob:`, `about:`, `mailto:`, an unparseable string, a non-string — comes back as `undefined`, and
// the caller renders text instead of a link rather than a link that lies about where it goes.
//
// The value is returned verbatim (not `url.href`) so a safe address keeps the exact string the
// article carries: no normalisation surprises in the DOM, and no re-encoding of identity-bearing URLs.

const ALLOWED = new Set(['http:', 'https:'])

/** Current document's base, or null where there is none (unit tests without a DOM). */
function baseURI(): string | undefined {
  return typeof document === 'undefined' || typeof document.baseURI !== 'string'
    ? undefined
    : document.baseURI
}

/**
 * The URL if it is safe to put into `href`/`src`, otherwise `undefined`.
 * Accepts `unknown` on purpose: the caller's string comes off an untyped JSON response.
 *
 * Only two shapes are accepted, and neither one depends on an ambient base:
 * 1. an absolute URL that parses with `http:`/`https:` on its own (`new URL(value)` with no base);
 * 2. a root-relative reference (`/api/…`, `//example.org/…`), which carries no scheme and therefore
 *    inherits our page's — the browser can only ever resolve it to http(s) here.
 * A base-relative reference (`http:example.org`, `foo`, `?x=1`) is refused even when it looks
 * harmless: strings like `'HTTp:>&'` parse one way under `http://localhost` and are simply invalid
 * under `https://chinese-ai.news`, and a value whose meaning moves with the base has no business
 * being a link.
 */
export function safeHref(url: unknown): string | undefined {
  if (typeof url !== 'string') return undefined
  // Control/space junk around the value is what a scrape or a model leaves behind; `URL` strips it,
  // so we must not let `" javascript:…"` look different to us than it does to the browser.
  const trimmed = url.trim()
  if (trimmed === '') return undefined
  const withBase = trimmed.startsWith('/')
  // An absolute reference must actually carry `scheme://`; `http:example.org` would parse to a host in
  // some engines and fail in others, and no field we render is written that way.
  if (!withBase && !/^[a-z][a-z0-9+.-]*:\/\//i.test(trimmed)) return undefined
  let parsed: URL | null = null
  try {
    parsed = new URL(trimmed, withBase ? baseURI() : undefined)
  } catch {
    parsed = null
  }
  if (parsed === null || !ALLOWED.has(parsed.protocol) || parsed.hostname === '') return undefined
  return trimmed
}

/**
 * Decode a `#…` address fragment without throwing.
 *
 * The fragment is attacker-chosen text, and `decodeURIComponent` raises `URIError` on a lone `%` or a
 * bad escape (`#%zz`). Nothing in this app has an error boundary, so a throwing decode turns one bad
 * link into a blank page. Malformed input means "no fragment", which every caller already handles as
 * "open nothing".
 */
export function decodeFragment(raw: unknown): string {
  if (typeof raw !== 'string' || raw === '' || raw === '#') return ''
  try {
    return decodeURIComponent(raw.startsWith('#') ? raw.slice(1) : raw)
  } catch {
    return ''
  }
}
