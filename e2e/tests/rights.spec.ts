// AC-20 (RIGHTS-01/02) — a summary_only source must not leak its stored original text into the
// public API, the rendered HTML, or anything the browser fetches, even when the article id is known.
import { expect, test } from '@playwright/test'
import { compact, demoStories } from '../global-setup'

/**
 * Leak probes for one stored segment.
 *
 * A plain `text.slice(0, 16)` is NOT a valid probe for this corpus: the extractor keeps the article
 * headline at the head of the first segment, and publishing the headline is exactly what
 * summary_only allows (ADR 0004: title, metadata, our own summary, the link). So the leading copy of
 * the title is removed first, then the first 16 characters of the remaining body text are probed.
 * Probes shorter than 8 characters are skipped — they would only match by accident.
 */
function probes(segmentText: string, title: string): string[] {
  let body = segmentText.trim()
  const head = title.trim()
  if (head && body.startsWith(head)) body = body.slice(head.length).trim()
  const probe = compact(body).slice(0, 16)
  return probe.length >= 8 ? [probe] : []
}

test('summary_only: original segment text never reaches the browser', async ({ page, request }) => {
  const login = await request.post('/api/admin/login', { data: { token: 'e2e-token' } })
  expect(login.ok(), `admin login failed: ${login.status()}`).toBe(true)

  const { notes } = await demoStories(request)
  const admin = await (await request.get(`/api/admin/articles/${notes.id}`)).json()
  expect(admin.article.status, 'the demo article must be published').toBe('published')
  expect(admin.article.source_id).toBe('demo_notes')

  const stored: string[] = []
  for (const revision of admin.revisions ?? []) {
    for (const segment of revision.segments ?? []) stored.push(String(segment.text ?? ''))
  }
  expect(stored.length, 'the demo source has stored text to protect').toBeGreaterThan(0)

  const probes_ = stored
    .flatMap((text) => probes(text, String(admin.article.original_title ?? '')))
    .filter(Boolean)
  expect(probes_.length, 'probes derived from the stored text').toBeGreaterThan(0)

  // Everything the browser fetches under /api while the page renders.
  const bodies: string[] = []
  page.on('response', (response) => {
    const url = new URL(response.url())
    if (url.pathname.startsWith('/api')) {
      response.text().then((text) => bodies.push(text)).catch(() => {})
    }
  })

  await page.goto(`/a/${notes.id}`)
  await expect(page.getByTestId('article-page')).toBeVisible()
  await expect(page.getByTestId('mode-badge')).toHaveText('Summary only')
  await page.waitForLoadState('networkidle')
  const html = await page.content()

  const haystacks = [['page.content()', html], ...bodies.map((b, i) => [`api response ${i}`, b] as const)]
  for (const probe of probes_) {
    for (const [where, text] of haystacks) {
      expect(compact(text), `${where} contains stored segment text "${probe}"`).not.toContain(probe)
    }
  }

  // What summary_only *does* publish: our own summary, the mode and its reason, and the link out.
  await expect(page.getByTestId('mode-line')).toContainText(/Summary only/)
  await expect(page.getByTestId('article-page')).toContainText(/no more text|not allow|Summary only/i)
})
