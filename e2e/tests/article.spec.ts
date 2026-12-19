// AC-13 / AC-17: annotation cards, article provenance and reading position under D-033, plus the
// D-034 owner polish: nothing underlined that opens an empty card, no model names in the reader's
// face, a reading-time-only meta line, and a Pinyin switch that glosses the whole Chinese layer.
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

test('the summary is headed "In short" with no generated label, no caveat and no paragraph citations', async ({ page }) => {
  const { article } = await openDemoLabArticle(page)
  const tldr = page.getByTestId('tldr')
  await expect(tldr).toBeVisible()
  await expect(tldr.getByRole('heading', { name: 'In short' })).toBeVisible()

  const text = (await tldr.innerText())
  expect(text).not.toMatch(/generated summary|tl;?dr/i)
  // D-034: the summary's own caveats are not printed to readers
  expect(text).not.toMatch(/\bcaveat\b/i)
  // Paragraph provenance moved out of the body copy into the box under the text (D-023).
  expect(text).not.toContain('¶')
  await expect(tldr.locator('[data-testid^="tldr-claim-"]').first()).toBeVisible()

  await expect(page.getByTestId('article-title')).toContainText(article.title_en)
})

test('the page shows no model name in the reader’s face, and the meta line is reading time only', async ({ page }) => {
  await openDemoLabArticle(page)
  const pageText = await page.locator('main').innerText()
  // friendly names belong to the provenance block alone
  expect(pageText).not.toMatch(/written by|word split by|made by|profile not yet reviewed/i)

  const facts = page.getByTestId('reading-facts')
  if (await facts.count()) {
    // publication is full translation under a passed review already (ADR 0005): the line only times it
    await expect(facts).toHaveText(/^\d+ min read$/)
  }
})

test('the Pinyin switch puts ruby over the Chinese original, and reveals it when it was hidden', async ({ page }) => {
  const labs = await demoLabArticles(page.request)
  await page.goto(`/a/${labs[0].id}`)
  const view = page.getByTestId('reading-view')
  const pinyin = page.getByTestId('toggle-pinyin')
  await expect(pinyin).toBeVisible()

  // the Chinese layer is off: switching pinyin on turns it on too, so the control is never a no-op
  await expect(view.locator('[data-testid^="original-"]')).toHaveCount(0)
  await pinyin.click()
  await expect(page.getByTestId('toggle-zh')).toHaveAttribute('aria-checked', 'true')
  const original = view.locator('[data-testid^="original-"]').first()
  await expect(original).toBeVisible()

  // the lazy pinyin chunk lands and glosses the Han words, not just the annotated ones
  await expect.poll(async () => original.locator('rt').count(), 'ruby pinyin over the original').toBeGreaterThan(0)
  const withRuby = await original.locator('ruby').count()
  const triggers = await view.locator('[data-segment-id] button[aria-haspopup="dialog"]').count()
  expect(withRuby, 'more words are glossed than the few that carry a card').toBeGreaterThan(triggers)

  // switching it off takes the ruby away again
  await pinyin.click()
  await expect(original.locator('rt')).toHaveCount(0)
})

