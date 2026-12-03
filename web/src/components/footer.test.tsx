// Footer (D-034 owner polish): one slim dark row — wordmark, then the Sources link. No About page, no
// notices here (they moved to /sources), so the bar must not stack into a column on a phone either.
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { Footer } from './Footer'

afterEach(cleanup)

function renderFooter() {
  return render(
    <MemoryRouter initialEntries={['/sources']}>
      <Footer />
    </MemoryRouter>,
  )
}

describe('footer', () => {
  it('is the wordmark plus the Sources and Feeds links and nothing else', () => {
    renderFooter()
    const footer = screen.getByTestId('site-footer')
    const links = Array.from(footer.querySelectorAll('a'))
    expect(links.map((a) => [a.getAttribute('href'), a.textContent])).toEqual([
      ['/', 'Chinese AI News'],
      ['/sources', 'Sources'],
      ['/feeds', 'Feeds'],
    ])
    // the About link and the notes (machine-generated disclaimer, font credit) are gone
    expect(screen.queryByText(/About/)).toBeNull()
    expect(footer.textContent).not.toMatch(/machine-generated|KingHwa|fact-checking/)
  })

  it('puts both links on one line of bar (the row itself is checked in the screenshots)', () => {
    renderFooter()
    const footer = screen.getByTestId('site-footer')
    // no stacked column any more: the bar holds the inner row and nothing else
    expect(footer.children).toHaveLength(1)
    const inner = footer.children[0]
    expect(Array.from(inner.children).map((el) => el.tagName)).toEqual(['A', 'A', 'A'])
    // the Sources link carries its own class (underlined, not colour-only: axe link-in-text-block)
    const link = screen.getByRole('link', { name: 'Sources' })
    expect(link.className).toContain('link')
  })
})
