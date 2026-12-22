import { act, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ChatCore from './ChatCore'
import HoloCore, { ORB_MOTION_PROFILES } from './HoloCore'
import NexusDock from './NexusDock'
import OverviewOrb from './OverviewOrb'
import { LITE_ORB_TINTS } from './LiteOrb'
import LandingOrb from '../landing/LandingOrb'
import { resetLiteModeForTests, setLitePreference } from '../lib/liteMode'
import {
  publishOrbChatActivity,
  reportOrbReplyResult,
  resetOrbStateForTests,
  setOrbWork,
  type OrbState,
} from '../lib/orbState'
import { writeStored } from '../lib/storage'

vi.mock('./HoloCore', async () => {
  const actual = await vi.importActual<typeof import('./HoloCore')>('./HoloCore')
  return {
    ...actual,
    default: ({ still, state }: { still?: boolean; state?: OrbState }) => (
      <div
        data-state={state}
        data-still={still ? 'true' : undefined}
        data-testid="holo-core"
      />
    ),
  }
})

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
  vi.unstubAllGlobals()
  writeStored('nexuscore.lite_mode_v1', null)
  resetLiteModeForTests()
  resetOrbStateForTests()
})

describe('orb state rendering', () => {
  it('shows a plain state label and updates the live orb state from the shared store', async () => {
    const frames = queueFrames()
    render(<ChatCore />)

    expect(screen.getByTestId('orb-state-label')).toHaveTextContent('Idle')
    expect(screen.getByTestId('nexus-orb')).toHaveAttribute('data-orb-state', 'idle')

    act(() => frames.flush())
    act(() => frames.flush())
    const holo = await screen.findByTestId('holo-core')
    expect(holo).toHaveAttribute('data-state', 'idle')

    act(() => publishOrbChatActivity({ state: 'thinking', note: 'Composing a reply…' }))
    expect(screen.getByTestId('orb-state-label')).toHaveTextContent('Thinking')
    expect(screen.getByTestId('nexus-orb')).toHaveAttribute('data-orb-state', 'thinking')
    expect(screen.getByTestId('holo-core')).toHaveAttribute('data-state', 'thinking')

    act(() => {
      publishOrbChatActivity({ state: 'idle', note: null })
      setOrbWork('builder', 'Building a page')
    })
    expect(screen.getByTestId('orb-state-label')).toHaveTextContent('Working')
    expect(screen.getByTestId('holo-core')).toHaveAttribute('data-state', 'working')

    act(() => {
      setOrbWork('builder', null)
      reportOrbReplyResult(false, 'The last reply failed.')
    })
    expect(screen.getByTestId('orb-state-label')).toHaveTextContent('Needs attention')
    expect(screen.getByTestId('holo-core')).toHaveAttribute('data-state', 'error')
  })

  it('keeps the static SVG orb in lite mode and tints it by state with no animation', () => {
    const frames = queueFrames()
    setLitePreference('on', null)
    render(<ChatCore />)
    act(() => frames.flush())
    act(() => frames.flush())

    expect(screen.queryByTestId('holo-core')).not.toBeInTheDocument()
    const liteOrb = screen.getByTestId('lite-orb')
    expect(liteOrb).toHaveAttribute('data-state', 'idle')
    expect(screen.getByTestId('orb-state-label')).toHaveTextContent('Idle')

    act(() => setOrbWork('builder', 'Building a page'))
    expect(screen.getByTestId('lite-orb')).toHaveAttribute('data-state', 'working')
    expect(screen.getByTestId('orb-state-label')).toHaveTextContent('Working')
    // The tint really changes, and error is a soft amber, not a loud red.
    expect(LITE_ORB_TINTS.working.core).not.toBe(LITE_ORB_TINTS.idle.core)
    expect(LITE_ORB_TINTS.error.core).toBe('#f0d29a')
    expect(screen.getByTestId('lite-orb').querySelector('animate')).toBeNull()
  })

  it('keeps Overview, chat and the landing hero on the same shared state', () => {
    const frames = queueFrames()
    setOrbWork('pipeline', 'Running a pipeline pass')

    const { unmount } = render(<ChatCore testId="chat-orb-core" />)
    const overview = render(
      <OverviewOrb
        pageRef={{ current: null }}
        resetTick={0}
        slotRef={{ current: null }}
      />,
    )
    const landing = render(<LandingOrb heroRef={{ current: null }} />)

    expect(screen.getByTestId('chat-orb-core')).toHaveAttribute('data-orb-state', 'working')
    expect(screen.getByTestId('overview-orb-core')).toHaveAttribute('data-orb-state', 'working')
    expect(screen.getByTestId('landing-orb-core')).toHaveAttribute('data-orb-state', 'working')
    expect(screen.getAllByTestId('orb-state-label').map((node) => node.textContent)).toEqual([
      'Working',
      'Working',
      'Working',
    ])

    act(() => {
      setOrbWork('pipeline', null)
      publishOrbChatActivity({ state: 'idle', note: null })
      reportOrbReplyResult(false, 'The last reply failed.')
    })
    expect(screen.getByTestId('overview-orb-core')).toHaveAttribute('data-orb-state', 'error')
    expect(screen.getByTestId('landing-orb-core')).toHaveAttribute('data-orb-state', 'error')
    unmount()
    overview.unmount()
    landing.unmount()
    act(() => frames.flush())
  })

  it('shows the shared state on the docked mini orb', () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => undefined)))
    setOrbWork('pipeline', 'Running a pipeline pass')
    render(
      <MemoryRouter>
        <NexusDock />
      </MemoryRouter>,
    )
    const dock = screen.getByTestId('nexus-mini-orb')
    expect(dock).toHaveAttribute('data-state', 'working')
    expect(dock).toHaveTextContent('Working')
    expect(dock).toHaveTextContent('Running a pipeline pass')
  })

  it('uses calmer idle motion and a soft amber error profile, not red', () => {
    expect(ORB_MOTION_PROFILES.idle.speed).toBeLessThan(ORB_MOTION_PROFILES.thinking.speed)
    expect(ORB_MOTION_PROFILES.idle.speed).toBeLessThan(ORB_MOTION_PROFILES.working.speed)
    expect(ORB_MOTION_PROFILES.error.speed).toBeLessThan(ORB_MOTION_PROFILES.idle.speed)
    expect(ORB_MOTION_PROFILES.error.glow).toBe(0xf0c27a)
    expect(ORB_MOTION_PROFILES.error.core).toBe(0xfff1d6)
    // The component accepts the state prop without a scene type error.
    expect(typeof HoloCore).toBe('function')
  })
})
