import { describe, expect, it } from 'vitest'
import { bylineName } from './byline'

describe('bylineName', () => {
  it('keeps names and drops URLs and email addresses', () => {
    expect(bylineName(' Sample Author ')).toBe('Sample Author')
    expect(bylineName('示例作者')).toBe('示例作者')
    expect(bylineName('https://example.test/p/author/sample')).toBeNull()
    expect(bylineName('sample@example.test')).toBeNull()
    expect(bylineName('')).toBeNull()
    expect(bylineName(null)).toBeNull()
  })
})
