import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import HoloCore from './HoloCore'

describe('original HoloCore', () => {
  it('mounts the CSS core fallback when WebGL is unavailable', () => {
    const { container } = render(<HoloCore />)

    expect(container.querySelector('.holo-core .core-orb')).toBeInTheDocument()
    expect(container.querySelector('.holo-core')).not.toHaveAttribute('data-static')
  })

  it('stays in static fallback mode under reduced motion', () => {
    const { container } = render(<HoloCore still />)

    expect(container.querySelector('.holo-core')).toHaveAttribute('data-static', 'true')
    expect(container.querySelector('.core-orb')).toBeInTheDocument()
  })
})
