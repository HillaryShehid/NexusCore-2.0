import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

type Listener = (event: Record<string, unknown>) => void

function serviceWorkerPath(): string {
  const local = resolve(process.cwd(), 'public/sw.js')
  return existsSync(local) ? local : resolve(process.cwd(), 'apps/web/public/sw.js')
}

function loadServiceWorker() {
  const source = readFileSync(serviceWorkerPath(), 'utf8')
  const listeners: Record<string, Listener> = {}
  const shown: Array<{ title: string; options: Record<string, unknown> }> = []
  const workerGlobal = {
    addEventListener: (type: string, listener: Listener) => {
      listeners[type] = listener
    },
    skipWaiting: () => undefined,
    clients: { claim: () => Promise.resolve() },
    registration: {
      showNotification: (title: string, options: Record<string, unknown>) => {
        shown.push({ title, options })
        return Promise.resolve()
      },
    },
    location: { origin: 'https://nexus.example' },
  }
  new Function('self', source)(workerGlobal)
  return { listeners, shown }
}

function deliverPush(
  listeners: Record<string, Listener>,
  payload: Record<string, unknown>,
): Promise<unknown> {
  let done: Promise<unknown> = Promise.resolve()
  listeners.push({
    data: { json: () => payload },
    waitUntil: (promise: Promise<unknown>) => {
      done = promise
    },
  })
  return done
}

describe('service worker push options', () => {
  it('keeps a routine notice quiet and not pinned', async () => {
    const { listeners, shown } = loadServiceWorker()
    await deliverPush(listeners, {
      title: 'New quote request',
      body: 'Review it in Business.',
      tag: 'nexus-notice-25',
      renotify: false,
      requireInteraction: false,
      vibrate: [200],
      silent: false,
      url: '/business',
    })

    expect(shown).toHaveLength(1)
    expect(shown[0].options.renotify).toBe(false)
    expect(shown[0].options.requireInteraction).toBe(false)
    expect(shown[0].options.vibrate).toEqual([200])
    expect(shown[0].options.silent).toBe(false)
  })

  it('lets an urgent notice ring and stay', async () => {
    const { listeners, shown } = loadServiceWorker()
    await deliverPush(listeners, {
      title: 'Publish failed: Shop',
      body: 'The Worker timed out.',
      tag: 'nexus-notice-26',
      renotify: true,
      requireInteraction: true,
      vibrate: [400, 200, 400],
      silent: false,
    })

    expect(shown[0].options.renotify).toBe(true)
    expect(shown[0].options.requireInteraction).toBe(true)
    expect(shown[0].options.vibrate).toEqual([400, 200, 400])
  })

  it('does not force renotify or requireInteraction for a payload without flags', async () => {
    const { listeners, shown } = loadServiceWorker()
    await deliverPush(listeners, { title: 'Old notice', body: 'Old body.' })

    expect(shown[0].options.renotify).toBe(false)
    expect(shown[0].options.requireInteraction).toBe(false)
  })
})
