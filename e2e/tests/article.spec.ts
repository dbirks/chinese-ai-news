// AC-13 / AC-17 on the article page as the owner redrew it (D-022/D-023, ADR 0005): keyboard and tap
// reach the context card, Escape restores focus, the summary is headed "Summary" with no paragraph
// citations, provenance is one "How this was made" box with friendly model names (no exact ids, no
// badges, no Chinese subtitle, no report-a-problem form), and toggling the vocabulary layer must not
// throw the reader out of their place in the text.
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

test('the summary is headed "Summary" with no generated label and no paragraph citations', async ({ page }) => {
  const { article } = await openDemoLabArticle(page)
  const tldr = page.getByTestId('tldr')
  await expect(tldr).toBeVisible()
  await expect(tldr.getByRole('heading', { name: 'Summary' })).toBeVisible()

  const text = (await tldr.innerText())
  expect(text).not.toMatch(/generated summary|tl;?dr/i)
  // Paragraph provenance moved out of the body copy into the box under the text (D-023).
  expect(text).not.toContain('¶')
  await expect(tldr.locator('[data-testid^="tldr-claim-"]').first()).toBeVisible()

  await expect(page.getByTestId('article-title')).toContainText(article.title_en)
})

test('the headline has no Chinese subtitle and the page shows no mode badge', async ({ page }) => {
  const { article } = await openDemoLabArticle(page)
  const header = page.getByTestId('article-header')

  await expect(header.getByTestId('article-title')).toHaveText(article.title_en)
  // Nothing under the h1 except the byline row: no zh repeat, no "Summary only"/"Full text" chip.
  await expect(header.locator('[lang="zh-Hans"]')).toHaveCount(0)
  await expect(page.getByTestId('mode-badge')).toHaveCount(0)
  await expect(page.getByTestId('mode-line')).toHaveCount(0)
  // The owner took the reader correction form out of the page (ADM-03 renegotiated).
  await expect(page.getByTestId('correction-open')).toHaveCount(0)
  await expect(header).not.toContainText(/report a problem/i)
})

test('"How this was made" names the models in friendly words and hides the audit detail', async ({ page }) => {
  await openDemoLabArticle(page)
  const made = page.getByTestId('how-made')
  await expect(made).toBeVisible()
  await expect(made.getByRole('heading', { name: 'How this was made' })).toBeVisible()

  // PROV-02/03 as the owner specified: friendly names only, and both roles are on screen.
  await expect(made).toContainText('Qwen 3.8 Flash Next')
  await expect(made).toContainText('Inkling 2 Mini')
  await expect(made.getByTestId('how-made-translated')).toContainText(/Translated by .* · checked by/)
  await expect(made.getByTestId('how-made-summary')).toContainText(/Summary by .* · checked by/)
  // A fidelity check is not a fact-check, and the page says so (VER-05).
  await expect(made.getByTestId('how-made-caveat')).toContainText(/does not fact-check/i)

  // Exact ids, provider words and version stamps stay in the admin view, not on the page.
  const text = await made.innerText()
  expect(text).not.toMatch(/qwen3-8-flash-next|inkling-2-mini|david-birks|fake|collective/i)

  // The audit trail is collapsed until the reader opens it, and shows dates without times.
  const details = made.getByTestId('how-made-details')
  await expect(details.locator('summary')).toContainText(/details/i)
  await expect.poll(() => details.evaluate((el) => (el as HTMLDetailsElement).open)).toBe(false)
  await details.locator('summary').click()
  await expect(details.locator('dt', { hasText: 'Translated' })).toBeVisible()
  expect(await details.innerText()).not.toMatch(/\d{2}:\d{2}/)
})

test('the reading column starts in English and only shows the controls that can do something', async ({ page }) => {
  const labs = await demoLabArticles(page.request)
  await page.goto(`/a/${labs[0].id}`)
  await expect(page.getByTestId('article-page')).toBeVisible()

  const view = page.getByTestId('reading-view')
  await expect(view).toBeVisible()
  await expect(view.locator('> [role="tabpanel"]')).toHaveAttribute('data-lang', 'en')
  await expect(page.getByTestId('lang-tab-en')).toHaveAttribute('aria-selected', 'true')

  // Vocabulary terms live on the 中文 layer only, so on the English default there is nothing to
  // toggle yet (VOC-05/07): no toggle row, no pinyin switch.
  await expect(page.getByTestId('reading-toggles-row')).toHaveCount(0)
  await expect(page.getByTestId('toggle-pinyin')).toHaveCount(0)

  // Switching to 中文 makes both controls meaningful, so they appear.
  await page.getByTestId('lang-tab-zh').click()
  await expect(page.getByTestId('toggle-learning')).toBeVisible()
  await expect(page.getByTestId('toggle-pinyin')).toBeVisible()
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
