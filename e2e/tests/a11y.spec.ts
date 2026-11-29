// AC-29 (NFR-01/02) — axe on every public page at desktop and phone width: no serious or critical
// violations, exactly one h1, and the main navigation reachable by Tab alone straight after load.
import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { demoLabArticles } from '../global-setup'

const BASE = 'http://127.0.0.1:9700'
const BLOCKING = new Set(['serious', 'critical'])

let labId = ''

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext({ baseURL: BASE })
  labId = (await demoLabArticles(request))[0].id
  await request.dispose()
})

/** Each page and the element that proves its data has arrived (not just the shell). */
const PAGES: { name: string; path: string; ready: string }[] = [
  { name: 'home', path: '/', ready: 'trending-rail' },
  { name: 'latest', path: '/latest', ready: 'latest-page' },
  { name: 'top', path: '/top', ready: 'top-page' },
  { name: 'voices', path: '/voices', ready: 'voices-page' },
  { name: 'article', path: '', ready: 'article-page' },
  { name: 'trending', path: '/trending', ready: 'trending-page' },
  { name: 'glossary', path: '/glossary', ready: 'glossary-page' },
  { name: 'saved', path: '/saved', ready: 'saved-page' },
  { name: 'sources', path: '/sources', ready: 'sources-page' },
]

async function open(page: Page, target: (typeof PAGES)[number]): Promise<void> {
  await page.goto(target.path || `/a/${labId}`)
  await expect(page.getByTestId(target.ready)).toBeVisible()
}

function describeViolations(violations: Awaited<ReturnType<AxeBuilder['analyze']>>['violations']): string[] {
  return violations.map(
    (v) => `${v.id} [${v.impact}] ${v.help} → ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`,
  )
}

for (const size of [
  { width: 1280, height: 900 },
  { width: 390, height: 844 },
]) {
  test.describe(`axe at ${size.width}px`, () => {
    test.use({ viewport: { width: size.width, height: size.height } })

    for (const target of PAGES) {
      const label = `${target.name} @ ${size.width}`

      test(`${label}: no serious or critical violations`, async ({ page }, testInfo: TestInfo) => {
        await open(page, target)
        const results = await new AxeBuilder({ page }).analyze()

        const minor = results.violations.filter((v) => !BLOCKING.has(v.impact ?? ''))
        for (const v of minor) {
          testInfo.annotations.push({ type: `axe-${v.impact}`, description: describeViolations([v]).join('; ') })
        }
        expect(describeViolations(results.violations.filter((v) => BLOCKING.has(v.impact ?? '')))).toEqual([])
      })

      test(`${label}: exactly one h1`, async ({ page }) => {
        await open(page, target)
        await expect(page.locator('h1')).toHaveCount(1)
      })

      test(`${label}: Tab reaches the main nav within 5 presses`, async ({ page }) => {
        await open(page, target)
        const trail: string[] = []
        for (let press = 1; press <= 5; press += 1) {
          await page.keyboard.press('Tab')
          const where = await page.evaluate(() => {
            const el = document.activeElement
            if (!el) return 'nothing'
            const label = (el.textContent ?? '').trim().slice(0, 20)
            return el.closest('nav[aria-label="Main"]') ? `nav:${label}` : `${el.tagName.toLowerCase()}:${label}`
          })
          trail.push(`${press}:${where}`)
          if (where.startsWith('nav:')) return
        }
        expect(false, `main nav never focused (focus order: ${trail.join(' → ')})`).toBe(true)
      })
    }
  })
}
