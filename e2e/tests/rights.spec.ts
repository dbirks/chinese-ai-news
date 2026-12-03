// RIGHTS-01..04 / AC-20 / AC-21 as D-038 changed them: a source has exactly two rights modes.
// `full` publishes the translation; `link_only` means the source is off and nothing of it is
// published — no card, no title, no page, no search hit — even when the article id is known.
//
// The off source of the demo corpus (found by its rights mode, `demo_limited` today) is there for
// this spec: its items were never fetched, so the database holds a title and no body text at all.
// Revoking `full` rights (AC-21) is covered server-side: server/tests (revoke_source_rights).
import { expect, test, type Page } from '@playwright/test'
import { compact, demoOffArticles, offSourceId, type OffArticle } from '../global-setup'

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

/**
 * Leak probes for one off-corpus article.
 *
 * Under D-038 there is no stored body to probe (that is asserted directly): the only text an off
 * source ever leaves in our database is the item's own title, so the title is the probe. Short
 * titles (under 8 characters) are skipped as too easy to match by accident.
 */
function titleProbes(article: OffArticle): string[] {
  const flat = compact(article.original_title)
  return flat.length >= 8 ? [flat] : []
}

/** Ids listed by one public feed endpoint. */
async function listedIds(request: Page['request'], feed: string): Promise<string[]> {
  const body = await (await request.get(feed)).json()
  return (body.items as { id: string }[]).map((i) => i.id)
}

async function assertNotListed(request: Page['request'], ids: string[], where: string): Promise<void> {
  for (const feed of CARD_FEEDS) {
    const listed = await listedIds(request, feed)
    for (const id of ids) expect(listed, `${feed} lists an ${where} article (${id})`).not.toContain(id)
  }
  const home = await (await request.get('/api/home')).json()
  const homeCards = [home.top_pick, ...(home.sections ?? []).flatMap(
    (s: { items: { id: string }[] }) => s.items,
  )].filter(Boolean)
  const homeIds = homeCards.map((c: { id: string }) => c.id)
  for (const id of ids) expect(homeIds, `/api/home lists an ${where} article (${id})`).not.toContain(id)
}

function haystacksOf(label: string, html: string, bodies: string[]): [string, string][] {
  const out: [string, string][] = [[`${label} html`, html]]
  for (const [i, body] of bodies.entries()) out.push([`${label} api response #${i}`, body])
  return out
}

test('an off source publishes nothing: no stored text, no card, no page, no search hit', async ({
  page,
  request,
}) => {
  const held = await demoOffArticles(request)
  expect(held.length, 'the demo seed keeps an off source for this spec').toBeGreaterThanOrEqual(2)
  const sourceId = await offSourceId(request)

  for (const article of held) {
    // D-038: we may not even read the page, so no body text was ever stored for it.
    expect(article.segments, `${article.id} must have no stored text at all`).toEqual([])
    expect(article.status, `${article.id} must not be published`).not.toBe('published')
    expect(article.snapshot_id, `${article.id} must have no live snapshot`).toBeNull()
    // and it is still the off source's own item
    expect(article.original_title, `${article.id} has a title`).not.toBe('')
  }
  expect(sourceId, 'the off source is the one we listed').toBeTruthy()

  const ids = held.map((a) => a.id)

  // 1. The public article endpoint refuses them outright (404, not an empty card).
  for (const id of ids) {
    const res = await request.get(`/api/articles/${id}`)
    expect(res.status(), `/api/articles/${id} must be 404`).toBe(404)
  }

  // 2. No public list carries them, and search over snapshot text finds nothing for their titles.
  await assertNotListed(request, ids, 'off-source')
  for (const article of held) {
    const hits = await (await request.get(`/api/search?q=${encodeURIComponent(article.original_title)}`)).json()
    const hitIds = ((hits.items ?? []) as { id: string }[]).map((i) => i.id)
    expect(hitIds, `/api/search finds the held title of ${article.id}`).not.toContain(article.id)
  }

  // 3. The reader who somehow has the link gets an honest "not found", not a stub card.
  const bodies = await collectApiBodies(page)
  await page.goto(`/a/${ids[0]}`)
  await expect(page.getByTestId('article-missing')).toBeVisible()
  await expect(page.getByTestId('article-page')).toHaveCount(0)

  // 4. None of the held titles appear in anything the browser saw on that page.
  const probes = held.flatMap(titleProbes)
  expect(probes.length, 'the off corpus carries titles to protect').toBeGreaterThan(0)
  for (const [where, text] of haystacksOf('article page', await page.content(), bodies)) {
    for (const probe of probes) {
      expect(compact(text), `${where} contains held title "${probe}"`).not.toContain(probe)
    }
  }
})

test('the held titles are absent from every public page the site renders', async ({ page, request }) => {
  const held = await demoOffArticles(request)
  const probes = held.flatMap(titleProbes)
  expect(probes.length).toBeGreaterThan(0)

  const pages = ['/', '/latest', '/top', '/voices', '/trending', '/glossary', '/sources']
  for (const path of pages) {
    const bodies = await collectApiBodies(page)
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    for (const [where, text] of haystacksOf(path, await page.content(), bodies)) {
      for (const probe of probes) {
        expect(compact(text), `${where} contains held title "${probe}"`).not.toContain(probe)
      }
    }
  }

  // The article route itself is a 404 page with no trace of the held title either.
  const bodies = await collectApiBodies(page)
  await page.goto(`/a/${held[0].id}`)
  await expect(page.getByTestId('article-missing')).toBeVisible()
  for (const [where, text] of haystacksOf(`/a/${held[0].id}`, await page.content(), bodies)) {
    for (const probe of probes) {
      expect(compact(text), `${where} contains held title "${probe}"`).not.toContain(probe)
    }
  }

  // Searching for the held title must not lead a reader to it: the results page says there is nothing.
  // (`/api/search` with the same title is checked in the test above; the page echoes its own query,
  // so this assertion is about the results, not about the rendered query string.)
  await page.goto(`/search?q=${encodeURIComponent(held[0].original_title)}`)
  await expect(page.getByTestId('search-page')).toBeVisible()
  await expect(page.getByTestId('search-results')).toContainText(/no results|nothing/i)
  expect(await page.locator('[data-testid="story-row"]').count(), 'no story row for a held title').toBe(0)
})
