// AC-22/AC-27 (front page shape, D-032 handoff §3–4): the home top is a lead column beside a 340px
// side column that holds the word of the day and the trending rail; the top pick prints its teaser
// bullets in full with no "Summary" label; the four section columns follow. Phones get one column
// (top pick → trending → tall word box) and must not scroll sideways.
import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test'
import { BASE_URL, demoLabArticles, showChineseHighlights } from '../global-setup'

const SECTION_KEYS = ['models_research', 'voices', 'open_source', 'industry_society']

/** What the rail prints when it is there: the update time, or the stale warning. D-034: with no
 *  trends at all the rail is not rendered, so there is no "quiet" line to match any more. */
const STATUS_TEXT = /updated \d{1,2}:\d{2}|stale · last updated/

interface HomeApi {
  top_pick: { id: string; title_en: string; mode: string; teaser?: string[] | null } | null
  trending: { items: { id: string; independent_sources: number; kind: string }[] } | null
  featured_word: unknown
  sections: { key: string; items: { id: string; mode: string }[] }[]
}

async function homeApi(request: APIRequestContext): Promise<HomeApi> {
  const res = await request.get(`${BASE_URL}/api/home`)
  return (await res.json()) as HomeApi
}

/** The first English sense of the featured word, as WordOfDay capitalises it. */
async function featuredNote(request: APIRequestContext): Promise<string> {
  // The slot follows the reader's local calendar day, so ask for the browser's day.
  const now = new Date()
  const day = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
  const featured = await (await request.get(`/api/featured-word?day=${day}`)).json()
  expect(featured, 'the glossary seed has a word to feature').not.toBeNull()
  const entry = featured.entry
  const sense = String(entry.senses[0]?.english ?? '').trim()
  expect(sense, 'the seeded glossary has a featured word with an English sense').not.toBe('')
  return sense.charAt(0).toUpperCase() + sense.slice(1)
}

/** The side column of the home top: word of the day above the trending rail (handoff §3). */
function sideColumn(page: Page): Locator {
  return page.getByTestId('home-top').getByRole('complementary')
}

test('the four section columns are visible on the front page', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('home-loading')).toBeHidden()

  for (const key of SECTION_KEYS) {
    await expect(page.getByTestId(`section-${key}`)).toBeVisible()
  }
  await expect(page.getByTestId(/^section-/)).toHaveCount(4)
})

test('the home top pairs the lead story with a side column carrying the trending rail', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('home-loading')).toBeHidden()

  const top = page.getByTestId('home-top')
  await expect(top).toBeVisible()

  const pick = top.getByTestId('top-pick')
  await expect(pick).toBeVisible()
  await expect(pick.locator('h1 a')).toBeVisible()

  // The rail sits in the side column next to the top pick — not inside it, and not in a band of its
  // own. D-034: when the API has no trends there is no rail at all, heading included.
  const side = sideColumn(page)
  await expect(side).toBeVisible()
  const rail = side.getByTestId('trending-rail')
  await expect(pick.getByTestId('trending-rail')).toHaveCount(0)
  await expect(page.getByTestId('trending-strip')).toHaveCount(0)

  // Items say what they are: "N sources · Label · age". D-034: on desktop the rail shows as many
  // collapsed rows as fit above the bottom of the top pick (min 2, never more than the snapshot),
  // so the count is a range here — the exact number is what the screenshots are for.
  const home = await homeApi(page.request)
  const total = home.trending?.items.length ?? 0
  const expected = Math.min(4, total)
  if (expected === 0) {
    await expect(rail).toHaveCount(0)
    await expect(side.getByRole('heading', { name: 'Trends' })).toHaveCount(0)
    return
  }
  await expect(rail).toBeVisible()
  const status = rail.locator('h2 + span')
  await expect(status).toBeVisible()
  await expect(status).toContainText(STATUS_TEXT)

  const shown = await rail.getByTestId('trending-item').count()
  expect(shown, 'at least the floor, at most the snapshot').toBeGreaterThanOrEqual(Math.min(2, total))
  expect(shown, 'never more rows than the snapshot has').toBeLessThanOrEqual(total)
  // the list ends with the link to the whole page
  await expect(rail.getByRole('link', { name: /All trends/i })).toHaveAttribute('href', '/trending')
  await expect(side.locator('a[href="/trending"]')).toHaveCount(1)
  await expect(rail.getByRole('heading', { name: 'Trends' })).toBeVisible()
  // D-034: nothing is open on load; the reader opens one row and it is the only open panel.
  await expect(rail.getByRole('button', { expanded: true })).toHaveCount(0)
  await rail.getByTestId('trending-item').first().getByRole('button').click()
  await expect(rail.getByTestId('trending-item').first().getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  if (expected > 1) {
    await rail.getByTestId('trending-item').nth(1).getByRole('button').click()
    await expect(rail.getByRole('button', { expanded: true })).toHaveCount(1)
    await expect(rail.getByTestId('trending-item').nth(1).getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  }
  await expect(rail.getByTestId('trending-item').first()).toContainText(/\d+ sources? · \w+/)
})

