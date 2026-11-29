// AC-22/AC-27 (front page shape, design 10d as the owner redrew it) — the four section columns, the
// trending rail sitting *in the top-pick row* (the old TrendingStrip band is gone), the word of the
// day saying what the word means, and no horizontal overflow on a 390px phone.
import { expect, test } from '@playwright/test'
import { BASE_URL } from '../global-setup'

const SECTION_KEYS = ['models_research', 'voices', 'open_source', 'industry_society']

/** What the rail must always print under its heading: a state, never a blank "Trending" band. */
const STATUS_TEXT = /updated \d{1,2}:\d{2}|quiet: nothing is trending|stale · last updated|no trends yet/

/** The first English sense of the featured word, as WordOfDay capitalises/truncates it. */
async function featuredNote(request: import('@playwright/test').APIRequestContext): Promise<string> {
  const home = await (await request.get('/api/home')).json()
  expect(home.featured_word, 'the demo seed runs the featured-word job').not.toBeNull()
  const entry = home.featured_word.entry
  const sense = String(entry.senses[0]?.english ?? '').trim()
  expect(sense, 'the seeded glossary has a featured word with an English sense').not.toBe('')
  return sense.charAt(0).toUpperCase() + sense.slice(1)
}

test('the four section columns are visible on the front page', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('home-loading')).toBeHidden()

  for (const key of SECTION_KEYS) {
    await expect(page.getByTestId(`section-${key}`)).toBeVisible()
  }
  await expect(page.getByTestId(/^section-/)).toHaveCount(4)
})

test('the top-pick row carries the trending rail and its status line', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('home-loading')).toBeHidden()

  const top = page.getByTestId('top-pick')
  await expect(top).toBeVisible()
  await expect(top.locator('h1 a')).toBeVisible()

  // The rail lives in the top-pick row (design 10d's freed third column).
  const rail = top.getByTestId('trending-rail')
  await expect(rail).toBeVisible()
  const status = rail.locator('h2 + span')
  await expect(status).toBeVisible()
  await expect(status).toContainText(STATUS_TEXT)

  // The separate trending band the old design had is gone.
  await expect(page.getByTestId('trending-strip')).toHaveCount(0)
})

test('the top pick publishes a Summary block and no generated-summary label', async ({ page }) => {
  const home = await (await page.request.get('/api/home')).json()
  await page.goto('/')
  await expect(page.getByTestId('home-loading')).toBeHidden()

  const top = page.getByTestId('top-pick')
  await expect(top.getByRole('heading', { level: 1 })).toContainText(home.top_pick.title_en)
  await expect(top.getByText('Summary', { exact: true })).toBeVisible()
  await expect(top).not.toContainText(/generated summary|tl;?dr/i)
})

test('the word of the day shows what the word means and links to its entry', async ({ page, request }) => {
  const note = await featuredNote(request)
  await page.goto('/')
  const word = page.getByTestId('word-of-day')
  await expect(word).toBeVisible()
  await expect(word).toHaveAttribute('href', /^\/glossary\/.+/)

  // The owner asked for the meaning in the slot, not just pinyin: the first English sense is on screen.
  const shown = (await word.innerText()).replace(/\s+/g, ' ')
  expect(shown.toLowerCase()).toContain(note.slice(0, 12).toLowerCase())

  await word.click()
  await expect(page).toHaveURL(/\/glossary\//)
  await expect(page.getByTestId('glossary-entry')).toBeVisible()
})

test('every front-page link points at a published story (no half-processed items)', async ({ request }) => {
  const home = await (await request.get(`${BASE_URL}/api/home`)).json()
  const cards = [home.top_pick, ...home.sections.flatMap((s: { items: unknown[] }) => s.items)].filter(Boolean)
  expect(cards.length, 'the demo corpus publishes stories').toBeGreaterThan(0)
  for (const card of cards) {
    expect(card.mode, `${card.id} published below full mode (ADR 0005)`).toBe('full')
  }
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

  test('the top stories feed does not scroll sideways', async ({ page }) => {
    await page.goto('/top')
    await expect(page.getByTestId('top-page')).toBeVisible()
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

test.describe('tablet width (768x1024)', () => {
  test.use({ viewport: { width: 768, height: 1024 } })

  // Real app bug, not a test bug: at 768px the feed filter row (`.selects` in
  // web/src/components/feed/feed.module.css) lays its three selects out at 757px starting from the
  // 28px gutter, so the Source select ends at x=785 and documentElement.scrollWidth is 785 against a
  // 768 viewport. /latest, /top and /voices all measure 785 (see screenshots/e2e/latest-768.png,
  // top-768.png, voices-768.png, which come out 785 wide). The phone (390) and desktop (1280) widths
  // are clean. Owner of web/src/components/feed/feed.module.css: give `.selects` `min-width: 0` /
  // `flex-wrap` (or `overflow-x: auto` like `.chips`) and un-fixme these two checks.
  test('the latest feed does not scroll sideways', async ({ page }) => {
    await page.goto('/latest')
    await expect(page.getByTestId('latest-page')).toBeVisible()
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })

  test('the top stories feed does not scroll sideways', async ({ page }) => {
    await page.goto('/top')
    await expect(page.getByTestId('top-page')).toBeVisible()
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })
})
