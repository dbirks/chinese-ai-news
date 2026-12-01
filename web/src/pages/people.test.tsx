// /people/:id (ENT-04, D-033 §People): the black band with the licence-checked photo (or a dithered
// initials block — never a fake "photo" label), the name in both scripts, the newest role and an honest
// review note; then the articles, the summarised background with its source, and the role history.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { StoryCard } from '../api/types'
import { ApiError } from '../api/client'
import personJson from '../api/fixtures/person.json'
import type { PersonProfile } from '../api/feeds'
import {
  PeoplePage,
  headlineRole,
  initials,
  monthYear,
  orderedRoles,
  reviewNote,
  roleLine,
} from './PeoplePage'

const api = vi.hoisted(() => ({ getPerson: vi.fn() }))
vi.mock('../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/feeds')>()),
  ...api,
}))

const fixture = personJson as unknown as PersonProfile

function person(over: Partial<PersonProfile> = {}): PersonProfile {
  return { ...JSON.parse(JSON.stringify(fixture)) as PersonProfile, ...over }
}

const story = (id: string, over: Partial<StoryCard> = {}): StoryCard =>
  ({
    id,
    title_en: `Sample story ${id}`,
    title_zh: null,
    source: { id: 'example-lab', name: 'Example Lab Blog', name_zh: null, source_type: 'blog', homepage: 'https://example.org' },
    author: null,
    forms: ['news'],
    section: 'models_research',
    topics: [],
    published_at: '2026-11-28T10:00:00Z',
    discovered_at: '2026-11-28T10:05:00Z',
    is_archival: false,
    teaser: ['Sample bullet.'],
    mode: 'full',
    original_url: 'https://example.org/sample',
    why_selected: null,
    score: null,
    dither_seed: 2,
    ...over,
  }) satisfies StoryCard