test('the headline includes its Chinese title and the page shows no mode badge', async ({ page }) => {
  const { article } = await openDemoLabArticle(page)
  const header = page.getByTestId('article-header')

  await expect(header.getByTestId('article-title')).toHaveText(article.title_en)
  await expect(header.locator('[lang="zh-Hans"]').first()).toBeVisible()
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
  // Current pipeline.toml models (2026-12-19): Qwen4 does the work, Mistral 5 Nano 95B-A7B reviews.
  await expect(made).toContainText('Qwen4 35B-A3B')
  await expect(made).toContainText('Mistral 5 Nano 95B-A7B')
  await expect(made.getByTestId('how-made-translated')).toContainText(/Translated by .* · checked by/)
  await expect(made.getByTestId('how-made-summary')).toContainText(/Summary by .* · checked by/)
  // A fidelity check is not a fact-check, and the page says so (VER-05).
  await expect(made.getByTestId('how-made-caveat')).toContainText(/does not fact-check/i)

  // Exact ids, provider words and version stamps stay in the admin view, not on the page.
  const text = await made.innerText()
  expect(text).not.toMatch(/qwen3-8-flash-next|inkling-2-mini|qwen4-35b-a3b|nemochonk-nano|mistral-5-nano-95b-a7b|david-birks|fake|collective/i)

  // The audit trail is collapsed until the reader opens it, and shows dates without times.
  const details = made.getByTestId('how-made-details')
  await expect(details.locator('summary')).toContainText(/details/i)
  await expect.poll(() => details.evaluate((el) => (el as HTMLDetailsElement).open)).toBe(false)
  await details.locator('summary').click()
  await expect(details.locator('dt', { hasText: 'Translated' })).toBeVisible()
  expect(await details.innerText()).not.toMatch(/\d{2}:\d{2}/)
})

test('the reading column starts in English and can show the original Chinese', async ({ page }) => {
  const labs = await demoLabArticles(page.request)
  await page.goto(`/a/${labs[0].id}`)
  const view = page.getByTestId('reading-view')
  const toggle = page.getByTestId('toggle-zh')
  await expect(toggle).toHaveAttribute('aria-checked', 'false')
  await expect(view.locator('[data-testid^="original-"]')).toHaveCount(0)
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-checked', 'true')
  await expect(view.locator('[data-testid^="original-"]').first()).toBeVisible()
})

test.describe('phone width (390x844)', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true })

  test('a tap opens the card inside the viewport', async ({ page }) => {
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
    await openDemoLabArticle(page)
    await page.getByTestId('reading-toggles-row').evaluate((el) => el.scrollIntoView({ block: 'start' }))

    const before = await page.evaluate(() => window.scrollY)
    expect(before, 'the article must be scrollable for this check to mean anything').toBeGreaterThan(0)

    await page.getByTestId('toggle-learning').click()
    await expect(page.getByTestId('toggle-learning')).toHaveAttribute('aria-checked', 'false')
    const afterHighlights = await page.evaluate(() => window.scrollY)
    expect(Math.abs(afterHighlights - before)).toBeLessThanOrEqual(200)
    await page.getByTestId('toggle-zh').click()
    await expect(page.getByTestId('toggle-zh')).toHaveAttribute('aria-checked', 'false')
    const after = await page.evaluate(() => window.scrollY)

    expect(Math.abs(after - before), `scrollY moved by ${after - before}px`).toBeLessThanOrEqual(200)
  })
})

test('opening a related story starts the new page at the top', async ({ page }) => {
  const labs = await demoLabArticles(page.request)
  // The demo corpus is small and its related list is genuinely empty for some stories (the empty
  // state has its own unit test), so the scroll check runs on one that does have a related piece.
  let relatedOf: { id: string; related: { id: string }[] } | null = null
  for (const lab of labs) {
    const res = await page.request.get(`/api/articles/${lab.id}`)
    if (!res.ok()) continue
    const body = (await res.json()) as { id: string; related?: { id: string }[] }
    if ((body.related ?? []).length > 0) relatedOf = { id: body.id, related: body.related ?? [] }
  }
  expect(relatedOf, 'at least one demo story carries a related piece').not.toBeNull()

  await page.goto(`/a/${relatedOf!.id}`)
  const related = page.getByTestId('related').getByRole('link').first()
  await related.scrollIntoViewIfNeeded()
  expect(await page.evaluate(() => window.scrollY), 'the related list sits below the fold').toBeGreaterThan(200)
  await related.click()
  await expect(page).not.toHaveURL(new RegExp(`/a/${relatedOf!.id}$`))
  await expect(page.getByTestId('article-page')).toBeVisible()
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
})
