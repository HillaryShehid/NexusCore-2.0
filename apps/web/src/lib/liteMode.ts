import { useSyncExternalStore } from 'react'
import { readStored, writeStored } from './storage'

export type LitePreference = 'auto' | 'on' | 'off'

export type SlowReason = 'cores' | 'memory' | 'save-data' | 'long-frames'

export type LiteSnapshot = {
  preference: LitePreference
  accountId: string | null
  autoDetected: boolean
  reason: SlowReason | null
  effective: boolean
}

const FALLBACK_KEY = 'nexuscore.lite_mode_v1'
const ACCOUNT_KEY_PREFIX = 'nexuscore.lite_mode_v1.'

// A device with two cores or less, two GB of memory or less, or Data Saver on
// is treated as a slow computer. The frame check catches anything else that
// cannot keep up over the first few seconds.
export const SLOW_CORE_LIMIT = 2
export const SLOW_MEMORY_LIMIT = 2
export const FRAME_WINDOW_MS = 4000
export const LONG_FRAME_MS = 50
export const SLOW_FRAME_COUNT = 3

// Lite mode asks background work to run less often. Three times the normal
// interval keeps reminders close to on time without polling hard.
export const LITE_POLL_FACTOR = 3

type NavigatorWithHints = Navigator & {
  deviceMemory?: number
  connection?: { saveData?: boolean }
}

export function litePreferenceStorageKey(accountId?: string | null): string {
  const trimmed = typeof accountId === 'string' ? accountId.trim() : ''
  return trimmed ? `${ACCOUNT_KEY_PREFIX}${trimmed}` : FALLBACK_KEY
}

export function normalizeLitePreference(value: unknown): LitePreference {
  return value === 'on' || value === 'off' || value === 'auto' ? value : 'auto'
}

function readPreference(accountId?: string | null): LitePreference {
  if (accountId) {
    const own = readStored(litePreferenceStorageKey(accountId))
    if (own === 'auto' || own === 'on' || own === 'off') return own
  }
  return normalizeLitePreference(readStored(FALLBACK_KEY))
}

/** Reasons the browser gives for this being a slow device. */
export function slowDeviceReasons(
  nav: NavigatorWithHints | undefined = typeof navigator === 'undefined'
    ? undefined
    : (navigator as NavigatorWithHints),
): SlowReason[] {
  const reasons: SlowReason[] = []
  if (!nav) return reasons
  const cores = nav.hardwareConcurrency
  if (typeof cores === 'number' && Number.isFinite(cores) && cores <= SLOW_CORE_LIMIT) {
    reasons.push('cores')
  }
  const memory = nav.deviceMemory
  if (typeof memory === 'number' && Number.isFinite(memory) && memory <= SLOW_MEMORY_LIMIT) {
    reasons.push('memory')
  }
  if (nav.connection?.saveData === true) {
    reasons.push('save-data')
  }
  return reasons
}

/**
 * True when the frame times from the first seconds show a device that cannot
 * keep up. Very long gaps are tab switches or blocked timers, not slow frames,
 * so they are ignored.
 */
export function isSlowFrameSeries(durations: number[]): boolean {
  const usable = durations.filter(
    (value) => Number.isFinite(value) && value > 0 && value <= 1000,
  )
  if (usable.length < 4) return false
  const longFrames = usable.filter((value) => value >= LONG_FRAME_MS).length
  return longFrames >= SLOW_FRAME_COUNT
}

type FrameMonitorHandle = { stop: () => void }

let frameMonitor: FrameMonitorHandle | null = null

