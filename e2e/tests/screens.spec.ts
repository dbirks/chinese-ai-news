// Visual record for design review (AGENTS: check phone 390px and desktop 1280px, plus the tablet
// width the concept uses). Screenshots land in ../screenshots/e2e/<page>-<width>.png; the assertions
// only guarantee we never photograph a loading skeleton or an error card and call it the design.
import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { demoLabArticles, E2E_PERSON_ID, showChineseHighlights } from '../global-setup'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SHOT_DIR = path.resolve(HERE, '..', '..', 'screenshots', 'e2e')

const SIZES = [
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1280, height: 900 },
]

let labId = ''

test.beforeAll(async ({ playwright }) => {
  fs.mkdirSync(SHOT_DIR, { recursive: true })
  const request = await playwright.request.newContext({ baseURL: 'http://127.0.0.1:9700' })
  labId = (await demoLabArticles(request))[0].id
  await request.dispose()
})

/** Each visit is repeatable: it navigates from wherever the page is and lands on the shot target. */
/** Seeded demo term used to populate the search frames (see `cain glossary seed` + `cain demo seed`). */
const TERM = '算力'

const SHOTS: { name: string; ready: string; visit: (page: Page) => Promise<unknown> }[] = [
  { name: 'home', ready: 'trending-rail', visit: (p) => p.goto('/') },
  {
    // D-033 search panel in its empty-query state.
    name: 'search-open',
    ready: 'inline-search-dropdown',
    visit: async (p) => {
      await p.goto('/')
      await expect(p.getByTestId('trending-rail')).toBeVisible()
      await p.keyboard.press('/')
      await expect(p.getByTestId('inline-search-chip-算力')).toBeVisible()
    },
  },
  {
    // The "see all results" page, filled so the frame is not an empty state.
    name: 'search',
    ready: 'search-results',
    visit: (p) => p.goto(`/search?q=${encodeURIComponent(TERM)}`),
  },
  { name: 'latest', ready: 'latest-page', visit: (p) => p.goto('/latest') },
  { name: 'top', ready: 'top-page', visit: (p) => p.goto('/top') },
  { name: 'voices', ready: 'voices-page', visit: (p) => p.goto('/voices') },
  {
    name: 'article',
    ready: 'article-page',
    // Vocabulary layer on: that is the reading mode the concept is drawn for.
    visit: async (p) => {
      await p.goto(`/a/${labId}`)
      await showChineseHighlights(p)
    },
  },
  { name: 'trending', ready: 'trending-page', visit: (p) => p.goto('/trending') },
  { name: 'glossary', ready: 'glossary-page', visit: (p) => p.goto('/glossary') },
  { name: 'glossary-list', ready: 'glossary-list', visit: async (p) => {
    await p.goto('/glossary')
    await p.getByTestId('glossary-view-list').click()
  } },
  { name: 'entry', ready: 'glossary-entry', visit: async (p) => {
    await p.goto(`/a/${labId}`)
    const trigger = await showChineseHighlights(p)
    await trigger.click()
    await p.getByTestId('card-glossary-link').click()
  } },
  {
    name: 'saved',
    ready: 'saved-page',
    // Filled through the real inline card, never by writing localStorage by hand.
    visit: async (p) => {
      await p.goto(`/a/${labId}`)
      const trigger = await showChineseHighlights(p)
      if ((await trigger.getAttribute('aria-expanded')) === 'true') await p.keyboard.press('Escape')
      await trigger.click()
      const save = p.getByRole('dialog').getByTestId('save-word')
      if ((await save.getAttribute('aria-pressed')) !== 'true') await save.click()
      await p.goto('/saved')
    },
  },
  { name: 'review-deck', ready: 'review-deck', visit: async (p) => {
    await p.goto(`/a/${labId}`)
    const trigger = await showChineseHighlights(p)
    await trigger.click()
    const save = p.getByRole('dialog').getByTestId('save-word')
    if ((await save.getAttribute('aria-pressed')) !== 'true') await save.click()
    await p.goto('/saved')
    await p.getByTestId('saved-review').click()
  } },
  { name: 'sources', ready: 'sources-page', visit: (p) => p.goto('/sources') },
  {
    name: 'admin',
    ready: 'admin-nav',
    // Through the UI, as an operator would: the token goes into the login form and the session
    // cookie that comes back is what puts the overview on screen.
    visit: async (p) => {
      await p.goto('/admin/login')
      await p.getByTestId('token-input').fill('e2e-token')
      await p.getByTestId('login-submit').click()
      await expect(p.getByTestId('admin-nav')).toBeVisible()
      await p.goto('/admin')
      await expect(p.getByTestId('overview-loading')).toBeHidden()
    },
  },
]

async function shoot(page: Page, name: string, size: { width: number; height: number }): Promise<string> {
  await page.setViewportSize(size)
  await page.waitForLoadState('networkidle')
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0)
  const file = path.join(SHOT_DIR, `${name}-${size.width}.png`)
  await page.screenshot({ path: file, fullPage: true })
  expect(fs.statSync(file).size, `${file} came out empty`).toBeGreaterThan(5_000)
  return file
}

for (const shot of SHOTS) {
  test(`${shot.name} at 390, 768 and 1280`, async ({ page }) => {
    for (const size of SIZES) {
      await shot.visit(page)
      await expect(page.getByTestId(shot.ready), `${shot.name} at ${size.width}px`).toBeVisible()
      const file = await shoot(page, shot.name, size)
      testInfoNote(`${shot.name} ${size.width}px → ${file}`)
    }
  })
}

function testInfoNote(note: string): void {
  test.info().annotations.push({ type: 'screenshot', description: note })
}

test('people at 390, 768 and 1280', async ({ page }) => {
  await page.goto(`/a/${labId}`)
  await expect(page.getByTestId('article-page')).toBeVisible()
  const link = page.locator('a[href^="/people/"]').first()
  // The demo corpus links nobody; global setup inserts one synthetic profile for this page.
  const href = (await link.count()) > 0 ? await link.getAttribute('href') : `/people/${E2E_PERSON_ID}`
  expect(href).toBeTruthy()
  for (const size of SIZES) {
    await page.goto(href!)
    await expect(page.getByTestId('people-page')).toBeVisible()
    const file = await shoot(page, 'people', size)
    testInfoNote(`people ${size.width}px → ${file}`)
  }
})
