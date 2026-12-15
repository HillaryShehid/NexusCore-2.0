import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import Reveal from './Reveal'

function mockReducedMotion(reduced: boolean) {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query: string) => ({
      matches: reduced && query.includes('reduce'),
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  })
}

describe('Reveal', () => {
  it('renders no animated wrapper when reduced motion is on', () => {
    mockReducedMotion(true)
    const { container } = render(
      <Reveal>
        <p>Chart section</p>
      </Reveal>,
    )

    expect(screen.getByText('Chart section')).toBeVisible()
    expect(container.querySelector('[data-motion]')).toBeNull()
  })
})
