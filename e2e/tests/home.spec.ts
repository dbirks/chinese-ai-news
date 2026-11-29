// AC-22/AC-27 (front page shape) — the four section bands, the trending status line, the
// word-of-the-day link, and no horizontal overflow on a 390px phone.
import { expect, test } from '@playwright/test'

const SECTION_KEYS = ['models_research', 'voices', 'open_source', 'industry_society']

/** The status line the trending strip must always print (never an empty "Trending" band). */
const STATUS_TEXT = /monitored sources · updated|quiet: nothing is trending|stale · last updated|no trends yet/

test('the four section bands are visible on the front page', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('home-loading')).toBeHidden()

  for (const key of SECTION_KEYS) {
    await expect(page.getByTestId(`section-${key}`)).toBeVisible()
  }
  await expect(page.getByTestId(/^section-/)).toHaveCount(4)
})

test('the trending strip prints its status text', async ({ page }) => {
  await page.goto('/')
  const strip = page.getByTestId('trending-strip')
  await expect(strip).toBeVisible()
  const status = strip.locator('h2 + span')
  await expect(status).toBeVisible()
  await expect(status).toContainText(STATUS_TEXT)
})

test('the word of the day links to its glossary entry', async ({ page }) => {
  await page.goto('/')
  const word = page.getByTestId('word-of-day')
  await expect(word).toBeVisible()
  await expect(word).toHaveAttribute('href', /^\/glossary\/.+/)
  await word.click()
  await expect(page).toHaveURL(/\/glossary\//)
  await expect(page.getByTestId('glossary-entry')).toBeVisible()
})

test.describe('phone width (390x844)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the front page does not scroll sideways', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('home-loading')).toBeHidden()
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })

  test('the latest feed does not scroll sideways', async ({ page }) => {
    await page.goto('/latest')
    await expect(page.getByTestId('latest-page')).toBeVisible()
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })
})
