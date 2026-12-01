/**
 * A byline fit to show: some feeds put a profile URL or an email address in the author field
 * (`https://…/author/name`, `name@company.com`). Those are not names, so they read as no byline.
 */
export function bylineName(raw: string | null | undefined): string | null {
  const name = (raw ?? '').trim()
  if (!name || /^https?:\/\//i.test(name) || /\S+@\S+\.\S+/.test(name) || name.length > 80) return null
  return name
}
