import type { ReactNode } from 'react'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthContext, type AuthContextValue } from '../lib/auth'
import {
  getLiteSnapshot,
  initLiteMode,
  resetLiteModeForTests,
  setLitePreference,
  syncLiteAccount,
} from '../lib/liteMode'
import { resetOrbStateForTests, setOrbWork } from '../lib/orbState'
import { writeStored } from '../lib/storage'
import ChatCore from './ChatCore'
import LiteModePanel from './LiteModePanel'
import OrbModeSwitch from './OrbModeSwitch'

const holoState = vi.hoisted(() => ({ imported: 0 }))

vi.mock('./HoloCore', () => {
  holoState.imported += 1
  return {
    default: () => <div data-testid="holo-core" />,
  }
})

function authValue(userId: string): AuthContextValue {
  return {
    session: {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: userId,
        email: 'sam@example.com',
        display_name: 'Sam',
        local: false,
        is_admin: false,
      },
    },
    signOut: async () => undefined,
    updateName: async () => undefined,
    updatePersonality: async () => undefined,
    updateTimezone: async () => undefined,
    updateRole: async () => undefined,
    dismissRolePrompt: async () => undefined,
  }
}

function withAuth(node: ReactNode, userId = 'acct-1') {
  return render(
    <AuthContext.Provider value={authValue(userId)}>{node}</AuthContext.Provider>,
  )
}

function nav(hardwareConcurrency: number): Navigator {
  return { hardwareConcurrency, deviceMemory: 8 } as unknown as Navigator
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
  writeStored('nexuscore.lite_mode_v1.acct-1', null)
  writeStored('nexuscore.lite_mode_v1', null)
  resetLiteModeForTests()
  resetOrbStateForTests()
})

describe('3D / Lite orb switch', () => {
  it('uses the Settings Lite mode value in both directions and shows the manual note', () => {
    syncLiteAccount('acct-1')
    setLitePreference('on', 'acct-1')
    withAuth(
      <>
        <OrbModeSwitch />
        <LiteModePanel />
      </>,
    )

    const threeD = screen.getByRole('button', { name: '3D' })
    const lite = screen.getByRole('button', { name: 'Lite' })
    expect(lite).toHaveAttribute('aria-pressed', 'true')
    expect(threeD).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'On' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/Manual pick\. Choose Auto/)).toBeInTheDocument()

    fireEvent.click(threeD)

    expect(threeD).toHaveAttribute('aria-pressed', 'true')
    expect(lite).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Off' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('status')).toHaveTextContent('Lite mode is off.')
    expect(document.documentElement.hasAttribute('data-lite')).toBe(false)
    expect(window.localStorage.getItem('nexuscore.lite_mode_v1.acct-1')).toBe('off')

    fireEvent.click(lite)

    expect(lite).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'On' })).toHaveAttribute('aria-pressed', 'true')
    expect(window.localStorage.getItem('nexuscore.lite_mode_v1.acct-1')).toBe('on')
  })

  it('keeps a manual 3D pick across a reload even on a slow device', () => {
    initLiteMode({ nav: nav(1), frameMonitor: false })
    syncLiteAccount('acct-1')
    const first = withAuth(<OrbModeSwitch />)

    expect(getLiteSnapshot().autoDetected).toBe(true)
    expect(screen.getByRole('button', { name: 'Lite' })).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByRole('button', { name: '3D' }))
    expect(getLiteSnapshot().preference).toBe('off')
    expect(getLiteSnapshot().effective).toBe(false)
    first.unmount()

    // Reload: fresh module state and the same stored account preference.
    resetLiteModeForTests()
    initLiteMode({ nav: nav(1), frameMonitor: false })
    syncLiteAccount('acct-1')
    expect(getLiteSnapshot().preference).toBe('off')
    expect(getLiteSnapshot().autoDetected).toBe(true)
    expect(getLiteSnapshot().effective).toBe(false)
    expect(document.documentElement.hasAttribute('data-lite')).toBe(false)

    withAuth(<OrbModeSwitch />)
    expect(screen.getByRole('button', { name: '3D' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('keeps a manual Lite pick across a reload on a normal device', () => {
    syncLiteAccount('acct-1')
    setLitePreference('on', 'acct-1')
    expect(getLiteSnapshot().effective).toBe(true)

    resetLiteModeForTests()
    initLiteMode({ nav: nav(8), frameMonitor: false })
    syncLiteAccount('acct-1')

    expect(getLiteSnapshot().preference).toBe('on')
    expect(getLiteSnapshot().effective).toBe(true)
    expect(document.documentElement.getAttribute('data-lite')).toBe('true')

    withAuth(<OrbModeSwitch />)
    expect(screen.getByRole('button', { name: 'Lite' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('still lets Auto detection pick Lite when there is no manual pick', () => {
    initLiteMode({ nav: nav(1), frameMonitor: false })
    withAuth(
      <>
        <OrbModeSwitch />
        <LiteModePanel />
      </>,
    )

    expect(getLiteSnapshot().preference).toBe('auto')
    expect(getLiteSnapshot().effective).toBe(true)
    expect(screen.getByRole('button', { name: 'Lite' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Auto' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByText(/Manual pick/)).not.toBeInTheDocument()
  })

  it('loads the 3D orb only after switching from Lite to 3D', async () => {
    const frames = queueFrames()
    holoState.imported = 0
    setLitePreference('on', 'acct-1')
    const { container } = withAuth(
      <>
        <ChatCore />
        <OrbModeSwitch />
      </>,
    )

    act(() => frames.flush())
    act(() => frames.flush())
    expect(screen.getByTestId('lite-orb')).toBeInTheDocument()
    expect(screen.queryByTestId('holo-core')).not.toBeInTheDocument()
    expect(holoState.imported).toBe(0)

    fireEvent.click(screen.getByRole('button', { name: '3D' }))
    act(() => frames.flush())
    act(() => frames.flush())

    expect(await screen.findByTestId('holo-core')).toBeInTheDocument()
    expect(screen.queryByTestId('lite-orb')).not.toBeInTheDocument()
    expect(holoState.imported).toBe(1)
    expect(container.querySelector('.nx-chat-core')).toHaveAttribute('data-orb-state', 'idle')
  })

  it('keeps the flat orb state tint and label working beside the switch', () => {
    const frames = queueFrames()
    setLitePreference('on', 'acct-1')
    withAuth(
      <>
        <ChatCore />
        <OrbModeSwitch />
      </>,
    )
    act(() => frames.flush())

    act(() => setOrbWork('builder', 'Building a page'))

    expect(screen.getByTestId('lite-orb')).toHaveAttribute('data-state', 'working')
    expect(screen.getByTestId('orb-state-label')).toHaveTextContent('Working')
  })
})
