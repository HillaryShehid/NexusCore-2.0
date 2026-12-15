import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import BrandMark from './BrandMark'

const BRANDS = [
  ['Groq', 'groq'],
  ['Cerebras', 'cerebras'],
  ['Google Gemini', 'gemini'],
  ['Mistral', 'mistral'],
  ['OpenRouter', 'openrouter'],
  ['DeepSeek', 'deepseek'],
  ['Ollama', 'ollama'],
  ['LM Studio', 'lmstudio'],
  ['Resend', 'resend'],
  ['Gmail', 'gmail'],
]

describe('BrandMark', () => {
  it.each(BRANDS)('draws an inline SVG mark for %s', (name, slug) => {
    const { container } = render(<BrandMark name={name} slug={slug} />)
    const svg = container.querySelector('svg')
    expect(svg).not.toBeNull()
    expect(svg).toHaveAttribute('aria-hidden', 'true')
    expect(svg).toHaveAttribute('viewBox', '0 0 24 24')
    expect(container.textContent).toBe('')
  })

  it('uses a quiet letter tile for an unknown provider', () => {
    const { container } = render(<BrandMark name="My gateway" slug="custom_1" />)
    expect(container.querySelector('svg')).toBeNull()
    const tile = container.querySelector('.brand-tile')
    expect(tile).toHaveTextContent('M')
    expect(tile).toHaveAttribute('aria-hidden', 'true')
  })

  it('uses a letter tile rather than a glyph for an emoji-led name', () => {
    const { container } = render(<BrandMark name="🔧 local" />)
    expect(container.querySelector('.brand-tile')).toHaveTextContent('L')
  })

  it('keeps the first non-Latin letter on an unknown provider tile', () => {
    const { container } = render(<BrandMark name="نيكسس" />)
    const tile = container.querySelector('.brand-tile')
    expect(tile).toHaveTextContent('ن')
    expect(tile).not.toHaveTextContent('?')
  })
})
