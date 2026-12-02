// D-034 owner polish — the Voices quote jump: a card that quotes a sentence opens the article at that
// very sentence and pulses it yellow, then stops.
//
// Why this spec answers back: the seeded corpus runs the fake model provider, and its `voice_quote`
// generator deliberately ships an EMPTY quote (server/src/cain/providers/fake_generators.py), so no
// demo card is ever published with a `pull_quote` and there is no quotation to click. Rather than
// invent one, the spec takes a sentence out of the story's own published English text and attaches it
// to the feed response — the same trick `search.spec.ts` uses for a glossary term the seed lacks. The
// words are real pipeline output; only their arrival as a quotation is simulated.
import { expect, test, type Page } from '@playwright/test'

interface StoryCard {
  id: string
  pull_quote?: string | null
}

interface FeedPage {
  items: StoryCard[]
}

/** The story's last published sentence, so the jump has to scroll to reach it. */
async function oneQuotedCard(page: Page): Promise<{ id: string; quote: string }> {
  const feed = (await (await page.request.get('/api/voices?limit=50')).json()) as FeedPage
  expect(feed.items.length, 'the demo seed publishes Voices cards').toBeGreaterThan(0)
  const story = feed.items[0]!
  const article = await (await page.request.get(`/api/articles/${story.id}`)).json()
  const sentences: string[] = (article.reading?.segments ?? [])
    .map((segment: { en?: string | null }) => (segment.en ?? '').trim())
    .filter((text: string) => text.length > 20)
  expect(sentences.length, 'the demo story has published English text').toBeGreaterThan(0)
  return { id: story.id, quote: sentences[sentences.length - 1]! }
}

/** Show one story's card as a quotation of a sentence that really is in its translation. */
async function quoteOneCard(page: Page, id: string, quote: string): Promise<void> {
  await page.route('**/api/voices*', async (route) => {
    const response = await route.fetch()
    const body = (await response.json()) as FeedPage
    await route.fulfill({
      response,
      json: {
        ...body,
        items: body.items.map((card) => (card.id === id ? { ...card, pull_quote: quote } : card)),
      },
    })
  })
}

const pulse = (page: Page) => page.locator('[data-testid="quote-highlight"]')

test('a quoted card opens the article at that sentence, pulses it, and lets go', async ({ page }) => {
  const { id, quote } = await oneQuotedCard(page)
  await quoteOneCard(page, id, quote)

  await page.goto('/voices')
  await expect(page.getByTestId(`voice-quote-${id}`)).toHaveText(quote)
  await page.getByTestId(`voice-link-${id}`).click()

  await expect(page).toHaveURL(new RegExp(`/a/${id}$`))
  await expect(page.getByTestId('article-page')).toBeVisible()
  // the quote travelled as router state, so the address stayed clean
  expect(page.url()).not.toMatch(/quote|highlight/i)

  await expect(pulse(page).first()).toBeVisible()
  // and the page moved to put that sentence in view (poll: the scroll is smooth, the first frame is
  // not where the reader lands)
  await expect
    .poll(async () => page.evaluate(() => window.scrollY), { timeout: 3_000 })
    .toBeGreaterThan(0)

  // The quote left history the moment it was used, so Back/Forward and a reload cannot replay it.
  expect(await page.evaluate(() => (window.history.state as { usr?: unknown } | null)?.usr ?? null)).toBeNull()
  await page.reload()
  await expect(page.getByTestId('article-page')).toBeVisible()
  await expect(pulse(page)).toHaveCount(0)
})

test('the pulse is gone within four seconds', async ({ page }) => {
  const { id, quote } = await oneQuotedCard(page)
  await quoteOneCard(page, id, quote)
  await page.goto('/voices')
  await page.getByTestId(`voice-link-${id}`).click()
  await expect(pulse(page).first()).toBeVisible()
  await expect(pulse(page)).toHaveCount(0, { timeout: 4_000 })
})
