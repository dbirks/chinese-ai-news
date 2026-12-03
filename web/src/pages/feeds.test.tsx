// /feeds lists every public feed the API serves (server/src/cain/api/syndication.py) with Atom and RSS links.
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { FeedsPage } from './FeedsPage'

afterEach(cleanup)

describe('feeds page', () => {
  it('links the site-wide feed and each section feed in Atom and RSS', () => {
    render(<MemoryRouter><FeedsPage /></MemoryRouter>)
    const hrefs = Array.from(screen.getByTestId('feeds-page').querySelectorAll('a')).map((a) => a.getAttribute('href'))
    expect(hrefs).toEqual([
      '/feed.xml', '/rss.xml',
      '/feeds/models_research.xml', '/feeds/models_research.rss',
      '/feeds/voices.xml', '/feeds/voices.rss',
      '/feeds/open_source.xml', '/feeds/open_source.rss',
      '/feeds/industry_society.xml', '/feeds/industry_society.rss',
    ])
    expect(screen.getByRole('heading', { level: 1, name: 'Feeds' })).toBeTruthy()
  })
})
