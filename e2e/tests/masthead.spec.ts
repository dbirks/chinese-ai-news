// Masthead alignment (owner, 2026-11-30): the title, nav links and Search share one optical centre line.
// Measured as the middle of each text's capital height, so it checks what the eye sees, not box edges.
import { expect, test, type Page } from '@playwright/test'

async function capMids(page: Page) {
  return page.evaluate(() => {
    const header = document.querySelector('[data-testid=masthead]') as HTMLElement
    const capMid = (el: Element) => {
      const cs = getComputedStyle(el)
      const ctx = document.createElement('canvas').getContext('2d') as CanvasRenderingContext2D
      ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`
      const m = ctx.measureText('H')
      const range = document.createRange()
      range.selectNodeContents(el)
      const box = range.getClientRects()[0]
      const baseline = box.top + (box.height - (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent)) / 2 + m.fontBoundingBoxAscent
      return baseline - m.actualBoundingBoxAscent / 2
    }
    const links = [...header.querySelectorAll('a')]
    const search = links.find((a) => a.textContent?.trim() === 'Search') as Element
    return { title: capMid(links[0]), nav: capMid(header.querySelector('nav a') as Element), search: capMid(search) }
  })
}

test('desktop: title, nav and search are centred on one line', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto('/')
  await page.getByTestId('masthead').waitFor()
  await page.evaluate(() => document.fonts.ready)
  const m = await capMids(page)
  expect(Math.abs(m.title - m.nav)).toBeLessThanOrEqual(2)
  expect(Math.abs(m.title - m.search)).toBeLessThanOrEqual(2)
})

test('phone: title and search are centred on one line', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByTestId('masthead').waitFor()
  await page.evaluate(() => document.fonts.ready)
  const m = await capMids(page)
  expect(Math.abs(m.title - m.search)).toBeLessThanOrEqual(2)
})
