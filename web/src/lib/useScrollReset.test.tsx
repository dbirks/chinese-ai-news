import { act, render } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { useScrollReset } from './useScrollReset'

let go: ReturnType<typeof useNavigate>
function Shell() {
  useScrollReset()
  go = useNavigate()
  return null
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="*" element={<Shell />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('useScrollReset', () => {
  it('scrolls to the top when a link opens another page', () => {
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    renderAt('/a/one')
    scrollTo.mockClear()
    act(() => go('/a/two'))
    expect(scrollTo).toHaveBeenCalledWith(0, 0)
    scrollTo.mockRestore()
  })

  it('keeps the place for filter changes, hash links and back/forward', () => {
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    renderAt('/latest')
    scrollTo.mockClear()
    act(() => go('/latest?section=voices'))
    act(() => go('/a/two#seg-s3'))
    act(() => go(-1))
    expect(scrollTo).not.toHaveBeenCalled()
    scrollTo.mockRestore()
  })
})