test('an open trend panel sits flush under the line above it (D-034)', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('trending-rail')).toBeVisible()
  const rail = page.getByTestId('trending-rail')
  const items = rail.getByTestId('trending-item')
  const expected = await items.count()
  expect(expected, 'the demo seed carries at least one theme').toBeGreaterThan(0)

  // open the second row when there is one (a row divider above it), else the first (the heading rule)
  await items.nth(expected > 1 ? 1 : 0).getByRole('button').click()
  const gap = await page.evaluate(() => {
    const open = document.querySelector('[data-testid="trending-open"]') as HTMLElement
    const li = open.closest('li') as HTMLElement
    const prev = li.previousElementSibling as HTMLElement | null
    const above = prev ?? ((li.parentElement as HTMLElement).previousElementSibling as HTMLElement)
    return { panelTop: open.getBoundingClientRect().top, aboveBottom: above.getBoundingClientRect().bottom }
  })
  // no gap above the panel (sub-pixel rounding allowed)
  expect(gap.panelTop - gap.aboveBottom).toBeLessThan(1)
})

test('the top pick prints its teaser bullets in full and no Summary label', async ({ page }) => {
  const home = await homeApi(page.request)
  expect(home.top_pick, 'the demo seed publishes a top pick').not.toBeNull()

  await page.goto('/')
  await expect(page.getByTestId('home-loading')).toBeHidden()

  const pick = page.getByTestId('top-pick')
  await expect(pick.getByRole('heading', { level: 1 })).toContainText(home.top_pick!.title_en)
  await expect(pick.getByText(/^Top pick/)).toBeVisible()

  // The points are the teaser bullets, in full — the owner took out both the "Summary" heading and
  // any shortening, so every bullet must read exactly as the API returned it.
  const bullets = home.top_pick!.teaser ?? []
  expect(bullets.length, 'the demo top pick carries teaser bullets').toBeGreaterThan(0)
  const items = pick.locator('li')
  await expect(items).toHaveCount(bullets.length)
  const shown = (await items.allInnerTexts()).map((t) => t.replace(/\s+/g, ' ').trim())
  expect(shown).toEqual(bullets.map((b) => b.replace(/\s+/g, ' ').trim()))
  for (const [i, text] of shown.entries()) {
    expect(text, `bullet ${i + 1} is truncated`).toBe(bullets[i].replace(/\s+/g, ' ').trim())
  }

  await expect(pick.getByRole('link', { name: /More top stories this week/ })).toHaveAttribute('href', '/top')
  // D-034: the lead block never points at the trends page — the side column's rail does, with its
  // "All trends" link (checked in the rail test above and in trending.spec.ts).
  await expect(pick.locator('a[href="/trending"]')).toHaveCount(0)
  await expect(pick.getByText('Summary', { exact: true })).toHaveCount(0)
  await expect(pick).not.toContainText(/generated summary|tl;?dr/i)
})

