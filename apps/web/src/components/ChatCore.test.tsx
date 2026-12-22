import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ChatCore from './ChatCore'
import { resetLiteModeForTests, setLitePreference } from '../lib/liteMode'

const holoState = vi.hoisted(() => ({ imported: 0 }))

vi.mock('./HoloCore', () => {
  holoState.imported += 1
  return {
    default: ({ still }: { still?: boolean }) => (
      <div
        data-still={still ? 'true' : undefined}
        data-testid="holo-core"
      />
    ),
  }
})

function mockReducedMotion(reduced: boolean) {
  vi.spyOn(window, 'matchMedia').mockImplementation(
    (query: string) =>
      ({
        matches: reduced && query.includes('prefers-reduced-motion'),
        media: query,
        onchange: null,
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  )
}

function queueFrames() {
  const frames = new Map<number, FrameRequestCallback>()
  let nextId = 0
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
    nextId += 1
    frames.set(nextId, callback)
    return nextId
  })
  vi.spyOn(window, 'cancelAnimationFrame').mockImplementation((handle) => {
    frames.delete(handle)
  })
  return {
    flush() {
      const current = [...frames.values()]
      frames.clear()
      for (const callback of current) callback(0)
    },
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('chat home original orb', () => {
  it('shows the CSS core first and loads the 3D HoloCore only after first paint', async () => {
    mockReducedMotion(false)
    const frames = queueFrames()
    holoState.imported = 0

    const { container } = render(<ChatCore />)

    expect(container.querySelector('.core-orb')).toBeInTheDocument()
    expect(screen.queryByTestId('holo-core')).not.toBeInTheDocument()
    expect(holoState.imported).toBe(0)

    act(() => frames.flush())
    act(() => frames.flush())

    expect(await screen.findByTestId('holo-core')).toBeInTheDocument()
    expect(holoState.imported).toBe(1)
  })

  it('renders the static SVG orb in lite mode and never loads the 3D HoloCore', async () => {
    mockReducedMotion(false)
    const frames = queueFrames()
    holoState.imported = 0
    setLitePreference('on', 'acct-lite')

    const { container } = render(<ChatCore />)
    act(() => frames.flush())
    act(() => frames.flush())

    expect(screen.getByTestId('nexus-orb')).toHaveAttribute('data-lite', 'true')
    expect(screen.getByTestId('lite-orb')).toBeInTheDocument()
    expect(container.querySelector('.core-orb-lite')).toBeInTheDocument()
    expect(screen.queryByTestId('holo-core')).not.toBeInTheDocument()
    expect(holoState.imported).toBe(0)
    resetLiteModeForTests()
  })

  it('renders the calm static core and passes still mode under reduced motion', async () => {
    mockReducedMotion(true)
    const frames = queueFrames()

    const { container } = render(<ChatCore />)

    const orb = screen.getByTestId('nexus-orb')
    expect(orb).toHaveAttribute('data-reduced-motion', 'true')
    expect(container.querySelector('.core-orb')).toBeInTheDocument()
    expect(screen.queryByTestId('holo-core')).not.toBeInTheDocument()

    act(() => frames.flush())
    act(() => frames.flush())

    expect(await screen.findByTestId('holo-core')).toHaveAttribute('data-still', 'true')
  })
})
