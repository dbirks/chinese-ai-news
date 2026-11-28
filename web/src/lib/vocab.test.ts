// Saved vocabulary store (SAVE-01/03/05, AC-18): localStorage, versioned, idempotent, sync-safe.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import {
  isAvailable,
  isSaved,
  list,
  read,
  remove,
  save,
  subscribe,
  useSaved,
  VocabUnavailableError,
  VOCAB_EVENT,
  VOCAB_STORAGE_KEY,
  VOCAB_UNAVAILABLE_MESSAGE,
  type SaveInput,
} from './vocab'

const neijuan: SaveInput = {
  id: 'gl_neijuan',
  surface: '内卷',
  pinyin: 'nèijuǎn',
  english: 'excessive or self-defeating competition',
  sense_id: 'gl_neijuan_s1',
  article_id: 'sample-2002',
}

beforeEach(() => {
  localStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('vocab store', () => {
  it('saves a canonical entry with encounter metadata', () => {
    expect(isSaved(neijuan.id)).toBe(false)
    save(neijuan)
    expect(isSaved(neijuan.id)).toBe(true)
    const items = list()
    expect(items).toHaveLength(1)
    expect(items[0]).toMatchObject({
      id: 'gl_neijuan',
      surface: '内卷',
      pinyin: 'nèijuǎn',
      english: 'excessive or self-defeating competition',
      sense_id: 'gl_neijuan_s1',
      article_id: 'sample-2002',
    })
    expect(Number.isNaN(Date.parse(items[0].saved_at))).toBe(false)
    const doc = JSON.parse(localStorage.getItem(VOCAB_STORAGE_KEY) ?? '{}')
    expect(doc.version).toBe(1)
  })

  it('repeated saves are idempotent: one row, first saved_at kept (SAVE-01)', () => {
    save(neijuan)
    const first = list()[0].saved_at
    save({ ...neijuan, english: 'self-defeating competition' })
    expect(list()).toHaveLength(1)
    expect(list()[0].saved_at).toBe(first)
    // a later card may enrich the encounter metadata, it never forks a second row
    save({ ...neijuan, english: 'self-defeating competition', sense_id: 'gl_neijuan_s2' })
    const items = list()
    expect(items).toHaveLength(1)
    expect(items[0].saved_at).toBe(first)
    expect(items[0].english).toBe('self-defeating competition')
    expect(items[0].sense_id).toBe('gl_neijuan_s2')
  })

  it('unsaves and stays quiet when removing something never saved', () => {
    save(neijuan)
    remove(neijuan.id)
    expect(isSaved(neijuan.id)).toBe(false)
    expect(() => remove('gl_never')).not.toThrow()
    expect(list()).toEqual([])
  })

  it('notifies subscribers on our own change and on other tabs (cain:vocab + storage)', () => {
    const fn = vi.fn()
    const unsubscribe = subscribe(fn)
    save(neijuan)
    expect(fn).toHaveBeenCalledTimes(1)
    window.dispatchEvent(new StorageEvent('storage', { key: VOCAB_STORAGE_KEY }))
    expect(fn).toHaveBeenCalledTimes(2)
    window.dispatchEvent(new StorageEvent('storage', { key: 'something.else' }))
    expect(fn).toHaveBeenCalledTimes(2)
    window.dispatchEvent(new Event(VOCAB_EVENT))
    expect(fn).toHaveBeenCalledTimes(3)
    unsubscribe()
    remove(neijuan.id)
    expect(fn).toHaveBeenCalledTimes(3)
  })

  it('reads never throw on corrupt or foreign-version documents (migration hook)', () => {
    localStorage.setItem(VOCAB_STORAGE_KEY, 'not json at all')
    expect(list()).toEqual([])
    expect(() => read()).not.toThrow()

    localStorage.setItem(VOCAB_STORAGE_KEY, JSON.stringify({ version: 99, entries: { gl_x: { saved_at: '2026-01-01T00:00:00Z', surface: '示例' } } }))
    expect(list()).toEqual([{ id: 'gl_x', saved_at: '2026-01-01T00:00:00Z', surface: '示例' }])

    localStorage.setItem(VOCAB_STORAGE_KEY, JSON.stringify({ version: 99, entries: 'garbage' }))
    expect(list()).toEqual([])

    localStorage.setItem(VOCAB_STORAGE_KEY, JSON.stringify({ entries: { gl_bad: { no_saved_at: true }, gl_ok: { saved_at: '2026-01-02T00:00:00Z', pinyin: 42 } } }))
    expect(list()).toEqual([{ id: 'gl_ok', saved_at: '2026-01-02T00:00:00Z' }])
  })

  it('reports unavailable storage instead of pretending the save worked (AC-18)', () => {
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('QuotaExceededError')
    })
    expect(isAvailable()).toBe(false)
    expect(() => save(neijuan)).toThrow(VocabUnavailableError)
    expect(() => save(neijuan)).toThrow(VOCAB_UNAVAILABLE_MESSAGE)
    spy.mockRestore()
    expect(isAvailable()).toBe(true)
    expect(() => save(neijuan)).not.toThrow()
  })

  it('useSaved reflects saves made by any component and reports errors', () => {
    const a = renderHook(() => useSaved(neijuan.id))
    const b = renderHook(() => useSaved(neijuan.id))
    expect(a.result.current[0]).toBe(false)

    act(() => a.result.current[1](neijuan))
    expect(a.result.current[0]).toBe(true)
    expect(b.result.current[0]).toBe(true)
    expect(list()).toHaveLength(1)

    act(() => b.result.current[1]())
    expect(a.result.current[0]).toBe(false)
    expect(b.result.current[0]).toBe(false)
    expect(list()).toHaveLength(0)
  })

  it('useSaved surfaces the storage limitation without crashing', () => {
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    const hook = renderHook(() => useSaved(neijuan.id))
    act(() => hook.result.current[1](neijuan))
    expect(hook.result.current[0]).toBe(false)
    expect(hook.result.current[2]).toBe(VOCAB_UNAVAILABLE_MESSAGE)
    spy.mockRestore()
  })
})