test('the whole latest row is the link: clicking its source line opens the story (D-034)', async ({ page }) => {
  await page.goto('/latest')
  await expect(page.getByTestId('latest-page')).toBeVisible()

  const row = page.getByTestId('story-row').first()
  const link = row.locator('a')
  await expect(link).toHaveCount(1) // the row has exactly one control
  const href = (await link.first().getAttribute('href')) ?? ''
  expect(href).toMatch(/^\/a\//)

  // the source line is plain text: the click lands on the title link's stretched overlay, so
  // Playwright's own actionability check reports the anchor as the hit target — click through it.
  await row.locator('p[class*="src"]').click({ force: true })
  await expect(page).toHaveURL(`${BASE_URL}${href}`)
})

test('the word of the day is the compact box beside the rail, showing its meaning', async ({ page, request }) => {
  const note = await featuredNote(request)
  await page.goto('/')

  const compact = page.getByTestId('word-of-day-compact')
  await expect(compact).toBeVisible()
  await expect(compact).toHaveAttribute('href', /^\/glossary\/.+/)
  await expect(sideColumn(page).getByTestId('trending-rail')).toBeVisible()

  // The owner asked for the meaning in the box, not just pinyin.
  const shown = (await compact.innerText()).replace(/\s+/g, ' ')
  expect(shown.toLowerCase()).toContain(note.slice(0, 12).toLowerCase())

  // The phone variant is in the DOM but CSS hides it at this width.
  await expect(page.getByTestId('word-of-day-tall')).toBeHidden()

  await compact.click()
  await expect(page).toHaveURL(/\/glossary\//)
  await expect(page.getByTestId('glossary-entry')).toBeVisible()
})

test('every front-page link points at a published story (no half-processed items)', async ({ request }) => {
  const home = (await homeApi(request)) as HomeApi
  const cards = [home.top_pick, ...home.sections.flatMap((s) => s.items)].filter(Boolean) as {
    id: string
    mode: string
  }[]
  expect(cards.length, 'the demo corpus publishes stories').toBeGreaterThan(0)
  for (const card of cards) {
    expect(card.mode, `${card.id} published below full mode (ADR 0005)`).toBe('full')
  }
})

test.describe('phone width (390x844)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the top pick, then the rail, then the tall word box, in one column', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('home-loading')).toBeHidden()

    const pick = page.getByTestId('top-pick')
    const rail = page.getByTestId('trending-rail')
    const tall = page.getByTestId('word-of-day-tall')

    await expect(pick).toBeVisible()
    await expect(rail).toBeVisible()
    await expect(tall).toBeVisible()
    await expect(tall).toHaveAttribute('href', /^\/glossary\/.+/)
    await expect(page.getByTestId('word-of-day-compact')).toBeHidden()

    const order = await page.evaluate(() => {
      const rect = (id: string) => document.querySelector(`[data-testid="${id}"]`)!.getBoundingClientRect().top
      return { pick: rect('top-pick'), rail: rect('trending-rail'), tall: rect('word-of-day-tall') }
    })
    expect(order.rail).toBeGreaterThan(order.pick)
    expect(order.tall).toBeGreaterThan(order.rail)

    // The phone shows the same four trends as desktop.
    const home = await homeApi(page.request)
    // no measuring on the phone — the plain first four
    const expected = Math.min(4, home.trending?.items.length ?? 0)
    await expect(rail.getByTestId('trending-item')).toHaveCount(expected)

    // The whole box is the link: tapping it opens the entry.
    await tall.click()
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:9700\/glossary\//)
    await expect(page.getByTestId('glossary-entry')).toBeVisible()
  })

  // Asserts that no element overflows the viewport horizontally, even without html/body overflow-x: clip.
  async function expectNoHorizontalOverflow(page: Page, context: string): Promise<void> {
    const result = await page.evaluate(() => {
      const cw = document.documentElement.clientWidth
      const htmlSW = document.documentElement.scrollWidth
      const bodySW = document.body.scrollWidth

      const prevHtmlOX = document.documentElement.style.overflowX
      const prevBodyOX = document.body.style.overflowX
      document.documentElement.style.overflowX = 'visible'
      document.body.style.overflowX = 'visible'
      const htmlSWUnclipped = document.documentElement.scrollWidth
      const bodySWUnclipped = document.body.scrollWidth
      document.documentElement.style.overflowX = prevHtmlOX
      document.body.style.overflowX = prevBodyOX

      const isClippedByAncestor = (el: Element): boolean => {
        let p = el.parentElement
        while (p && p !== document.documentElement && p !== document.body) {
          const cs = getComputedStyle(p)
          if (['hidden', 'clip', 'auto', 'scroll'].includes(cs.overflowX)) {
            const pr = p.getBoundingClientRect()
            if (pr.right <= cw + 0.5 && pr.left >= -0.5) return true
          }
          p = p.parentElement
        }
        return false
      }

      const offenders: string[] = []
      for (const el of document.querySelectorAll('*')) {
        const cs = getComputedStyle(el)
        if (cs.display === 'none' || cs.visibility === 'hidden') continue
        const r = el.getBoundingClientRect()
        if (r.width === 0 && r.height === 0) continue
        if (r.right < 0 && cs.position === 'fixed') continue
        if (el.classList.contains('visually-hidden')) continue
        if ((r.right > cw + 0.5 || r.left < -0.5) && !isClippedByAncestor(el)) {
          const tid = el.getAttribute('data-testid') ? `[data-testid=${el.getAttribute('data-testid')}]` : ''
          offenders.push(`${el.tagName.toLowerCase()}${tid} L=${Math.round(r.left)} R=${Math.round(r.right)} (cw=${cw})`)
        }
      }

      return { cw, iw: window.innerWidth, htmlSW, bodySW, htmlSWUnclipped, bodySWUnclipped, offenders: offenders.slice(0, 10) }
    })

    expect(result.htmlSW, `${context}: documentElement.scrollWidth`).toBeLessThanOrEqual(result.cw)
    expect(result.bodySW, `${context}: body.scrollWidth`).toBeLessThanOrEqual(result.cw)
    expect(result.iw, `${context}: window.innerWidth`).toBeLessThanOrEqual(result.cw)
    expect(result.htmlSWUnclipped, `${context}: unclipped html.scrollWidth`).toBeLessThanOrEqual(result.cw)
    expect(result.bodySWUnclipped, `${context}: unclipped body.scrollWidth`).toBeLessThanOrEqual(result.cw)
    expect(result.offenders, `${context}: overflowing elements`).toEqual([])
  }

  test('the front page does not scroll sideways and the masthead stays sticky', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('home-loading')).toBeHidden()
    await expectNoHorizontalOverflow(page, 'home')

    // Scrolling down keeps the sticky masthead pinned at y = 0.
    await page.evaluate(() => window.scrollTo(0, 400))
    const top = await page.getByTestId('masthead').evaluate((el) => el.getBoundingClientRect().top)
    expect(Math.abs(top), 'sticky masthead stays pinned to top').toBeLessThanOrEqual(1)
  })

  test('the top stories feed does not scroll sideways', async ({ page }) => {
    await page.goto('/top')
    await expect(page.getByTestId('top-page')).toBeVisible()
    await expectNoHorizontalOverflow(page, 'top')
  })

  test('the latest feed does not scroll sideways', async ({ page }) => {
    await page.goto('/latest')
    await expect(page.getByTestId('latest-page')).toBeVisible()
    await expectNoHorizontalOverflow(page, 'latest')
  })

  test('article, search, glossary and masthead search panel have no horizontal overflow at 390px', async ({ page }) => {
    const labs = await demoLabArticles(page.request)
    const labId = labs[0].id

    // Article page: inject an unbroken long URL into a segment to guard against live URL overflow.
    await page.route(`**/api/articles/${labId}`, async (route) => {
      const response = await route.fetch()
      const doc = await response.json()
      if (Array.isArray(doc.segments) && doc.segments.length > 0) {
        doc.segments[0].text_en = `${doc.segments[0].text_en ?? ''} https://example.test/very/long/unbroken/path/with/many/segments/2137276318526148657`
      }
      await route.fulfill({ response, json: doc })
    })
    await page.goto(`/a/${labId}`)
    await expect(page.getByTestId('article-page')).toBeVisible()
    await showChineseHighlights(page)
    await expectNoHorizontalOverflow(page, 'article')

    // Tap the rightmost Chinese title gloss word (if present) and confirm the tooltip clamps inside 390px.
    const titleWords = page.locator('[data-testid^="title-word-"]')
    const wordCount = await titleWords.count()
    if (wordCount > 0) {
      let rightmostIdx = 0
      let rightmostX = -1
      for (let i = 0; i < wordCount; i++) {
        const box = await titleWords.nth(i).boundingBox()
        if (box && box.x + box.width > rightmostX) {
          rightmostX = box.x + box.width
          rightmostIdx = i
        }
      }
      await titleWords.nth(rightmostIdx).click()
      await expectNoHorizontalOverflow(page, 'article title gloss popover')
    }

    // Search results page.
    await page.goto(`/search?q=${encodeURIComponent('算力')}`)
    await expect(page.getByTestId('search-results')).toBeVisible()
    await expectNoHorizontalOverflow(page, 'search')

    // Glossary cards, list, and a 5-character entry headword (guards against nowrap 88px overflow).
    await page.goto('/glossary')
    await expect(page.getByTestId('glossary-page')).toBeVisible()
    await expectNoHorizontalOverflow(page, 'glossary cards')
    await page.getByTestId('glossary-view-list').click()
    await expect(page.getByTestId('glossary-list')).toBeVisible()
    await expectNoHorizontalOverflow(page, 'glossary list')

    const glossRes = await page.request.get('/api/glossary?limit=100')
    const glossItems = ((await glossRes.json()).items ?? []) as { id: string; simplified: string }[]
    const longEntry = glossItems.find((g) => Array.from(g.simplified).length >= 4) ?? glossItems[0]
    expect(longEntry, 'seeded glossary has entries').toBeTruthy()
    await page.goto(`/glossary/${longEntry.id}`)
    await expect(page.getByTestId('glossary-entry')).toBeVisible()
    await expectNoHorizontalOverflow(page, `glossary entry (${longEntry.simplified})`)

    // Masthead search panel (empty query + active results).
    await page.goto('/')
    await expect(page.getByTestId('home-loading')).toBeHidden()
    await page.getByTestId('inline-search-icon').click()
    await expect(page.getByTestId('inline-search-dropdown')).toBeVisible()
    await expectNoHorizontalOverflow(page, 'masthead search panel (empty)')
    await page.getByTestId('inline-search-input').fill('算力')
    await expect(page.getByTestId('inline-search-tabs')).toBeVisible()
    await expectNoHorizontalOverflow(page, 'masthead search panel (query)')
  })
})

test.describe('tablet width (768x1024)', () => {
  test.use({ viewport: { width: 768, height: 1024 } })

  test('the home top stacks the pick above the side column', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('home-loading')).toBeHidden()
    await expect(page.getByTestId('top-pick')).toBeVisible()
    await expect(page.getByTestId('word-of-day-compact')).toBeVisible()
    await expect(page.getByTestId('word-of-day-tall')).toBeHidden()
    await expect(page.getByTestId('trending-rail')).toBeVisible()
  })

  // Regression guard: the feed filter selects used to overflow sideways at 768px.
  test('the latest feed does not scroll sideways', async ({ page }) => {
    await page.goto('/latest')
    await expect(page.getByTestId('latest-page')).toBeVisible()
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })

  test('the top stories feed does not scroll sideways', async ({ page }) => {
    await page.goto('/top')
    await expect(page.getByTestId('top-page')).toBeVisible()
    const widths = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }))
    expect(widths.scrollWidth).toBeLessThanOrEqual(widths.innerWidth)
  })
})
