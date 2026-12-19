// Friendly model names (owner copy for the "How this was made" box): known ids read as product
// names, unknown ids stay readable, and provider names / versions never leak into the text.
import { describe, expect, it } from 'vitest'
import { modelName, runModelName } from './models'

describe('modelName', () => {
  it('names the two models this site actually runs', () => {
    expect(modelName('david-birks/qwen3-8-flash-next')).toBe('Qwen 3.8 Flash Next')
    expect(modelName('david-birks/inkling-2-mini')).toBe('Inkling 2 Mini')
    expect(modelName('qwen3-8-flash-next')).toBe('Qwen 3.8 Flash Next')
    expect(modelName('david-birks/qwen4-35b-a3b')).toBe('Qwen4 35B-A3B')
    expect(modelName('david-birks/nemochonk-nano')).toBe('Mistral 5 Nano 95B-A7B')
    expect(modelName('david-birks/mistral-5-nano-95b-a7b')).toBe('Mistral 5 Nano 95B-A7B')
  })

  it('reads an unknown id as words, joining digit pairs with a dot', () => {
    expect(modelName('qwen3-8')).toBe('Qwen 3.8')
    expect(modelName('sample-translator')).toBe('Sample Translator')
    expect(modelName('sample_translator_2')).toBe('Sample Translator 2')
  })

  it('drops owner and fake prefixes, version suffixes and provider words', () => {
    expect(modelName('fake/sample-summariser@1.3')).toBe('Sample Summariser')
    expect(modelName('llm_collective/sample-verifier@1')).toBe('Sample Verifier')
    expect(modelName('david-birks/inkling-2-mini:latest')).toBe('Inkling 2 Mini')
    expect(modelName('llm_collective')).toBeNull()
    expect(modelName('collective/')).toBeNull()
  })

  it('says nothing instead of guessing when the record has no model', () => {
    expect(modelName(null)).toBeNull()
    expect(modelName('')).toBeNull()
    expect(modelName('   ')).toBeNull()
  })

  it('prefers the reported model and falls back to the requested one', () => {
    expect(
      runModelName({ resolved_model: 'david-birks/inkling-2-mini', requested_model: 'david-birks/qwen3-8-flash-next' }),
    ).toBe('Inkling 2 Mini')
    expect(
      runModelName({ resolved_model: null, requested_model: 'david-birks/qwen3-8-flash-next' }),
    ).toBe('Qwen 3.8 Flash Next')
    expect(runModelName({ resolved_model: 'fake/', requested_model: 'fake/' })).toBeNull()
  })
})
