// D-036: the production build must load under the API's Content-Security-Policy without violations. Vite used to
// inline the smallest KingHwa unicode-range font files as data: URIs, which `font-src 'self'` blocked, so those
// characters silently fell back to another face.
import { expect, test } from '@playwright/test'
import { demoLabArticles } from '../global-setup'

test('pages with Chinese text load with no Content-Security-Policy violations', async ({ page }) => {
  const violations: string[] = []
  page.on('console', (msg) => {
    if (/Content Security Policy|violates the following/i.test(msg.text())) violations.push(msg.text().slice(0, 200))
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')
  await page.goto('/glossary')
  await page.waitForLoadState('networkidle')
  const [article] = await demoLabArticles(page.request)
  await page.goto(`/a/${article.id}`)
  await page.waitForLoadState('networkidle')
  await page.getByTestId('toggle-pinyin').click()
  await page.waitForLoadState('networkidle')
  expect(violations).toEqual([])
})
