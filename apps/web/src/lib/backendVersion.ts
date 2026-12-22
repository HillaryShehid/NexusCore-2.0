import { useSyncExternalStore } from 'react'
import { apiUrl, isDemoMode } from './api'

export const BACKEND_VERSION_PATH = '/api/version'
export const OUTDATED_BACKEND_SESSION_KEY = 'nexus_backend_outdated_notice'
export const OUTDATED_BACKEND_NOTICE =
  'The backend is running an older version. Undo, paste bin and live model checks will not work until it is redeployed.'

export type BackendVersionInfo = {
  app_version: string
  build: string | null
  route_count: number
  started_at: string
}

export type BackendVersionProbe =
  | { kind: 'info'; info: BackendVersionInfo }
  | { kind: 'missing' }
  | { kind: 'unknown' }

export type BackendVersionStatus = 'unknown' | 'current' | 'outdated'

export type BackendVersionSnapshot = {
  status: BackendVersionStatus
  info: BackendVersionInfo | null
  checkedAt: string | null
  checking: boolean
}

/**
 * The backend route count read from the backend code during the frontend
 * build. Missing or invalid means the check stays silent instead of guessing.
 */
export const EXPECTED_BACKEND_ROUTE_COUNT = (() => {
  const raw = import.meta.env.VITE_EXPECTED_BACKEND_ROUTES
  const value = typeof raw === 'string' ? Number.parseInt(raw, 10) : Number.NaN
  return Number.isFinite(value) && value > 0 ? value : null
})()

function normalizeInfo(value: unknown): BackendVersionInfo | null {
  if (!value || typeof value !== 'object') return null
  const data = value as Record<string, unknown>
  if (typeof data.app_version !== 'string' || !data.app_version.trim()) return null
  if (
    typeof data.route_count !== 'number' ||
    !Number.isFinite(data.route_count) ||
    data.route_count <= 0
  ) {
    return null
  }
  if (typeof data.started_at !== 'string' || !data.started_at.trim()) return null
  const build =
    typeof data.build === 'string' && data.build.trim() ? data.build.trim() : null
  return {
    app_version: data.app_version.trim(),
    build,
    route_count: Math.floor(data.route_count),
    started_at: data.started_at,
  }
}

export function evaluateBackendVersion(
  probe: BackendVersionProbe,
  expectedCount: number | null = EXPECTED_BACKEND_ROUTE_COUNT,
): { status: BackendVersionStatus; info: BackendVersionInfo | null } {
  // The version route itself is a known route in this build. A 404 means the
  // live backend is older than this frontend even when no count is known.
  if (probe.kind === 'missing') return { status: 'outdated', info: null }
  if (probe.kind !== 'info') return { status: 'unknown', info: null }
  if (expectedCount === null) return { status: 'unknown', info: probe.info }
  return {
    status: probe.info.route_count < expectedCount ? 'outdated' : 'current',
    info: probe.info,
  }
}

export async function probeBackendVersion(
  fetchImpl: typeof fetch = fetch,
): Promise<BackendVersionProbe> {
  if (isDemoMode()) return { kind: 'unknown' }
  let timer: ReturnType<typeof setTimeout> | undefined
  const controller =
    typeof AbortController === 'undefined' ? null : new AbortController()
  try {
    if (controller) {
      timer = setTimeout(() => controller.abort(), 8000)
    }
    const response = await fetchImpl(apiUrl(BACKEND_VERSION_PATH), {
      credentials: 'include',
      headers: { Accept: 'application/json' },
      cache: 'no-store',
      signal: controller?.signal,
    })
    if (response.status === 404) return { kind: 'missing' }
    if (!response.ok) return { kind: 'unknown' }
    const info = normalizeInfo(await response.json())
    return info ? { kind: 'info', info } : { kind: 'unknown' }
  } catch {
    // Network errors, timeouts and malformed answers mean "cannot tell".
    return { kind: 'unknown' }
  } finally {
    if (timer !== undefined) clearTimeout(timer)
  }
}

let snapshot: BackendVersionSnapshot = {
  status: 'unknown',
  info: null,
  checkedAt: null,
  checking: false,
}
let inflight: Promise<BackendVersionSnapshot> | null = null
let noticeShownInMemory = false
const listeners = new Set<() => void>()

function emit(): void {
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function getSnapshot(): BackendVersionSnapshot {
  return snapshot
}

export function useBackendVersion(): BackendVersionSnapshot {
  return useSyncExternalStore(subscribe, getSnapshot, getSnapshot)
}

export function refreshBackendVersion(): Promise<BackendVersionSnapshot> {
  if (inflight) return inflight
  snapshot = { ...snapshot, checking: true }
  emit()
  inflight = (async () => {
    const probe = await probeBackendVersion()
    const result = evaluateBackendVersion(probe)
    snapshot = {
      status: result.status,
      info: result.info,
      checkedAt: new Date().toISOString(),
      checking: false,
    }
    emit()
    return snapshot
  })().finally(() => {
    inflight = null
  })
  return inflight
}

/** One notice per browser session; the Owner page keeps the facts visible. */
export function backendNoticeAlreadyShown(): boolean {
  if (noticeShownInMemory) return true
  try {
    return window.sessionStorage.getItem(OUTDATED_BACKEND_SESSION_KEY) === '1'
  } catch {
    return false
  }
}

export function markBackendNoticeShown(): void {
  noticeShownInMemory = true
  try {
    window.sessionStorage.setItem(OUTDATED_BACKEND_SESSION_KEY, '1')
  } catch {
    // Storage can be blocked; the in-memory flag still keeps one per load.
  }
}

export function backendVersionLabel(info: BackendVersionInfo | null): string {
  if (!info) return 'Not known'
  return info.build ? `${info.app_version} · ${info.build}` : info.app_version
}

export function resetBackendVersionForTests(): void {
  snapshot = { status: 'unknown', info: null, checkedAt: null, checking: false }
  inflight = null
  noticeShownInMemory = false
  try {
    window.sessionStorage.removeItem(OUTDATED_BACKEND_SESSION_KEY)
  } catch {
    // Nothing to clear when storage is blocked.
  }
  emit()
}
