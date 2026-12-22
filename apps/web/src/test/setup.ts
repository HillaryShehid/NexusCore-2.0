import { cleanup, configure } from '@testing-library/react'
import '@testing-library/jest-dom/vitest'
import { afterEach } from 'vitest'
import { clearAuthToken, resetConversationCache } from '../lib/api'
import { resetLiteModeForTests } from '../lib/liteMode'
import { resetOrbStateForTests } from '../lib/orbState'
import { resetNairForTests } from '../lib/nair'
import { resetMorningBriefForTests } from '../lib/morningBrief'

// Lazy routes and parallel test files can exceed the default 1s find timeout
// on a busy machine; keep the real async assertions but allow them to settle.
configure({ asyncUtilTimeout: 15000 })

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}

if (typeof globalThis.ResizeObserver === 'undefined') {
  Object.defineProperty(globalThis, 'ResizeObserver', {
    configurable: true,
    writable: true,
    value: ResizeObserverMock,
  })
}

class IntersectionObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return []
  }
}

if (typeof globalThis.IntersectionObserver === 'undefined') {
  Object.defineProperty(globalThis, 'IntersectionObserver', {
    configurable: true,
    writable: true,
    value: IntersectionObserverMock,
  })
}

if (typeof window.matchMedia !== 'function') {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  })
}

afterEach(() => {
  cleanup()
  clearAuthToken()
  resetConversationCache()
  resetLiteModeForTests()
  resetOrbStateForTests()
  resetNairForTests()
  resetMorningBriefForTests()
})
