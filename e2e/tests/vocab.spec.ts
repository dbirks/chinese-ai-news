// AC-18 (SAVE-01/02/03) — save a term from the inline card, it survives a reload, review reveals
// the meaning, unsave removes it, and blocked storage is reported as "saving isn't available"
// rather than a fake ✓.
import { expect, test, type Page } from '@playwright/test'
import { demoLabArticles, showChineseHighlights } from '../global-setup'

/** Open the first vocabulary card on a full-rights demo story and return its glossary id. */
async function openFirstTermCard(page: Page): Promise<string> {
  const labs = await demoLabArticles(page.request)
  await page.goto(`/a/${labs[0].id}`)
  await expect(page.getByTestId('article-page')).toBeVisible()
  const trigger = await showChineseHighlights(page)
  await trigger.click()
  const card = page.getByRole('dialog')
  await expect(card).toBeVisible()
  await expect(card.getByTestId('save-word')).toBeVisible()
  const href = await card.getByTestId('card-glossary-link').getAttribute('href')
  const id = (href ?? '').split('/').pop() ?? ''
  expect(id, 'the card links to a glossary entry').not.toBe('')
  return id
}

/** The vocab document the app itself wrote (never written by hand here). */
async function savedIds(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    try {
      const doc = JSON.parse(localStorage.getItem('cain.vocab.v1') ?? '{"entries":{}}') as {
        entries?: Record<string, unknown>
      }
      return Object.keys(doc.entries ?? {})
    } catch {
      return []
    }
  })
}

test('save → listed on /saved after reload → review reveals → remove', async ({ page }) => {
  const entryId = await openFirstTermCard(page)

  const save = page.getByRole('dialog').getByTestId('save-word')
  await expect(save).toBeEnabled()
  await save.click()
  await expect(save).toHaveAttribute('aria-pressed', 'true')
  expect(await savedIds(page)).toContain(entryId)

  await page.goto('/saved')
  const row = page.getByTestId(`saved-row-${entryId}`)
  await expect(row).toBeVisible()
  // Browser-local status is stated, not implied (SAVE-03).
  await expect(page.getByTestId('saved-disclosure')).toContainText('this browser only')
  const word = await row.locator('[lang="zh-Hans"]').first().innerText()
  await page.getByTestId('saved-view-list').click()
  await expect(row).toContainText(word)
  await page.getByTestId('saved-view-cards').click()

  await page.reload()
  await expect(row).toBeVisible()

  await page.getByTestId('saved-review').click()
  const deck = page.getByTestId('review-deck')
  await expect(deck).toBeVisible()
  await expect(page.getByTestId('review-hidden')).toBeVisible()
  await expect(page.getByTestId('review-card')).toContainText(word)
  await page.getByTestId('review-card').click()
  const meaning = page.getByTestId('review-meaning')
  await expect(meaning).toBeVisible()
  await expect(meaning).not.toBeEmpty()
  await page.getByTestId('review-knew').click()
  await expect(page.getByTestId('review-tally')).toContainText('Knew 1 · still learning 0')
  await page.getByTestId('review-again').click()
  await page.getByTestId('review-learning').click()
  await expect(page.getByTestId('review-tally')).toContainText('Knew 0 · still learning 1')
  await page.getByTestId('review-again').click()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByTestId('review-tally')).toContainText('Knew 1 · still learning 0')
  await page.getByTestId('review-again').click()
  await page.keyboard.press('ArrowLeft')
  await expect(page.getByTestId('review-tally')).toContainText('Knew 0 · still learning 1')
  await page.getByTestId('review-exit').click()
  await expect(deck).toHaveCount(0)

  await page.getByTestId(`saved-remove-${entryId}`).first().click()
  await expect(row).toHaveCount(0)
  await expect(page.getByTestId('saved-empty')).toBeVisible()
  expect(await savedIds(page)).toHaveLength(0)
})

test("blocked storage: the save control says saving isn't available", async ({ page }) => {
  await page.addInitScript(() => {
    // Private mode / disabled site data: every write throws.
    Storage.prototype.setItem = function () {
      throw new DOMException('storage is blocked', 'QuotaExceededError')
    }
  })

  await openFirstTermCard(page)
  const save = page.getByRole('dialog').getByTestId('save-word')
  await expect(save).toBeDisabled()
  await expect(save).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByTestId('save-error')).toContainText("isn't available")

  // The collection explains the same thing instead of pretending it exists (SAVE-03).
  await page.goto('/saved')
  await expect(page.getByTestId('saved-unavailable')).toContainText("isn't available")
})
