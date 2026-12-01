// Masthead inline search (D-032 handoff §2): the old "Search" link is gone — the bar carries a
// combobox that opens on focus or `/`, offers chips while the query is empty, then live Glossary and
// Stories groups, Enter for the full results page, Esc to close, and an honest no-matches line.
// Run at desktop (1280) and phone (390) width: the phone field floats over the masthead title.
import { expect, test, type Locator, type Page } from '@playwright/test'

/** A seeded glossary term that the demo corpus also has stories about. */
const TERM = '算力'
/** Toneless pinyin for the same term (matched on glossary_entries.pinyin_plain). */
const PINYIN = 'suanli'
/** Something no entry, story or name contains. */
const NONSENSE = 'zzqxwv'

const CHIPS = ['生态', '推理', 'open weights', 'suanli']
/** The empty-state label is uppercased by CSS, so match it case-insensitively. */
const EMPTY_LABEL = /try a chinese term, its pinyin, or english/i

interface SearchApi {
  items: { id: string; title_en: string }[]
  glossary: { id: string; simplified: string; pinyin: string }[]
}

async function searchApi(page: Page, q: string): Promise<SearchApi> {
  return (await page.request.get(`/api/search?q=${encodeURIComponent(q)}`)).json() as unknown as SearchApi
}

const dropdown = (page: Page): Locator => page.getByTestId('inline-search-dropdown')
const input = (page: Page): Locator => page.getByTestId('inline-search-input')

/** Geometry of a testid (and of the field's pill, which is the input's parent). */
async function boxes(page: Page, ids: string[]): Promise<Record<string, { top: number; left: number; width: number; height: number; bottom: number; right: number }>> {
  return page.evaluate((testIds) => {
    const out: Record<string, { top: number; left: number; width: number; height: number; bottom: number; right: number }> = {}
    for (const id of testIds) {
      const el = document.querySelector(`[data-testid="${id}"]`) as HTMLElement
      const r = el.getBoundingClientRect()
      out[id] = { top: r.top, left: r.left, width: r.width, height: r.height, bottom: r.bottom, right: r.right }
    }
    return out
  }, ids)
}

async function fieldBox(page: Page) {
  return page.evaluate(() => {
    const el = document.querySelector('[data-testid="inline-search-input"]') as HTMLElement
    const r = (el.parentElement as HTMLElement).getBoundingClientRect()
    return { top: r.top, left: r.left, width: r.width, height: r.height, bottom: r.bottom, right: r.right }
  })
}

/** Waits until the debounced (150ms) live search has answered with rows, or with a stated reason. */
async function settled(page: Page): Promise<void> {
  await expect
    .poll(
      async () =>
        (await dropdown(page).getByRole('option').count()) +
        (await page.getByTestId('inline-search-no-results').count()) +
        (await page.getByTestId('inline-search-error').count()),
      'the dropdown must answer with rows, a no-matches line or an error line',
    )
    .toBeGreaterThan(0)
}

/**
 * Puts a query in the field and waits for the answer.
 *
 * ASCII goes in keystroke by keystroke (that is the typing path). CJK goes in with fill(): per-key
 * insertion into the controlled input lands each character at the start, so "算力" would end up as
 * "力算" — a harness artifact (a reader commits one IME string), not something to assert on.
 */
async function typeQuery(page: Page, q: string): Promise<void> {
  if (/^[\x00-\x7F]+$/.test(q)) await input(page).pressSequentially(q, { delay: 20 })
  else await input(page).fill(q)
  await expect(dropdown(page)).toBeVisible()
  await settled(page)
}

