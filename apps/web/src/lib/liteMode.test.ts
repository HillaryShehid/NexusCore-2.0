import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  LITE_POLL_FACTOR,
  getLiteSnapshot,
  initLiteMode,
  isSlowFrameSeries,
  litePollMs,
  litePreferenceStorageKey,
  resetLiteModeForTests,
  setLitePreference,
  slowDeviceReasons,
  startSlowFrameMonitor,
  subscribeLiteMode,
  syncLiteAccount,
} from './liteMode'
import { clearAuthToken } from './api'
import { writeStored } from './storage'

function nav(hints: {
  hardwareConcurrency?: number
  deviceMemory?: number
  connection?: { saveData?: boolean }
}): Navigator {
  return hints as unknown as Navigator
}

afterEach(() => {
  vi.useRealTimers()
  writeStored(litePreferenceStorageKey('acct-1'), null)
  writeStored(litePreferenceStorageKey('acct-2'), null)
  writeStored(litePreferenceStorageKey(null), null)
  resetLiteModeForTests()
  clearAuthToken()
})

describe('slow device detection', () => {
  it('flags two cores or less', () => {
    expect(slowDeviceReasons(nav({ hardwareConcurrency: 2 }))).toContain('cores')
    expect(slowDeviceReasons(nav({ hardwareConcurrency: 1 }))).toContain('cores')
  })

  it('flags two GB of memory or less', () => {
    expect(slowDeviceReasons(nav({ deviceMemory: 2 }))).toContain('memory')
    expect(slowDeviceReasons(nav({ deviceMemory: 1 }))).toContain('memory')
  })

  it('flags Data Saver', () => {
    expect(
      slowDeviceReasons(nav({ hardwareConcurrency: 8, deviceMemory: 8, connection: { saveData: true } })),
    ).toEqual(['save-data'])
  })

  it('leaves a normal device alone', () => {
    expect(
      slowDeviceReasons(nav({ hardwareConcurrency: 8, deviceMemory: 8, connection: { saveData: false } })),
    ).toEqual([])
  })

  it('turns lite mode on by itself at load when the device is slow', () => {
    expect(getLiteSnapshot().effective).toBe(false)

    initLiteMode({ nav: nav({ hardwareConcurrency: 2 }), frameMonitor: false })

    expect(getLiteSnapshot().autoDetected).toBe(true)
    expect(getLiteSnapshot().reason).toBe('cores')
    expect(getLiteSnapshot().effective).toBe(true)
    expect(document.documentElement.getAttribute('data-lite')).toBe('true')
  })

  it('keeps lite mode off on a normal device until frames show a problem', () => {
    initLiteMode({ nav: nav({ hardwareConcurrency: 8, deviceMemory: 8 }), frameMonitor: false })
    expect(getLiteSnapshot().effective).toBe(false)
    expect(document.documentElement.hasAttribute('data-lite')).toBe(false)
  })
})

describe('frame time detection', () => {
  it('needs several long frames and ignores very long pauses', () => {
    expect(isSlowFrameSeries([16, 16, 16, 16])).toBe(false)
    expect(isSlowFrameSeries([16, 60, 16, 16, 16, 16])).toBe(false)
    expect(isSlowFrameSeries([16, 60, 70, 16, 16, 80])).toBe(true)
    // A background tab or blocked timer is not proof of a slow renderer.
    expect(isSlowFrameSeries([16, 2000, 2000, 2000, 2000])).toBe(false)
  })

  it('turns lite mode on when the first seconds are slow', () => {
    const callbacks: FrameRequestCallback[] = []
    const target = {
      requestAnimationFrame: (callback: FrameRequestCallback) => {
        callbacks.push(callback)
        return callbacks.length
      },
      cancelAnimationFrame: () => undefined,
    } as unknown as Window
    const onSlow = vi.fn()

    startSlowFrameMonitor(onSlow, { target, windowMs: 300 })

    // First frame starts the clock, then five 70 ms frames.
    const stamps = [0, 70, 140, 210, 280, 350]
    for (const stamp of stamps) {
      const next = callbacks.shift()
      expect(next).toBeTypeOf('function')
      next?.(stamp)
    }
    expect(onSlow).toHaveBeenCalledWith('long-frames')
  })
})

describe('lite mode preference', () => {
  it('saves Auto / On / Off per account with a shared fallback', () => {
    expect(getLiteSnapshot().preference).toBe('auto')

    syncLiteAccount('acct-1')
    setLitePreference('on', 'acct-1')
    expect(getLiteSnapshot().effective).toBe(true)
    expect(document.documentElement.getAttribute('data-lite')).toBe('true')

    // Another account keeps Auto.
    syncLiteAccount('acct-2')
    expect(getLiteSnapshot().preference).toBe('auto')
    expect(getLiteSnapshot().effective).toBe(false)
    expect(document.documentElement.hasAttribute('data-lite')).toBe(false)

    // Before sign-in, the shared key is the fallback.
    syncLiteAccount(null)
    setLitePreference('off')
    expect(getLiteSnapshot().preference).toBe('off')
    syncLiteAccount('acct-1')
    expect(getLiteSnapshot().preference).toBe('on')
  })

  it('lets a manual choice override auto detection', () => {
    initLiteMode({ nav: nav({ hardwareConcurrency: 1 }), frameMonitor: false })
    expect(getLiteSnapshot().effective).toBe(true)

    setLitePreference('off', 'acct-1')
    expect(getLiteSnapshot().effective).toBe(false)
    expect(document.documentElement.hasAttribute('data-lite')).toBe(false)

    setLitePreference('on', 'acct-1')
    expect(getLiteSnapshot().effective).toBe(true)
  })

  it('notifies subscribers when the mode changes', () => {
    const listener = vi.fn()
    const unsubscribe = subscribeLiteMode(listener)
    syncLiteAccount('acct-1')
    setLitePreference('on', 'acct-1')
    expect(listener).toHaveBeenCalled()
    unsubscribe()
  })

  it('makes background polling slower in lite mode', () => {
    expect(litePollMs(5000)).toBe(5000)
    setLitePreference('on', 'acct-1')
    expect(litePollMs(5000)).toBe(5000 * LITE_POLL_FACTOR)
  })
})
