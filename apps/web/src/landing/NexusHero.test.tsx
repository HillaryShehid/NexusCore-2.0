import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import NexusHero from './NexusHero'

const createNexusSceneMock = vi.hoisted(() => vi.fn())

vi.mock('./nexusScene', () => ({
  createNexusScene: createNexusSceneMock,
}))

function installMatchMedia(reduced: boolean) {
  vi.spyOn(window, 'matchMedia').mockImplementation(
    (query: string) =>
      ({
        matches: reduced && query.includes('prefers-reduced-motion'),
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      }) as unknown as MediaQueryList,
  )
}

function makeScene() {
  return {
    start: vi.fn(),
    stop: vi.fn(),
    renderStatic: vi.fn(),
    setChapter: vi.fn(),
    dispose: vi.fn(),
  }
}

beforeEach(() => {
  createNexusSceneMock.mockReset()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('NexusHero motion behaviour', () => {
  it('renders one still frame and never starts the animation loop with reduced motion', async () => {
    const scene = makeScene()
    createNexusSceneMock.mockReturnValue(scene)
    installMatchMedia(true)

    const { container } = render(<NexusHero />)

    await waitFor(() =>
      expect(createNexusSceneMock).toHaveBeenCalledWith(expect.any(HTMLCanvasElement), {
        reducedMotion: true,
      }),
    )
    expect(scene.renderStatic).toHaveBeenCalledTimes(1)
    expect(scene.start).not.toHaveBeenCalled()
    await waitFor(() =>
      expect(container.querySelector('canvas')).toHaveAttribute('data-ready', 'true'),
    )
    expect(container.querySelector('canvas')).toHaveAttribute('data-hero', 'static')
    expect(container.querySelector('.nx-landing-hero-fallback')).toBeNull()
  })

  it('starts the live loop when motion is allowed and disposes it on unmount', async () => {
    const scene = makeScene()
    createNexusSceneMock.mockReturnValue(scene)
    installMatchMedia(false)
    const onReady = vi.fn()

    const { container, unmount } = render(<NexusHero onReady={onReady} />)

    await waitFor(() => expect(scene.start).toHaveBeenCalledTimes(1))
    expect(createNexusSceneMock).toHaveBeenCalledWith(expect.any(HTMLCanvasElement), {
      reducedMotion: false,
    })
    expect(scene.renderStatic).not.toHaveBeenCalled()
    expect(container.querySelector('canvas')).toHaveAttribute('data-hero', 'live')
    expect(onReady).toHaveBeenNthCalledWith(1, scene)

    unmount()
    expect(scene.dispose).toHaveBeenCalledTimes(1)
    expect(onReady).toHaveBeenLastCalledWith(null)
  })

  it('keeps the CSS core fallback when WebGL is unavailable', async () => {
    createNexusSceneMock.mockReturnValue(null)
    installMatchMedia(false)

    render(<NexusHero />)

    await waitFor(() =>
      expect(document.querySelector('.nx-landing-hero-fallback')).toHaveAttribute(
        'data-hero',
        'static',
      ),
    )
    expect(document.querySelector('canvas')).toBeNull()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })
})
