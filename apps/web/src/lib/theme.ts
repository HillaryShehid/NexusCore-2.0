import { useSyncExternalStore } from 'react'
import { readStored, writeStored } from './storage'

// Light and dark theme. The choice is saved on the device and, when signed
// in, also per account. The blocking script in index.html reads the device key
// before first paint so the page never flashes the wrong theme.

export type ThemeName = 'dark' | 'light'

export type ThemeSnapshot = {
  theme: ThemeName
  accountId: string | null
}

const FALLBACK_KEY = 'nexuscore.theme_v1'
const ACCOUNT_KEY_PREFIX = 'nexuscore.theme_v1.'

const META_COLOR: Record<ThemeName, string> = {
  dark: '#081714',
  light: '#eef7f4',
}

export function themeStorageKey(accountId?: string | null): string {
  const trimmed = typeof accountId === 'string' ? accountId.trim() : ''
  return trimmed ? `${ACCOUNT_KEY_PREFIX}${trimmed}` : FALLBACK_KEY
}

/** Anything other than a saved light choice falls back to the dark Ink theme. */
export function normalizeTheme(value: unknown): ThemeName {
  return value === 'light' ? 'light' : 'dark'
}

function readTheme(accountId?: string | null): ThemeName {
  if (accountId) {
    const own = readStored(themeStorageKey(accountId))
    if (own === 'light' || own === 'dark') return own
  }
  return normalizeTheme(readStored(FALLBACK_KEY))
}

const listeners = new Set<() => void>()

let snapshot: ThemeSnapshot = { theme: 'dark', accountId: null }

function applyToDocument(theme: ThemeName) {
  if (typeof document === 'undefined' || !document.documentElement) return
  const root = document.documentElement
  root.setAttribute('data-theme', theme)
  root.style.colorScheme = theme
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', META_COLOR[theme])
}

function update(patch: Partial<ThemeSnapshot>) {
  const next = { ...snapshot, ...patch }
  const changed =
    next.theme !== snapshot.theme || next.accountId !== snapshot.accountId
  snapshot = next
  applyToDocument(next.theme)
  if (changed) {
    for (const listener of [...listeners]) listener()
  }
}

export function getThemeSnapshot(): ThemeSnapshot {
  return snapshot
}

export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** Apply the saved theme once at startup. */
export function initTheme(): void {
  update({ theme: readTheme(snapshot.accountId) })
}

/** Save the new theme on the device and, when known, on the account. */
export function setTheme(theme: ThemeName, accountId?: string | null): void {
  const next = normalizeTheme(theme)
  const id = accountId === undefined ? snapshot.accountId : accountId?.trim() || null
  writeStored(FALLBACK_KEY, next)
  if (id) writeStored(themeStorageKey(id), next)
  update({ accountId: id, theme: next })
}

export function toggleTheme(): ThemeName {
  const next: ThemeName = snapshot.theme === 'dark' ? 'light' : 'dark'
  // Stop transitions for the swap frame so colours jump cleanly, not smear.
  if (typeof document !== 'undefined' && document.documentElement) {
    const root = document.documentElement
    root.setAttribute('data-theme-swapping', 'true')
    window.setTimeout(() => root.removeAttribute('data-theme-swapping'), 80)
  }
  setTheme(next, snapshot.accountId)
  return next
}

/** Reload the saved preference when the signed-in account changes. */
export function syncThemeAccount(accountId?: string | null): void {
  const nextAccount = accountId?.trim() || null
  update({ accountId: nextAccount, theme: readTheme(nextAccount) })
}

/** Test helper: return to the default dark theme. */
export function resetThemeForTests(): void {
  snapshot = { theme: 'dark', accountId: null }
  applyToDocument('dark')
  for (const listener of [...listeners]) listener()
}

export function useTheme(): ThemeSnapshot {
  return useSyncExternalStore(subscribeTheme, getThemeSnapshot, getThemeSnapshot)
}
