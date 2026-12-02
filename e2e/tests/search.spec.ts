import { expect, test, type Page } from '@playwright/test'

const TERM = '算力'
const CHIPS = ['生态', '算力', 'kaiyuan', 'agent']
type Entry = { id: string; simplified: string; pinyin: string }
type SearchResponse = { exact: Entry | null; glossary: Entry[]; items: { id: string; title_en: string }[] }

async function results(page: Page, q = TERM): Promise<SearchResponse> {
  const response = await page.request.get(`/api/search?q=${encodeURIComponent(q)}`)
  expect(response.ok()).toBeTruthy()
  return response.json() as Promise<SearchResponse>
}

// The seed has no related terms for this exact query. Add another seeded entry to the
// response to exercise both result columns and the phone Terms tab.
async function withRelatedTerm(page: Page): Promise<Entry> {
  const related = (await results(page, '生态')).exact
  expect(related).toBeTruthy()
  await page.route('**/api/search?*', async (route) => {
    const response = await route.fetch()
    const body = await response.json() as SearchResponse
    await route.fulfill({ response, json: { ...body, glossary: [related] } })
  })
  return related!
}

const input = (page: Page) => page.getByTestId('inline-search-input')
const panel = (page: Page) => page.getByTestId('inline-search-dropdown')

async function query(page: Page, q = TERM) {
  await input(page).fill(q)
  const api = await results(page, q)
  expect(api.exact, `seeded exact match for ${q}`).toBeTruthy()
  await expect(page.getByTestId(`inline-search-exact-${api.exact!.id}`)).toBeVisible()
  return api
}

test.describe('desktop search panel', () => {
  test.use({ viewport: { width: 1280, height: 900 } })
  test.beforeEach(async ({ page }) => { await page.goto('/') })

  test('opens with chips and footer hints; a chip starts a search', async ({ page }) => {
    // The '/' shortcut is bound after the first render; on a slow runner a press right after goto can land
    // before it, so retry the press until the panel answers (it never toggles closed on '/').
    await expect(input(page)).toBeVisible()
    await expect(async () => {
      await page.keyboard.press('/')
      await expect(panel(page)).toBeVisible({ timeout: 1000 })
    }).toPass({ timeout: 10_000 })
    for (const chip of CHIPS) await expect(page.getByTestId(`inline-search-chip-${chip}`)).toBeVisible()
    await expect(panel(page)).toContainText('open the top result')
    await expect(panel(page)).toContainText('esc to close')
    await page.getByTestId('inline-search-chip-算力').click()
    await expect(input(page)).toHaveValue(TERM)
    const api = await results(page)
    expect(api.exact).toBeTruthy()
    await expect(page.getByTestId(`inline-search-exact-${api.exact!.id}`)).toBeVisible()
  })

  test('shows exact match first, stories and related terms for a seeded query', async ({ page }) => {
    const related = await withRelatedTerm(page)
    await input(page).click()
    const api = await query(page, 'suanli')
    expect(api.items.length).toBeGreaterThan(0)
    const options = panel(page).getByRole('option')
    await expect(options.first()).toHaveAttribute('data-testid', `inline-search-exact-${api.exact!.id}`)
    await expect(page.getByTestId(`inline-search-story-${api.items[0].id}`)).toContainText(api.items[0].title_en)
    await expect(page.getByTestId(`inline-search-term-${related.id}`)).toContainText(related.simplified)
    await expect(panel(page).getByRole('group', { name: 'Stories', exact: true })).toBeVisible()
    await expect(panel(page).getByRole('group', { name: 'Related terms and people' })).toBeVisible()
  })

  test('Enter opens the top exact result', async ({ page }) => {
    await input(page).click()
    const api = await query(page)
    await input(page).press('Enter')
    await expect(page).toHaveURL(new RegExp(`/glossary/${api.exact!.id}$`))
    await expect(panel(page)).toHaveCount(0)
  })

  test('arrow keys select a result and Enter opens it', async ({ page }) => {
    await input(page).click()
    const api = await query(page)
    expect(api.items.length).toBeGreaterThan(0)
    await input(page).press('ArrowDown')
    await expect(input(page)).toHaveAttribute('aria-activedescendant', await panel(page).getByRole('option').first().getAttribute('id') as string)
    await input(page).press('ArrowDown')
    await expect(page.getByTestId(`inline-search-story-${api.items[0].id}`)).toHaveAttribute('aria-selected', 'true')
    await input(page).press('ArrowUp')
    await expect(page.getByTestId(`inline-search-exact-${api.exact!.id}`)).toHaveAttribute('aria-selected', 'true')
    await input(page).press('ArrowDown')
    await input(page).press('Enter')
    await expect(page).toHaveURL(new RegExp(`/a/${api.items[0].id}$`))
  })

  test('Escape and the backdrop close the panel', async ({ page }) => {
    await input(page).click()
    await expect(panel(page)).toBeVisible()
    await input(page).press('Escape')
    await expect(panel(page)).toHaveCount(0)
    await input(page).click()
    await page.getByTestId('inline-search-backdrop').click({ position: { x: 10, y: 100 } })
    await expect(panel(page)).toHaveCount(0)
  })

  test('clicking a story opens its page', async ({ page }) => {
    await input(page).click()
    const api = await query(page)
    expect(api.items.length).toBeGreaterThan(0)
    await page.getByTestId(`inline-search-story-${api.items[0].id}`).click()
    await expect(page).toHaveURL(new RegExp(`/a/${api.items[0].id}$`))
    await expect(panel(page)).toHaveCount(0)
  })
})

test.describe('phone search sheet', () => {
  test.use({ viewport: { width: 390, height: 844 } })
  test.beforeEach(async ({ page }) => { await page.goto('/') })

  test('opens from the icon, switches tabs and closes with Cancel', async ({ page }) => {
    const related = await withRelatedTerm(page)
    await page.getByTestId('inline-search-icon').click()
    await expect(panel(page)).toBeVisible()
    await expect(input(page)).toBeFocused()
    for (const chip of CHIPS) await expect(page.getByTestId(`inline-search-chip-${chip}`)).toBeVisible()
    const api = await query(page)
    expect(api.items.length).toBeGreaterThan(0)
    await expect(page.getByTestId(`inline-search-story-${api.items[0].id}`)).toBeVisible()
    await page.getByTestId('inline-search-tab-terms').click()
    await expect(page.getByTestId('inline-search-tab-terms')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId(`inline-search-term-${related.id}`)).toBeVisible()
    await page.getByTestId('inline-search-tab-people').click()
    await expect(page.getByTestId('inline-search-tab-people')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId(`inline-search-term-${related.id}`)).toHaveCount(0)
    await page.getByTestId('inline-search-cancel').click()
    await expect(panel(page)).toHaveCount(0)
    await expect(page.getByTestId('inline-search-icon')).toBeVisible()
  })

  test('tapping a story opens its page', async ({ page }) => {
    await page.getByTestId('inline-search-icon').click()
    const api = await query(page)
    expect(api.items.length).toBeGreaterThan(0)
    await page.getByTestId(`inline-search-story-${api.items[0].id}`).click()
    await expect(page).toHaveURL(new RegExp(`/a/${api.items[0].id}$`))
    await expect(panel(page)).toHaveCount(0)
  })
})
