import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ChatOrb from './ChatOrb'

function mockReducedMotion(reduced: boolean) {
  vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
    matches: query.includes('prefers-reduced-motion') ? reduced : false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }))
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('ChatOrb', () => {
  it('renders a decorative orb with its rings and particles', () => {
    mockReducedMotion(false)
    render(<ChatOrb />)

    const orb = screen.getByTestId('nexus-orb')
    expect(orb).toHaveAttribute('aria-hidden', 'true')
    expect(orb).not.toHaveAttribute('data-reduced-motion')
    expect(orb.querySelectorAll('.nx-chat-orb-ring')).toHaveLength(3)
    expect(orb.querySelectorAll('.nx-chat-orb-particle')).toHaveLength(3)
  })

  it('stays static when reduced motion is requested', () => {
    mockReducedMotion(true)
    render(<ChatOrb />)

    expect(screen.getByTestId('nexus-orb')).toHaveAttribute('data-reduced-motion', 'true')
  })

  it('pauses when the tab is hidden and resumes when it is visible', () => {
    mockReducedMotion(false)
    const descriptor = Object.getOwnPropertyDescriptor(Document.prototype, 'visibilityState')
    let visibility: DocumentVisibilityState = 'visible'
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => visibility,
    })

    render(<ChatOrb />)
    const orb = screen.getByTestId('nexus-orb')
    expect(orb).not.toHaveAttribute('data-paused')

    visibility = 'hidden'
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(orb).toHaveAttribute('data-paused', 'true')

    visibility = 'visible'
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(orb).not.toHaveAttribute('data-paused')

    if (descriptor) {
      Object.defineProperty(Document.prototype, 'visibilityState', descriptor)
    } else {
      Reflect.deleteProperty(document, 'visibilityState')
    }
  })
})
