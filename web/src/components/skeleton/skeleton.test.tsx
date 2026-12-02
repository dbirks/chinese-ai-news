// Shared skeleton primitives (D-036 §4): 150ms delay hook, SkeletonBar sizing, and feed-page skeletons.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { SkeletonBar, useDelayedFlag } from './index'
import { FeedState } from '../feed/LoadMore'
import { VoicesPage } from '../../pages/VoicesPage'
import { TopPage } from '../../pages/TopPage'
import { SearchPage } from '../../pages/SearchPage'

const feedsApi = vi.hoisted(() => ({
  getVoices: vi.fn(),
  getRanked: vi.fn(),
  search: vi.fn(),
}))
vi.mock('../../api/feeds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/feeds')>()),
  ...feedsApi,
}))

function FlagProbe({ active, delay = 150 }: { active: boolean; delay?: number }) {
  const show = useDelayedFlag(active, delay)
  return <div data-testid="flag">{show ? 'shown' : 'hidden'}</div>
}

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('useDelayedFlag', () => {
  it('stays false before 150ms and turns true at 150ms', () => {
    vi.useFakeTimers()
    render(<FlagProbe active />)
    expect(screen.getByTestId('flag').textContent).toBe('hidden')

    act(() => {
      vi.advanceTimersByTime(149)
    })
    expect(screen.getByTestId('flag').textContent).toBe('hidden')

    act(() => {
      vi.advanceTimersByTime(1)
    })
    expect(screen.getByTestId('flag').textContent).toBe('shown')
  })

  it('cancels the timer when loading finishes early and resets for the next load', () => {
    vi.useFakeTimers()
    const { rerender } = render(<FlagProbe active />)

    act(() => {
      vi.advanceTimersByTime(100)
    })
    expect(screen.getByTestId('flag').textContent).toBe('hidden')

    // Fast load finishes before 150ms.
    rerender(<FlagProbe active={false} />)
    act(() => {
      vi.advanceTimersByTime(100)
    })
    expect(screen.getByTestId('flag').textContent).toBe('hidden')

    // A subsequent load waits a full fresh 150ms.
    rerender(<FlagProbe active />)
    act(() => {
      vi.advanceTimersByTime(100)
    })
    expect(screen.getByTestId('flag').textContent).toBe('hidden')
    act(() => {
      vi.advanceTimersByTime(50)
    })
    expect(screen.getByTestId('flag').textContent).toBe('shown')
  })

  it('clears immediately when active becomes false', () => {
    vi.useFakeTimers()
    const { rerender } = render(<FlagProbe active />)
    act(() => {
      vi.advanceTimersByTime(150)
    })
    expect(screen.getByTestId('flag').textContent).toBe('shown')

    rerender(<FlagProbe active={false} />)
    expect(screen.getByTestId('flag').textContent).toBe('hidden')
  })
})

describe('SkeletonBar', () => {
  it('sets line-box metrics and dark-surface variant', () => {
    const { container } = render(
      <>
        <SkeletonBar width="80%" fontSize={18} lineHeight={1.25} />
        <SkeletonBar width={120} fontSize={14} lineHeight={1.5} onDark />
      </>,
    )
    const lines = container.querySelectorAll('span[aria-hidden="true"]')
    expect(lines).toHaveLength(2)
    expect((lines[0] as HTMLElement).style.width).toBe('80%')
    expect((lines[0] as HTMLElement).style.getPropertyValue('--sk-fs-prop')).toBe('18px')
    expect((lines[0] as HTMLElement).style.getPropertyValue('--sk-lh-prop')).toBe('1.25')
    expect(lines[1].className).toContain('onDark')
    expect((lines[1] as HTMLElement).style.width).toBe('120px')
  })
})

describe('feed page skeletons after 150ms', () => {
  it('FeedState hides skeleton before 150ms and renders it after 150ms', () => {
    vi.useFakeTimers()
    render(
      <FeedState loading error={false} onRetry={() => {}}>
        <div>ready</div>
      </FeedState>,
    )
    expect(screen.queryByTestId('feed-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(150)
    })
    expect(screen.getByTestId('feed-loading')).toBeTruthy()
  })

  it('/voices renders the voice-card grid skeleton after 150ms (black band at once)', () => {
    vi.useFakeTimers()
    feedsApi.getVoices.mockImplementation(() => new Promise(() => {}))
    render(
      <MemoryRouter initialEntries={['/voices']}>
        <Routes>
          <Route path="/voices" element={<VoicesPage />} />
        </Routes>
      </MemoryRouter>,
    )
    expect(screen.getByTestId('page-band')).toBeTruthy()
    expect(screen.queryByTestId('feed-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(150)
    })
    const sk = screen.getByTestId('feed-loading')
    expect(sk.className).toContain('grid')
    expect(sk.querySelectorAll('[class*="skeletonCard"]')).toHaveLength(6)
  })

  it('/top renders the story-list skeleton after 150ms (black band at once)', () => {
    vi.useFakeTimers()
    feedsApi.getRanked.mockImplementation(() => new Promise(() => {}))
    render(
      <MemoryRouter initialEntries={['/top']}>
        <Routes>
          <Route path="/top" element={<TopPage />} />
        </Routes>
      </MemoryRouter>,
    )
    expect(screen.getByTestId('page-band')).toBeTruthy()
    expect(screen.queryByTestId('feed-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(150)
    })
    const sk = screen.getByTestId('feed-loading')
    expect(sk.querySelectorAll('[class*="row"]').length).toBeGreaterThan(0)
  })

  it('/search?q= renders the story-list skeleton after 150ms', () => {
    vi.useFakeTimers()
    feedsApi.search.mockImplementation(() => new Promise(() => {}))
    render(
      <MemoryRouter initialEntries={['/search?q=ai']}>
        <Routes>
          <Route path="/search" element={<SearchPage />} />
        </Routes>
      </MemoryRouter>,
    )
    expect(screen.queryByTestId('feed-loading')).toBeNull()

    act(() => {
      vi.advanceTimersByTime(150)
    })
    const sk = screen.getByTestId('feed-loading')
    expect(sk.querySelectorAll('[class*="row"]').length).toBeGreaterThan(0)
  })
})
