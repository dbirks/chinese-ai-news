// Masthead (D-032 handoff §1): a dark 48px bar carrying the title, the five main tabs (D-033) and the inline
// search combobox, with the 3px section stripe underneath it. The word of the day has left the
// masthead for the home page, and the old "Search" link is the live search field now.
// Desktop measures the optical centre line of the title/nav text (what the eye sees, not box edges);
// phone checks the two-row shape: 48px row 1 with title + 32px search button, 40px scrolling nav below.
import { expect, test, type Page } from '@playwright/test'

interface Box {
  top: number
  bottom: number
  left: number
  right: number
  height: number
  width: number
  midY: number
}

interface Geometry {
  bar: Box
  stripe: Box
  title: Box
  nav: Box
  navLinks: { label: string; box: Box }[]
  field: Box
  capTitle: number
  capNav: number
  navScroll: { scrollWidth: number; clientWidth: number }
  navOverflowX: string
  hitPad: string
  barColor: string
  links: string[]
  wordOfDayInBar: number
}
async function geometry(page: Page): Promise<Geometry> {
  return page.evaluate(() => {
    const box = (el: Element): Box => {
      const r = el.getBoundingClientRect()
      return {
        top: r.top,
        bottom: r.bottom,
        left: r.left,
        right: r.right,
        height: r.height,
        width: r.width,
        midY: r.top + r.height / 2,
      }
    }
    // Middle of a text's capital height, so flex-centred text of different sizes can be compared
    // optically rather than by box edges (the boxes have different heights on purpose).
    const capMid = (el: Element): number => {
      const cs = getComputedStyle(el)
      const ctx = document.createElement('canvas').getContext('2d') as CanvasRenderingContext2D
      ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`
      const m = ctx.measureText('H')
      const range = document.createRange()
      range.selectNodeContents(el)
      const rect = range.getClientRects()[0]
      const baseline =
        rect.top +
        (rect.height - (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent)) / 2 +
        m.fontBoundingBoxAscent
      return baseline - m.actualBoundingBoxAscent / 2
    }
    const header = document.querySelector('[data-testid="masthead"]') as HTMLElement
    const bar = header.querySelector(':scope > div:nth-child(1)') as HTMLElement
    const nav = header.querySelector('[data-testid="nav"]') as HTMLElement
    const input = header.querySelector('[data-testid="inline-search-input"]') as HTMLElement
    const navLinks = [...nav.querySelectorAll('a')].map((a) => ({ label: a.textContent?.trim() ?? '', box: box(a) }))
    return {
      bar: box(bar),
      stripe: box(header.querySelector('[data-testid="masthead-stripe"]') as HTMLElement),
      title: box(header.querySelector('a') as HTMLElement),
      nav: box(nav),
      navLinks,
      field: box(input.parentElement as HTMLElement),
      capTitle: capMid(header.querySelector('a') as HTMLElement),
      capNav: capMid(nav.querySelector('a') as HTMLElement),
      navScroll: { scrollWidth: nav.scrollWidth, clientWidth: nav.clientWidth },
      navOverflowX: getComputedStyle(nav).overflowX,
      hitPad: getComputedStyle(input.parentElement as HTMLElement, '::before').inset,
      barColor: getComputedStyle(header).backgroundColor,
      links: [...header.querySelectorAll('a')].map((a) => a.textContent?.trim() ?? ''),
      wordOfDayInBar: header.querySelectorAll('[data-testid*="word-of-day"]').length,
    }
  })
}

const NAV_LABELS = ['Top', 'Latest', 'Voices', 'Glossary', 'Saved'] // D-033: Trending left the nav

test.describe('desktop (1280x900)', () => {
  test.use({ viewport: { width: 1280, height: 900 } })

  test('a 48px dark bar over a 3px stripe, with five tabs and no word of the day', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('masthead')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    const g = await geometry(page)

    expect(Math.abs(g.bar.height - 48)).toBeLessThanOrEqual(1)
    expect(Math.abs(g.stripe.height - 3)).toBeLessThanOrEqual(1)
    // The stripe sits directly under the bar, full bleed.
    expect(Math.abs(g.stripe.top - g.bar.bottom)).toBeLessThanOrEqual(1)
    expect(g.stripe.width).toBeGreaterThanOrEqual(g.bar.width)

    // The dark bar colour comes from the --bar token (#1a1715).
    expect(g.barColor, 'the bar is the dark --bar token').toBe('rgb(26, 23, 21)')

    expect(g.navLinks.map((l) => l.label)).toEqual(NAV_LABELS)
    expect(g.wordOfDayInBar, 'the word of the day is a home-page box now').toBe(0)
    expect(g.links, 'the Search link became the inline search field').not.toContain('Search')
  })

  test('title, nav and the search field share the bar centre line', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('masthead')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    const g = await geometry(page)

    const centre = g.bar.midY
    expect(Math.abs(g.title.midY - centre)).toBeLessThanOrEqual(2)
    expect(Math.abs(g.field.midY - centre)).toBeLessThanOrEqual(2)
    for (const link of g.navLinks) {
      expect(Math.abs(link.box.midY - centre), `${link.label} centred in the bar`).toBeLessThanOrEqual(2)
    }

    // Optical check on the text itself: title caps and nav caps sit on the same line.
    expect(Math.abs(g.capTitle - g.capNav)).toBeLessThanOrEqual(2)
  })

  test('the active tab says so, and the search field is a closed combobox', async ({ page }) => {
    await page.goto('/latest')
    await expect(page.getByTestId('masthead')).toBeVisible()

    const nav = page.getByTestId('nav')
    await expect(nav.getByRole('link', { name: 'Latest', exact: true })).toHaveAttribute('aria-current', 'page')
    await expect(nav.getByRole('link', { name: 'Top', exact: true })).not.toHaveAttribute('aria-current')

    const input = page.getByTestId('inline-search-input')
    await expect(input).toHaveAttribute('role', 'combobox')
    await expect(input).toHaveAttribute('aria-expanded', 'false')
    await expect(input).toHaveAttribute('placeholder', 'Search')
    await expect(page.getByTestId('inline-search-dropdown')).toHaveCount(0)
  })
})

test.describe('phone (390x844)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('row 1 is 48px: title and the 32px search button on one line', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('masthead')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    const g = await geometry(page)

    expect(Math.abs(g.title.height - 48), 'row 1 height').toBeLessThanOrEqual(1)
    expect(Math.abs(g.field.height - 32), 'closed search button is a 32px pill').toBeLessThanOrEqual(1)
    // One line: same vertical centre, and the pill clears the title horizontally.
    expect(Math.abs(g.title.midY - g.field.midY)).toBeLessThanOrEqual(2)
    expect(g.field.left).toBeGreaterThan(g.title.right)
    // Right-aligned in the row with the 12px inset the handoff asks for.
    expect(Math.abs(g.bar.right - g.field.right - 12)).toBeLessThanOrEqual(2)
    // The 44px tap target comes from a ::before hit pad around the 32px pill.
    expect(g.hitPad).toBe('-6px')
    // Row 2 (nav) starts where row 1 ends.
    expect(Math.abs(g.nav.top - g.title.bottom)).toBeLessThanOrEqual(1)
    expect(Math.abs(g.nav.height - 40)).toBeLessThanOrEqual(1)
  })

  test('the nav row under it is a single horizontally scrollable line', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('masthead')).toBeVisible()
    const g = await geometry(page)

    expect(['auto', 'scroll']).toContain(g.navOverflowX)
    // Six tabs on one line (no wrapping): they all share the row's top edge.
    const tops = new Set(g.navLinks.map((l) => Math.round(l.box.top)))
    expect(tops.size, 'the nav stays on one line').toBe(1)

    // At 320px the row really scrolls — and the page itself still does not.
    await page.setViewportSize({ width: 320, height: 844 })
    const narrow = await geometry(page)
    expect(narrow.navScroll.scrollWidth).toBeGreaterThan(narrow.navScroll.clientWidth)
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })

  test('tapping the title goes home (the search slot does not swallow the tap)', async ({ page }) => {
    await page.goto('/latest')
    await expect(page.getByTestId('masthead')).toBeVisible()

    await page.getByTestId('masthead').getByRole('link', { name: 'Chinese AI News' }).click()
    await expect(page).toHaveURL(/\/$/)
    await expect(page.getByTestId('home-top')).toBeVisible()
    await expect(page.getByTestId('inline-search-dropdown'), 'the tap must not open the field').toHaveCount(0)
  })

  test('tapping the search button opens the field over the title', async ({ page }) => {
    await page.goto('/latest')
    await page.getByTestId('inline-search-input').click()

    await expect(page.getByTestId('inline-search-input')).toHaveAttribute('aria-expanded', 'true')
    await expect(page.getByTestId('inline-search-dropdown')).toBeVisible()
    // The field animates open (width .25s), so wait for it to settle over row 1.
    await expect
      .poll(async () => (await geometry(page)).field.width, 'open, the field spans row 1 and covers the title')
      .toBeGreaterThan(300)
  })
})