for (const size of [
  { width: 1280, height: 900 },
  { width: 390, height: 844 },
]) {
  test.describe(`inline search at ${size.width}px`, () => {
    test.use({ viewport: { width: size.width, height: size.height } })

    test.beforeEach(async ({ page }) => {
      await page.goto('/')
      await expect(page.getByTestId('home-loading')).toBeHidden()
    })

    test('focus opens the dropdown and offers the empty-query chips', async ({ page }) => {
      await expect(dropdown(page)).toHaveCount(0)
      await expect(input(page)).toHaveAttribute('aria-expanded', 'false')

      // The page-level shortcut, from the body — no click needed.
      await page.keyboard.press('/')
      await expect(input(page)).toHaveAttribute('aria-expanded', 'true')
      await expect(dropdown(page)).toBeVisible()
      await expect(dropdown(page)).toContainText(EMPTY_LABEL)
      for (const chip of CHIPS) {
        await expect(page.getByTestId(`inline-search-chip-${chip}`)).toBeVisible()
      }

      // Combobox contract: expanded, controlling a listbox.
      const controls = await input(page).getAttribute('aria-controls')
      expect(controls, 'the combobox names the listbox it controls').toBeTruthy()
      // The listbox is a child of the panel (chips, messages and the footer sit outside it, for axe).
      await expect(dropdown(page).locator(`[id="${controls}"]`)).toHaveAttribute('role', 'listbox')

      // The footer explains both keys.
      await expect(dropdown(page)).toContainText(/See all results/)
      await expect(dropdown(page)).toContainText(/Esc to close/)

      // A chip fills the query instead of navigating anywhere.
      await page.getByTestId(`inline-search-chip-${PINYIN}`).click()
      await expect(input(page)).toHaveValue(PINYIN)
      await expect(page).toHaveURL(/\/$/)
    })

    test('a seeded term shows the Glossary group first, then Stories', async ({ page }) => {
      const api = await searchApi(page, TERM)
      expect(api.glossary.length, 'the glossary seed has an entry for the term').toBeGreaterThan(0)
      expect(api.items.length, 'the demo corpus has a published story mentioning the term').toBeGreaterThan(0)

      await input(page).click()
      await typeQuery(page, TERM)

      const groups = await dropdown(page)
        .locator('p')
        .filter({ hasText: /^(glossary|stories)$/i })
        .evaluateAll((els) =>
          els.map((e) => ({ text: (e.textContent ?? '').trim().toLowerCase(), top: e.getBoundingClientRect().top })),
        )
      expect(groups.map((g) => g.text), 'glossary hits first, then stories').toEqual(['Glossary', 'Stories'].map((s) => s.toLowerCase()))
      expect(groups[1].top).toBeGreaterThan(groups[0].top)

      // The rows are what the API returned, capped at 3 glossary + 4 stories.
      for (const entry of api.glossary.slice(0, 3)) {
        const row = page.getByTestId(`inline-search-glossary-${entry.id}`)
        await expect(row).toBeVisible()
        await expect(row).toContainText(entry.simplified)
        await expect(row).toContainText(entry.pinyin)
      }
      for (const hit of api.items.slice(0, 4)) {
        await expect(page.getByTestId(`inline-search-story-${hit.id}`)).toContainText(hit.title_en)
      }
      await expect(dropdown(page).getByRole('option')).toHaveCount(
        Math.min(3, api.glossary.length) + Math.min(4, api.items.length),
      )
    })

    test('pinyin without tones reaches the term', async ({ page }) => {
      const api = await searchApi(page, PINYIN)
      expect(api.glossary.length, 'the toneless pinyin reaches the glossary').toBeGreaterThan(0)

      await input(page).click()
      await typeQuery(page, PINYIN)

      const first = page.getByTestId(`inline-search-glossary-${api.glossary[0].id}`)
      await expect(first).toBeVisible()
      await expect(first).toContainText(api.glossary[0].simplified)
      await expect(first).toContainText(api.glossary[0].pinyin)
    })

    test('↑/↓ walks the rows and Enter opens the selected one', async ({ page }) => {
      const api = await searchApi(page, TERM)
      await input(page).click()
      await typeQuery(page, TERM)

      await page.keyboard.press('ArrowDown')
      const activeId = await input(page).getAttribute('aria-activedescendant')
      expect(activeId, 'the combobox points at its active option').toBeTruthy()
      const active = page.locator(`[id="${activeId}"]`)
      await expect(active).toHaveAttribute('role', 'option')
      await expect(active).toHaveAttribute('aria-selected', 'true')

      await page.keyboard.press('Enter')
      expect(api.glossary[0], 'the first option is the glossary row').toBeTruthy()
      await expect(page).toHaveURL(new RegExp(`/glossary/${api.glossary[0].id}$`))
      await expect(page.getByTestId('glossary-entry')).toBeVisible()
    })

    test('Enter with nothing selected goes to the full results page', async ({ page }) => {
      await input(page).click()
      await typeQuery(page, TERM)
      await page.keyboard.press('Enter')

      await expect(page).toHaveURL(/\/search\?q=/)
      expect(new URL(page.url()).searchParams.get('q'), 'the query is carried to /search').toBe(TERM)
      await expect(page.getByTestId('search-page')).toBeVisible()
      await expect(page.getByTestId('search-results')).toBeVisible()
      await expect(dropdown(page), 'the dropdown did not leak into the results page').toHaveCount(0)
    })

    test('Esc closes the field, and reopening starts clean', async ({ page }) => {
      await input(page).click()
      await typeQuery(page, TERM)
      await page.keyboard.press('Escape')

      await expect(dropdown(page)).toHaveCount(0)
      await expect(input(page)).toHaveAttribute('aria-expanded', 'false')
      await expect(input(page)).not.toBeFocused()

      await input(page).click()
      await expect(input(page)).toHaveValue('')
      await expect(dropdown(page)).toContainText(EMPTY_LABEL)
    })

    test('a nonsense query says so instead of inventing results', async ({ page }) => {
      await input(page).click()
      await typeQuery(page, NONSENSE)

      const note = page.getByTestId('inline-search-no-results')
      await expect(note).toBeVisible()
      await expect(note).toContainText(new RegExp(`No matches for .{0,3}${NONSENSE}`, 's'))
      await expect(dropdown(page).getByRole('option')).toHaveCount(0)
    })

    test('a click outside closes it', async ({ page }) => {
      await input(page).click()
      await typeQuery(page, TERM)

      // A point in the page body that belongs to no link, button or dropdown row.
      const spot = await page.evaluate(() => {
        for (let y = 120; y < Math.min(800, window.innerHeight - 10); y += 10) {
          const el = document.elementFromPoint(Math.round(window.innerWidth / 2), y)
          if (el && !el.closest('a, button, [data-testid="inline-search-dropdown"], [role="search"]')) {
            return { x: Math.round(window.innerWidth / 2), y }
          }
        }
        return null
      })
      expect(spot, 'found no neutral spot to click').not.toBeNull()

      await page.mouse.click(spot!.x, spot!.y)
      await expect(dropdown(page)).toHaveCount(0)
    })

    test('the field geometry follows the design', async ({ page }) => {
      const closed = await fieldBox(page)
      if (size.width >= 700) {
        // Desktop: a 112×32 pill, right-aligned in the bar.
        expect(Math.abs(closed.width - 112)).toBeLessThanOrEqual(1)
      } else {
        // Phone: a 32px icon button.
        expect(Math.abs(closed.width - 32)).toBeLessThanOrEqual(1)
      }
      expect(Math.abs(closed.height - 32)).toBeLessThanOrEqual(1)

      await input(page).click()
      await expect(dropdown(page)).toBeVisible()
      await expect(page.getByTestId('inline-search-esc')).toBeVisible()
      // The field animates open (width .25s), so poll until it settles at its design width: 440px on
      // desktop, the full row-1 slot (366px at 390) on a phone.
      const openWidth = size.width >= 700 ? 440 : 366
      await expect
        .poll(async () => (await fieldBox(page)).width, `the open field settles at ${openWidth}px @ ${size.width}px`)
        .toBeGreaterThan(openWidth - 2)
      const open = await fieldBox(page)
      expect(Math.abs(open.width - openWidth)).toBeLessThanOrEqual(2)

      // The dropdown hangs under the field: right-aligned on desktop, field-wide on phone.
      const geo = await boxes(page, ['inline-search-dropdown'])
      const drop = geo['inline-search-dropdown']
      expect(drop.top).toBeGreaterThan(open.bottom)
      if (size.width >= 700) {
        expect(Math.abs(drop.right - open.right)).toBeLessThanOrEqual(2)
        expect(Math.abs(drop.width - 520)).toBeLessThanOrEqual(2)
      } else {
        expect(Math.abs(drop.left - open.left)).toBeLessThanOrEqual(2)
        expect(Math.abs(drop.width - open.width)).toBeLessThanOrEqual(2)
      }
    })

    // Regression guard: pressing a row must not blur-close the panel before the click lands.
    test('tapping a glossary row opens that entry', async ({ page }) => {
      const api = await searchApi(page, TERM)
      await input(page).click()
      await typeQuery(page, TERM)
      await page.getByTestId(`inline-search-glossary-${api.glossary[0].id}`).click()

      await expect(page).toHaveURL(new RegExp(`/glossary/${api.glossary[0].id}$`))
      await expect(page.getByTestId('glossary-entry')).toBeVisible()
      await expect(dropdown(page)).toHaveCount(0)
    })
  })
}
