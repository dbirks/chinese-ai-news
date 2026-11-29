// AC-13 / AC-17 — keyboard and tap reach the context card, Escape restores focus, the annotation
// layer never marks up bare acronyms, the phone sheet fits the viewport, and toggling the
// vocabulary layer must not throw the reader out of their place in the text.
import { expect, test, type Page } from '@playwright/test'
import { demoLabArticles, showChineseHighlights } from '../global-setup'

/** Open the story and return the first vocabulary trigger inside the reading column. */
async function openDemoLabArticle(page: Page) {
  const labs = await demoLabArticles(page.request)
  await page.goto(`/a/${labs[0].id}`)
  await expect(page.getByTestId('article-page')).toBeVisible()
  const trigger = await showChineseHighlights(page)
  return { article: labs[0], trigger }
}

async function triggerTexts(page: Page): Promise<string[]> {
  return page
    .locator('[data-segment-id] button[aria-haspopup="dialog"]')
    .evaluateAll((els) => els.map((el) => (el.textContent ?? '').trim()))
}

test('keyboard opens the context card and Escape returns focus to the trigger', async ({ page }) => {
  const { trigger } = await openDemoLabArticle(page)
  const triggerId = await trigger.getAttribute('data-testid')

  await trigger.focus()
  await page.keyboard.press('Enter')

  const card = page.getByRole('dialog')
  await expect(card).toBeVisible()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')

  await page.keyboard.press('Escape')
  await expect(card).toHaveCount(0)
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')

  // Focus must land back on the trigger that opened the card (ANN-06).
  const focused = await page.evaluate(() => document.activeElement?.getAttribute('data-testid') ?? null)
  expect(focused, 'Escape should restore focus to the annotation trigger').toBe(triggerId)
})

test('the card explains the term it was opened from', async ({ page }) => {
  const { trigger } = await openDemoLabArticle(page)
  const surface = (await trigger.innerText()).trim()
  expect(surface.length, 'the trigger must carry its term').toBeGreaterThan(0)

  await trigger.click()
  await expect(page.getByRole('dialog')).toContainText(surface)
})

test('no annotation trigger is a bare Latin acronym such as VRAM', async ({ page }) => {
  await openDemoLabArticle(page)
  const surfaces = await triggerTexts(page)
  expect(surfaces.length, 'the demo story has annotation triggers').toBeGreaterThan(0)
  for (const surface of surfaces) {
    expect(surface, `trigger "${surface}" is a raw Latin acronym`).not.toMatch(/VRAM/i)
  }
})

test('the generated summary is marked as generated and keeps its source references', async ({ page }) => {
  const { article } = await openDemoLabArticle(page)
  const tldr = page.getByTestId('tldr')
  await expect(tldr).toBeVisible()
  await expect(tldr).toContainText('Generated summary')
  await expect(tldr).toContainText('not a translation')
  // Paragraph provenance stays visible so a claim can be traced (SUM-02/VER-01).
  await expect(tldr.locator('[data-testid^="tldr-claim-"]').first()).toContainText(/¶/)
  await expect(page.getByTestId('article-title')).toContainText(article.title_en)
  await expect(page.getByTestId('article-title').locator('xpath=following-sibling::p[1]')).toHaveAttribute('lang', 'zh-Hans')
})

test.describe('phone width (390x844)', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true })

  test('a tap opens the card as a sheet inside the viewport', async ({ page }) => {
    const { trigger } = await openDemoLabArticle(page)
    await trigger.tap()

    const card = page.getByRole('dialog')
    await expect(card).toBeVisible()
    const box = await card.boundingBox()
    expect(box, 'the card must be measurable').not.toBeNull()
    const vw = page.viewportSize()?.width ?? 390
    const vh = page.viewportSize()?.height ?? 844
    expect(box!.x, 'the sheet must not stick out left').toBeGreaterThanOrEqual(0)
    expect(box!.y, 'the sheet must not stick out above the viewport').toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width, 'the sheet must fit the viewport width').toBeLessThanOrEqual(vw + 1)
    expect(box!.y + box!.height, 'the sheet must fit the viewport height').toBeLessThanOrEqual(vh + 1)
  })

  test('toggling Mandarin highlights keeps the reader in place (AC-17)', async ({ page }) => {
    const { trigger } = await openDemoLabArticle(page)
    await trigger.scrollIntoViewIfNeeded()

    const before = await page.evaluate(() => window.scrollY)
    expect(before, 'the article must be scrollable for this check to mean anything').toBeGreaterThan(0)

    await page.getByTestId('toggle-learning').click()
    await expect(page.getByTestId('toggle-learning')).toHaveAttribute('aria-checked', 'false')
    const after = await page.evaluate(() => window.scrollY)

    expect(Math.abs(after - before), `scrollY moved by ${after - before}px`).toBeLessThanOrEqual(200)
  })
})
