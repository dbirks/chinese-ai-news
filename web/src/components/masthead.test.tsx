// Masthead structure only (D-032 §1): six tabs, active tab, no word of the day, section stripe.
// Pixel checks are done with screenshots, not here.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { Layout } from './Layout'

// InlineSearch queries through api/feeds; stub it so no test ever reaches the network.
const search = vi.hoisted(() => vi.fn())
vi.mock('../api/feeds', () => ({ search }))

const LABELS = ['Top', 'Latest', 'Voices', 'Trending', 'Glossary', 'Saved']

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function renderMasthead(path = '/latest') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/" element={<Layout />}>
          <Route index element={<p>home</p>} />
          <Route path="latest" element={<p>latest</p>} />
          <Route path="voices" element={<p>voices</p>} />
          <Route path="trending" element={<p>trending</p>} />
          <Route path="glossary" element={<p>glossary</p>} />
          <Route path="saved" element={<p>saved</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

describe('masthead', () => {
  it('renders the six main tabs with their labels', () => {
    renderMasthead()
    const nav = screen.getByTestId('nav')
    for (const label of LABELS) {
      expect(withinNav(nav, label)).toBeTruthy()
    }
    expect(nav.querySelectorAll('a')).toHaveLength(6)
    expect(screen.getByRole('link', { name: 'Chinese AI News' })).toBeTruthy()
  })

  it('marks the current route active (class + aria-current) and nothing else', () => {
    renderMasthead('/latest')
    const nav = screen.getByTestId('nav')
    const active = screen.getAllByRole('link', { name: 'Latest' }).find((l) => nav.contains(l))!
    expect(active.getAttribute('aria-current')).toBe('page')
    expect(active.className).toBeTruthy()
    expect(active.className).not.toContain('undefined')
    for (const label of LABELS.filter((l) => l !== 'Latest')) {
      const link = withinNav(nav, label)
      expect(link.className).toBe('')
      expect(link.getAttribute('aria-current')).toBeNull()
    }
  })

  it('drops the word of the day from the header', () => {
    renderMasthead()
    const header = screen.getByTestId('masthead')
    expect(header.textContent).not.toMatch(/word of the day/i)
    expect(header.querySelector('[data-testid="word-of-day"]')).toBeNull()
    expect(header.querySelectorAll('[data-testid^="word-of-day"]')).toHaveLength(0)
  })

  it('renders the 3px section stripe as a header child', () => {
    renderMasthead()
    const stripe = screen.getByTestId('masthead-stripe')
    expect(stripe.parentElement).toBe(screen.getByTestId('masthead'))
  })
})

function withinNav(nav: HTMLElement, label: string): HTMLAnchorElement {
  const link = Array.from(nav.querySelectorAll('a')).find((a) => a.textContent === label)
  if (!link) throw new Error(`nav link "${label}" not found`)
  return link
}
