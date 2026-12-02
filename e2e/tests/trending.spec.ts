// D-036 §5.2: the Trends page is reachable and real. The masthead carries a "Trends" tab that opens
// /trending, the snapshot's themes are listed there (the selected row is the black block), each detail
// opens with one "Label · first seen …" kicker, and its articles link through to the story. There are no
// time-window pills any more (one snapshot answers every window) and no kind/confirmation chips on a
// theme. Phone width: a tapped row opens in place.
import { expect, test, type APIRequestContext } from '@playwright/test'
import { BASE_URL } from '../global-setup'

interface TrendApi {
  status: string
  items: {
    id: string
    cluster_id: string | null
    label: string
    title_en: string
    synthesis: string | null
    articles: { id: string; title_en: string }[]
  }[]
}

async function trendsApi(request: APIRequestContext): Promise<TrendApi> {
  const res = await request.get(`${BASE_URL}/api/trends?window=72`)
  return (await res.json()) as TrendApi
}

test('the Trends tab opens the page and it shows the snapshot', async ({ page }) => {
  const trends = await trendsApi(page.request)
  expect(trends.items.length, 'the demo seed yields at least one theme').toBeGreaterThan(0)

  await page.goto('/')
  await expect(page.getByTestId('home-top')).toBeVisible()
  await page.getByTestId('nav').getByRole('link', { name: 'Trends', exact: true }).click()

  await expect(page).toHaveURL(`${BASE_URL}/trending`)
  await expect(page.getByTestId('trending-page')).toBeVisible()
  // the tab is the active one
  await expect(page.getByTestId('nav').getByRole('link', { name: 'Trends', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )

  // one row per theme, all collapsed (owner 2026-12-02): no black row, no card, the pane says how to open one
  await expect(page.getByTestId('trending-list').locator('[data-testid^="trend-item-"]')).toHaveCount(
    trends.items.length,
  )
  await expect(page.getByTestId('trend-card')).toHaveCount(0)
  await expect(page.getByTestId('trend-pane-hint')).toBeVisible()
  await expect(page.locator('[data-testid^="trend-row-"][data-selected]')).toHaveCount(0)
  const first = trends.items[0]!
  const selected = page.getByTestId(`trend-row-${first.id}`)
  await selected.click()
  await expect(selected).toHaveAttribute('data-selected')
  await expect(selected).toHaveCSS('background-color', 'rgb(26, 23, 21)') // --bar
  await expect(selected.locator('span').first()).toHaveCSS('font-family', /IBM Plex Sans/)
  // an unselected row stays on paper
  if (trends.items.length > 1) {
    await expect(page.getByTestId(`trend-row-${trends.items[1]!.id}`)).toHaveCSS(
      'background-color',
      'rgba(0, 0, 0, 0)',
    )
  }
  await expect(page.getByTestId('trend-card')).toHaveId(first.id)
  await expect(page.getByTestId('trend-card').getByText(first.title_en, { exact: true })).toBeVisible()
  // one kicker carries the label and the age; the boxed chip and the separate evidence line are gone
  await expect(page.getByTestId(`trend-kicker-${first.id}`)).toHaveText(/^\w[\w ]* · first seen /)
  await expect(page.getByTestId('trend-card').getByText('Articles in this trend')).toBeVisible()
  await expect(page.getByTestId(`trend-sources-${first.id}`)).toHaveText(/independent sources?$/)
  if (first.synthesis) {
    // the synthesis is printed in full, not cut with an ellipsis
    await expect(page.getByTestId('trend-card').getByText(first.synthesis.slice(0, 40))).toBeVisible()
    await expect(page.getByTestId('trend-card')).not.toContainText(/…\.\.\./)
  }

  // every supporting article links to its story
  const card = page.getByTestId('trend-card')
  for (const article of first.articles.slice(0, 2)) {
    await expect(card.locator(`a[href="/a/${article.id}"]`)).toBeVisible()
  }
})

test('the selection is shareable: ?t=<item id> opens that theme, and a click writes it', async ({ page }) => {
  const trends = await trendsApi(page.request)
  const first = trends.items[0]!

  // a link to one theme lands on it without a click, and its row is the black one
  await page.goto(`/trending?t=${first.id}`)
  await expect(page.getByTestId('trend-card')).toHaveId(first.id)
  await expect(page.getByTestId(`trend-row-${first.id}`)).toHaveAttribute('data-selected')

  if (trends.items.length < 2) return // the demo seed carries one theme; the click path needs two

  await page.goto('/trending')
  await expect(page.getByTestId('trending-list')).toBeVisible()
  const second = trends.items[1]!
  await page.getByRole('button', { name: new RegExp(escapeRegex(second.title_en)) }).first().click()
  await expect(page).toHaveURL(new RegExp(`\\?t=${escapeRegex(second.id)}`))
  await expect(page.getByTestId('trend-card')).toHaveId(second.id)

  // the same URL on a fresh load lands on the same theme
  await page.reload()
  await expect(page.getByTestId('trend-card')).toHaveId(second.id)
})

test('no window pills, no kind or confirmation chips on a theme', async ({ page }) => {
  const trends = await trendsApi(page.request)
  await page.goto('/trending')
  await expect(page.getByTestId('trending-page')).toBeVisible()

  await expect(page.getByRole('group', { name: /time window/i })).toHaveCount(0)
  await expect(page.locator('[data-testid^="trend-window-"]')).toHaveCount(0)
  for (const item of trends.items.filter((i) => i.cluster_id === null)) {
    await expect(page.locator(`[data-testid="trend-kind-${item.id}"]`)).toHaveCount(0)
    await expect(page.locator(`[data-testid="trend-confirmation-${item.id}"]`)).toHaveCount(0)
  }
  await expect(page.getByTestId('trending-page')).not.toContainText(/Confirmation unknown/i)
})

test('the home rail links to the page', async ({ page }) => {
  await page.goto('/')
  const rail = page.getByTestId('trending-rail')
  await expect(rail).toBeVisible()
  await rail.getByRole('link', { name: /All trends/i }).click()
  await expect(page).toHaveURL(`${BASE_URL}/trending`)
  await expect(page.getByTestId('trending-page')).toBeVisible()
})

test.describe('phone width (390x844)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('a tapped row opens its detail under itself, one at a time', async ({ page }) => {
    const trends = await trendsApi(page.request)
    await page.goto('/trending')
    await expect(page.getByTestId('trending-list')).toBeVisible()

    // every row starts collapsed; a tap opens the detail inside that row, not beside it
    const items = page.getByTestId('trending-list').locator('[data-testid^="trend-item-"]')
    await expect(items).toHaveCount(trends.items.length)
    await expect(page.getByTestId('trend-card')).toHaveCount(0)
    await items.nth(0).getByRole('button').click()
    await expect(items.nth(0).getByTestId('trend-card')).toBeVisible()

    if (trends.items.length > 1) {
      await items.nth(1).getByRole('button').click()
      await expect(items.nth(1).getByTestId('trend-card')).toBeVisible()
      await expect(items.nth(0).getByTestId('trend-card')).toHaveCount(0)
      await expect(items.nth(1).getByRole('button')).toHaveAttribute('aria-expanded', 'true')
    }

    // the page still does not scroll sideways
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })
})

function escapeRegex(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
