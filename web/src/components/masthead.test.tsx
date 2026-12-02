// Masthead structure (D-033 §1, six tabs since the trends page linked): tab order and the active-tab rules.
// Pixel checks are screenshots, not here.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { Layout } from './Layout'

// InlineSearch queries through api/feeds; keep the pure exports, stub the network call.
const search = vi.hoisted(() => vi.fn())
vi.mock('../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/feeds')>()),
  search,
}))

const LABELS = ['Top', 'Latest', 'Voices', 'Trends', 'Glossary', 'Saved']

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function renderMasthead(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/" element={<Layout />}>
          <Route index element={<p>home</p>} />
          <Route path="top" element={<p>top</p>} />
          <Route path="latest" element={<p>latest</p>} />
          <Route path="voices" element={<p>voices</p>} />
          <Route path="a/:id" element={<p>article</p>} />
          <Route path="trending" element={<p>trending</p>} />
          <Route path="glossary" element={<p>glossary</p>} />
          <Route path="glossary/:id" element={<p>entry</p>} />
          <Route path="saved" element={<p>saved</p>} />
          <Route path="sources" element={<p>sources</p>} />
          <Route path="people/:id" element={<p>people</p>} />
          <Route path="search" element={<p>search</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

function navLinks(): HTMLAnchorElement[] {
  return Array.from(screen.getByTestId('nav').querySelectorAll('a'))
}

function activeLabel(): string | null {
  const link = navLinks().find((a) => a.getAttribute('aria-current') === 'page')
  return link ? (link.textContent ?? null) : null
}

function linkFor(label: string): HTMLAnchorElement {
  const link = navLinks().find((a) => a.textContent === label)
  if (!link) throw new Error(`nav link "${label}" not found`)
  return link
}

describe('masthead', () => {
  it('renders exactly the six main tabs, in order, with Trends between Voices and Glossary', () => {
    renderMasthead('/latest')
    expect(navLinks().map((a) => a.textContent)).toEqual(LABELS)
    expect(within(screen.getByTestId('masthead')).getByRole('link', { name: 'Chinese AI News' })).toBeTruthy()
    expect(linkFor('Trends').getAttribute('href')).toBe('/trending')
  })

  it('marks Top active on the home page and on /top', () => {
    renderMasthead('/')
    expect(activeLabel()).toBe('Top')
    expect(linkFor('Top').className).toBeTruthy()
    cleanup()
    renderMasthead('/top')
    expect(activeLabel()).toBe('Top')
  })

  it('marks Glossary active on the index and on an entry (/glossary/:id)', () => {
    renderMasthead('/glossary')
    expect(activeLabel()).toBe('Glossary')
    cleanup()
    renderMasthead('/glossary/neijuan')
    expect(activeLabel()).toBe('Glossary')
  })

  it.each([
    ['/latest', 'Latest'],
    ['/voices', 'Voices'],
    ['/trending', 'Trends'],
    ['/saved', 'Saved'],
  ] as const)('marks only %s active as %s', (path, label) => {
    renderMasthead(path)
    expect(activeLabel()).toBe(label)
    expect(linkFor(label).className).toBeTruthy()
    for (const other of LABELS.filter((l) => l !== label)) {
      expect(linkFor(other).className).toBe('')
      expect(linkFor(other).getAttribute('aria-current')).toBeNull()
    }
  })

  it.each(['/a/chatgpt-openai', '/people/p1', '/sources', '/search'])(
    'leaves no tab active on %s',
    (path) => {
      renderMasthead(path)
      expect(activeLabel()).toBeNull()
    },
  )

  it('still shows the 3px section stripe as a header child and no word of the day', () => {
    renderMasthead('/')
    const header = screen.getByTestId('masthead')
    expect(screen.getByTestId('masthead-stripe').parentElement).toBe(header)
    expect(header.querySelector('[data-testid^="word-of-day"]')).toBeNull()
  })
})