function renderAt(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/people/:id" element={<PeoplePage />} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  api.getPerson.mockResolvedValue(person())
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('profile helpers', () => {
  it('words a month-year only from a date it actually has', () => {
    expect(monthYear('2026-06-01')).toBe('Jun 2026')
    expect(monthYear('2026-06-01T18:00:00Z')).toBe('Jun 2026')
    expect(monthYear(null)).toBeNull()
    expect(monthYear('')).toBeNull()
    expect(monthYear('sometime in 2026')).toBeNull()
    expect(monthYear('2026-13-01')).toBeNull()
  })

  it('orders roles newest-first, undated ones last', () => {
    const roles = [
      { role: 'Researcher', org: 'Sample University', as_of: '2018-09-02', source_url: null },
      { role: 'Founder & CEO', org: 'Example Lab', as_of: '2026-06-01', source_url: null },
      { role: 'author', org: null, as_of: null, source_url: null },
      { role: 'Chief scientist', org: 'Example Lab', as_of: '2023-04-15', source_url: null },
    ]
    expect(orderedRoles(roles).map((r) => r.role)).toEqual([
      'Founder & CEO',
      'Chief scientist',
      'Researcher',
      'author',
    ])
  })

  it('words one role line the way the band shows it', () => {
    expect(roleLine({ role: 'Founder & CEO', org: 'Example Lab', as_of: '2026-06-01', source_url: null })).toBe(
      'Founder & CEO, Example Lab · as of Jun 2026',
    )
    expect(roleLine({ role: 'commenter', org: null, as_of: null, source_url: null })).toBe('commenter')
  })

  it('takes the headline role from the profile, else the context note, else nothing', () => {
    expect(headlineRole(person())).toBe('Founder & CEO, Example Lab · as of Jun 2026')
    expect(headlineRole(person({ roles: [], context_note: 'Quoted in the sample column.' }))).toBe(
      'Quoted in the sample column.',
    )
    expect(headlineRole(person({ roles: [], context_note: null }))).toBeNull()
  })

  it('takes initials from the English name, or the first Chinese glyph', () => {
    expect(initials(person({ name_en: 'Sample Person', name_zh: '样例人物' }))).toBe('SP')
    expect(initials(person({ name_en: null, name_zh: '样例人物' }))).toBe('样')
    expect(initials(person({ name_en: null, name_zh: null }))).toBe('')
  })

  it('says what an unapproved profile is, and nothing once an editor approved it', () => {
    expect(reviewNote('approved')).toBeNull()
    expect(reviewNote('unreviewed')).toBe('Not yet reviewed by an editor')
    expect(reviewNote('auto')).toBe('Not yet reviewed by an editor')
    expect(reviewNote('ambiguous')).toBe('Not yet reviewed by an editor · status: ambiguous')
    expect(reviewNote('retired')).toBe('This profile has been retired.')
  })
})

describe('the band', () => {
  it('shows the photo with its credit and licence, linked to the file page', async () => {
    renderAt('/people/sample-person-1')
    const img = (await screen.findByTestId('person-photo')) as HTMLImageElement
    expect(img.getAttribute('src')).toBe(fixture.photo?.url)
    const credit = screen.getByTestId('person-photo-credit')
    expect(credit.textContent).toContain('Photo: Example Lab (sample), CC BY-SA 4.0')
    expect(credit.getAttribute('href')).toBe(fixture.photo?.file_page_url)
    expect(credit.getAttribute('target')).toBe('_blank')
    expect(credit.getAttribute('rel')).toContain('noopener')
  })

  it('falls back to the dithered initials block when the photo cannot load', async () => {
    renderAt('/people/sample-person-1')
    const img = (await screen.findByTestId('person-photo')) as HTMLImageElement
    img.dispatchEvent(new Event('error', { bubbles: true }))
    await waitFor(() => expect(screen.queryByTestId('person-photo')).toBeNull())
    const block = screen.getByTestId('person-photo-placeholder')
    expect(block.textContent).toBe('SP')
    expect(block.getAttribute('aria-hidden')).toBe('true')
    // no licence line without a licence to show
    expect(screen.queryByTestId('person-photo-credit')).toBeNull()
    expect(document.body.textContent).not.toContain('photo · dithered')
  })

  it('uses the initials block straight away when there is no photo on file', async () => {
    api.getPerson.mockResolvedValue(person({ photo: null }))
    renderAt('/people/sample-person-1')
    await screen.findByTestId('people-page')
    expect(screen.getByTestId('person-photo-placeholder').textContent).toBe('SP')
    expect(screen.queryByTestId('person-photo')).toBeNull()
  })

  it('names the person in both scripts, in the newest role, and states the review status', async () => {
    renderAt('/people/sample-person-1')
    const band = await screen.findByTestId('people-band')
    expect(band.querySelector('h1')?.textContent).toBe('Sample Person')
    const zh = within(band).getByText('样例人物')
    expect(zh.getAttribute('lang')).toBe('zh-Hans')
    expect(zh.getAttribute('class')).toMatch(/nameZh/)
    expect(screen.getByTestId('person-role').textContent).toBe('Founder & CEO, Example Lab · as of Jun 2026')
    expect(screen.getByTestId('person-unreviewed').textContent).toBe('Not yet reviewed by an editor')
    expect(document.querySelectorAll('h1')).toHaveLength(1)
  })

  it('keeps quiet about review once an editor approved the profile', async () => {
    api.getPerson.mockResolvedValue(person({ status: 'approved' }))
    renderAt('/people/sample-person-1')
    await screen.findByTestId('people-page')
    expect(screen.queryByTestId('person-unreviewed')).toBeNull()
  })
})

describe('the body', () => {
  it('lists the articles with a count, a section word and a link', async () => {
    api.getPerson.mockResolvedValue(
      person({ articles: [story('a1', { section: 'voices' }), story('a2')] }),
    )
    renderAt('/people/sample-person-1')
    const section = await screen.findByTestId('person-articles')
    expect(within(section).getByRole('heading', { level: 2 }).textContent).toBe('Articles · 2')
    const row = screen.getByTestId('person-article-a1')
    expect(row.textContent).toContain('voices')
    expect(row.querySelector('a')?.getAttribute('href')).toBe('/a/a1')
    expect(row.textContent).toContain('Sample bullet.')
  })

  it('says when no published article references this person', async () => {
    api.getPerson.mockResolvedValue(person({ articles: [] }))
    renderAt('/people/sample-person-1')
    const section = await screen.findByTestId('person-articles')
    expect(section.textContent).toContain('Articles · 0')
    expect(section.textContent).toContain('No published articles reference this person yet.')
  })

  it('shows the background with the page it was summarised from and the model that wrote it', async () => {
    renderAt('/people/sample-person-1')
    const section = await screen.findByTestId('person-background')
    expect(section.textContent).toContain(fixture.background?.text_en)
    const link = within(section).getByRole('link', { name: /Summarised from/ })
    expect(link.getAttribute('href')).toBe(fixture.background?.source_url)
    expect(link.textContent).toContain('Sample Person - 维基百科')
    expect(section.textContent).toContain('Written by Sample Summariser')
    // the other source pages are reachable too
    expect(within(section).getByTestId('person-bg-sources').textContent).toContain('Example Lab about page')
  })

  it('states honestly when there is no sourced background', async () => {
    api.getPerson.mockResolvedValue(person({ background: null }))
    renderAt('/people/sample-person-1')
    const section = await screen.findByTestId('person-background')
    expect(within(section).getByTestId('person-bg-empty').textContent).toBe(
      'No sourced background for this profile yet.',
    )
    expect(within(section).queryByRole('link')).toBeNull()
  })

  it('lists every role with its as-of date and its source', async () => {
    renderAt('/people/sample-person-1')
    const section = await screen.findByTestId('person-roles')
    const rows = within(section).getAllByTestId(/^person-role-\d+$/)
    expect(rows).toHaveLength(3)
    expect(rows[0].textContent).toContain('Founder & CEO, Example Lab')
    expect(rows[0].textContent).toContain('as of Jun 2026')
    expect(rows[0].querySelector('a')?.getAttribute('href')).toBe(
      'https://example.org/lab-blog/about',
    )
    expect(rows[2].textContent).toContain('Researcher, Sample University')
    // a role with no source URL never grows a link
    expect(rows[2].querySelector('a')).toBeNull()
  })

  it('says when no roles are recorded', async () => {
    api.getPerson.mockResolvedValue(person({ roles: [] }))
    renderAt('/people/sample-person-1')
    const section = await screen.findByTestId('person-roles')
    expect(section.textContent).toContain('No roles recorded yet.')
  })
})

describe('failure states', () => {
  it('shows the not-found copy for a missing profile', async () => {
    api.getPerson.mockResolvedValue(null)
    renderAt('/people/ghost')
    expect((await screen.findByTestId('people-404')).textContent).toBe(
      "We don't have a profile for this person.",
    )
  })

  it('retries after a failed load', async () => {
    api.getPerson.mockRejectedValueOnce(new ApiError(500, null))
    renderAt('/people/sample-person-1')
    await screen.findByTestId('feed-error')
    api.getPerson.mockResolvedValue(person())
    await userEvent.click(screen.getByTestId('feed-retry'))
    await waitFor(() => expect(screen.getByTestId('person-name').textContent).toBe('Sample Person'))
    expect(api.getPerson).toHaveBeenCalledTimes(2)
  })
})