export function startSlowFrameMonitor(
  onSlow: (reason: SlowReason) => void,
  options: { windowMs?: number; target?: Window } = {},
): FrameMonitorHandle {
  const target = options.target ?? (typeof window !== 'undefined' ? window : undefined)
  const windowMs = options.windowMs ?? FRAME_WINDOW_MS
  if (!target || typeof target.requestAnimationFrame !== 'function') {
    return { stop: () => undefined }
  }
  let stopped = false
  let rafId = 0
  let startedAt: number | null = null
  let previous: number | null = null
  const durations: number[] = []

  const tick = (now: number) => {
    if (stopped) return
    if (startedAt === null) {
      startedAt = now
      previous = now
    } else {
      if (previous !== null) durations.push(now - previous)
      previous = now
    }
    if (now - startedAt < windowMs) {
      rafId = target.requestAnimationFrame(tick)
      return
    }
    if (isSlowFrameSeries(durations)) {
      onSlow('long-frames')
    }
  }

  rafId = target.requestAnimationFrame(tick)
  return {
    stop: () => {
      stopped = true
      if (rafId && typeof target.cancelAnimationFrame === 'function') {
        target.cancelAnimationFrame(rafId)
      }
      rafId = 0
    },
  }
}

const listeners = new Set<() => void>()

let snapshot: LiteSnapshot = {
  preference: 'auto',
  accountId: null,
  autoDetected: false,
  reason: null,
  effective: false,
}

function emit() {
  for (const listener of [...listeners]) listener()
}

function applyToDocument(effective: boolean) {
  if (typeof document === 'undefined' || !document.documentElement) return
  if (effective) {
    document.documentElement.setAttribute('data-lite', 'true')
  } else {
    document.documentElement.removeAttribute('data-lite')
  }
}

function update(patch: Partial<LiteSnapshot>) {
  const next = { ...snapshot, ...patch }
  next.effective =
    next.preference === 'on' || (next.preference === 'auto' && next.autoDetected)
  const changed =
    next.preference !== snapshot.preference ||
    next.accountId !== snapshot.accountId ||
    next.autoDetected !== snapshot.autoDetected ||
    next.reason !== snapshot.reason ||
    next.effective !== snapshot.effective
  snapshot = next
  applyToDocument(next.effective)
  if (changed) emit()
}

export function getLiteSnapshot(): LiteSnapshot {
  return snapshot
}

export function subscribeLiteMode(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function isLiteModeEffective(): boolean {
  return snapshot.effective
}

export function litePollMs(baseMs: number): number {
  return snapshot.effective ? baseMs * LITE_POLL_FACTOR : baseMs
}

/** Detection that runs once when the app loads. */
export function initLiteMode(
  options: { nav?: NavigatorWithHints; frameMonitor?: boolean } = {},
): void {
  const reasons = slowDeviceReasons(options.nav)
  update({
    autoDetected: reasons.length > 0,
    reason: reasons[0] ?? null,
    preference: readPreference(snapshot.accountId),
  })
  if (options.frameMonitor === false) return
  if (frameMonitor) return
  if (snapshot.autoDetected) return
  frameMonitor = startSlowFrameMonitor((reason) => {
    if (snapshot.autoDetected) return
    update({ autoDetected: true, reason })
  })
}

/** Reload the saved preference when the signed-in account changes. */
export function syncLiteAccount(accountId?: string | null): void {
  const nextAccount = accountId?.trim() || null
  const preference = readPreference(nextAccount)
  update({ accountId: nextAccount, preference })
}

/** Save Auto / On / Off for the account, with the shared key as fallback. */
export function setLitePreference(
  preference: LitePreference,
  accountId?: string | null,
): void {
  const next = normalizeLitePreference(preference)
  const id = accountId === undefined ? snapshot.accountId : accountId?.trim() || null
  writeStored(litePreferenceStorageKey(id), next)
  update({ accountId: id, preference: next })
}

/** Test helper: return the module to a fresh Auto state. */
export function resetLiteModeForTests(): void {
  frameMonitor?.stop()
  frameMonitor = null
  snapshot = {
    preference: 'auto',
    accountId: null,
    autoDetected: false,
    reason: null,
    effective: false,
  }
  applyToDocument(false)
  emit()
}

export function useLiteMode(): LiteSnapshot {
  return useSyncExternalStore(subscribeLiteMode, getLiteSnapshot, getLiteSnapshot)
}
