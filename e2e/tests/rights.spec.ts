// AC-20 / RIGHTS-01..03 as ADR 0005 changed them: a summary_only source can no longer publish at all
// (its items can never satisfy the completeness gate), so its stored original text must be missing
// from every public endpoint, every rendered page and every request the browser makes — even when the
// article id is known. `demo_limited` is that source; the two articles exist in the database with
// their Chinese text and nowhere else.
import { expect, test, type Page } from '@playwright/test'
import { compact, demoLimitedArticles } from '../global-setup'

/** Probe length: long enough that a match cannot be an accident, short enough to survive wrapping. */
const PROBE_CHARS = 16

/**
 * Body text of one stored segment, flattened.
 *
 * The extractor keeps the article headline at the head of the first segment, so the leading copy of
 * the title is stripped first and probes are taken from the *body*; bylines (“作者：…”） are
 * attribution the public API may legitimately carry, so they are skipped.
 */
function bodyText(segmentText: string, title: string): string {
  let body = segmentText.trim()
  const head = title.trim()
  if (head && body.startsWith(head)) body = body.slice(head.length).trim()
  if (/^作者/.test(body)) return ''
  return compact(body)
}

/**
 * Leak probes for one stored segment: start, middle and end, so a partial leak cannot slip through
 * the gap between them. Probes shorter than 8 characters are dropped — they match by accident.
 */
function probes(segmentText: string, title: string): string[] {
  const flat = bodyText(segmentText, title)
  if (flat.length < 8) return []
  const starts = [...new Set([0, Math.floor(flat.length / 3), Math.max(0, flat.length - PROBE_CHARS)])]
  return starts.map((start) => flat.slice(start, start + PROBE_CHARS)).filter((probe) => probe.length >= 8)
}

/** All probes of one held article, in segment order. */
function articleProbes(article: { segments: string[]; original_title: string }): string[] {
  return article.segments.flatMap((segment) => probes(segment, article.original_title))
}

/** Every public list endpoint that could carry a story card. */
const CARD_FEEDS = ['/api/latest?limit=50', '/api/ranked?limit=50', '/api/voices?limit=50']

async function collectApiBodies(page: Page): Promise<string[]> {
  const bodies: string[] = []
  page.on('response', (response) => {
    const url = new URL(response.url())
    if (url.pathname.startsWith('/api')) {
      response.text().then((text) => bodies.push(text)).catch(() => {})
    }
  })
  return bodies
}

test('summary_only articles never surface publicly: no cards, no page, no search hit', async ({
  page,
  request,
}) => {
  const limited = await demoLimitedArticles(request)
  expect(limited.length, 'the demo seed keeps a summary_only source for this spec').toBeGreaterThanOrEqual(2)
  for (const article of limited) {
    expect(article.segments.length, `${article.id} has stored text to protect`).toBeGreaterThan(0)
    expect(article.status, `${article.id} must not be published`).not.toBe('published')
    expect(article.snapshot_id, `${article.id} must have no live snapshot`).toBeNull()
  }

  const ids = limited.map((a) => a.id)

  // 1. The public article endpoint refuses them outright (404, not an empty card).
  for (const id of ids) {
    const res = await request.get(`/api/articles/${id}`)
    expect(res.status(), `/api/articles/${id} must be 404`).toBe(404)
  }

  // 2. No feed lists them.
  for (const feed of CARD_FEEDS) {
    const body = await (await request.get(feed)).json()
    const listed = (body.items as { id: string }[]).map((i) => i.id)
    for (const id of ids) {
      expect(listed, `${feed} lists held article ${id}`).not.toContain(id)
    }
  }

  // 3. Home (top pick + every section column) has no card for them.
  const home = await (await request.get('/api/home')).json()
  const homeCards = [home.top_pick, ...home.sections.flatMap((s: { items: { id: string }[] }) => s.items)].filter(
    Boolean,
  )
  const homeIds = homeCards.map((c: { id: string }) => c.id)
  for (const id of ids) expect(homeIds, `/api/home lists held article ${id}`).not.toContain(id)

  // 4. Search over snapshot text finds nothing for their body text.
  const probe = articleProbes(limited[0])[0]
  expect(probe, 'a probe can be taken from the held article text').toBeTruthy()
  const hits = await (await request.get(`/api/search?q=${encodeURIComponent(probe)}`)).json()
  const hitIds = (hits.items as { id: string }[]).map((i) => i.id)
  for (const id of ids) expect(hitIds, `/api/search finds held article ${id}`).not.toContain(id)

  // 5. The reader who somehow has the link gets an honest "not found", not a stub card.
  const bodies = await collectApiBodies(page)
  await page.goto(`/a/${ids[0]}`)
  await expect(page.getByTestId('article-missing')).toBeVisible()
  await expect(page.getByTestId('article-page')).toHaveCount(0)

  // 6. None of the held text appears in anything the browser saw on that page.
  const haystacks: [string, string][] = [['article page html', await page.content()]]
  for (const [i, body] of bodies.entries()) haystacks.push([`api response ${i}`, body])
  const allProbes = limited.flatMap((a) => articleProbes(a))
  expect(allProbes.length, 'probes derived from the held text').toBeGreaterThan(0)
  for (const [where, text] of haystacks) {
    for (const p of allProbes) {
      expect(compact(text), `${where} contains held segment text "${p}"`).not.toContain(p)
    }
  }
})

test('the held text is absent from every public page the site renders', async ({ page, request }) => {
  const limited = await demoLimitedArticles(request)
  const allProbes = limited.flatMap((a) => articleProbes(a))
  expect(allProbes.length).toBeGreaterThan(0)
  // The search box echoes the query back into the page, so ask with a shorter fragment (8 chars):
  // long enough to be a real query, too short to be one of the 16-character probes we look for.
  const searchQuery = allProbes[0].slice(0, 8)

  const pages = ['/', '/latest', '/top', '/voices', '/trending', '/glossary', '/sources', `/a/${limited[0].id}`]
  for (const path of pages) {
    const bodies = await collectApiBodies(page)
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    const html = await page.content()
    const haystacks: [string, string][] = [[`html of ${path}`, html]]
    for (const [i, body] of bodies.entries()) haystacks.push([`api response on ${path} #${i}`, body])
    for (const [where, text] of haystacks) {
      for (const probe of allProbes) {
        expect(compact(text), `${where} contains held segment text "${probe}"`).not.toContain(probe)
      }
    }
  }

  // Searching for a phrase from the held text must not lead a reader to it either.
  const bodies = await collectApiBodies(page)
  await page.goto(`/search?q=${encodeURIComponent(searchQuery)}`)
  await expect(page.getByTestId('search-page')).toBeVisible()
  await page.waitForLoadState('networkidle')
  await expect(page.getByTestId('search-results')).toContainText(/no results|nothing/i)
  expect(await page.locator('[data-testid="story-row"]').count(), 'no story row for held text').toBe(0)
  const haystacks: [string, string][] = [['search page html', await page.content()]]
  for (const [i, body] of bodies.entries()) haystacks.push([`api response on /search #${i}`, body])
  for (const [where, text] of haystacks) {
    for (const probe of allProbes) {
      expect(compact(text), `${where} contains held segment text "${probe}"`).not.toContain(probe)
    }
  }
})
