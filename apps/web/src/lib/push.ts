import {
  deletePushSubscription,
  getPushConfig,
  isDemoMode,
  isDemoPath,
  savePushSubscription,
  type PushSubscriptionPayload,
} from './api'

export type PushState =
  | 'off'
  | 'asking'
  | 'on'
  | 'unsupported'
  | 'blocked'
  | 'unavailable'

export function pushSupported(): boolean {
  if (isDemoMode() || isDemoPath()) {
    return false
  }
  return (
    typeof window !== 'undefined' &&
    'serviceWorker' in navigator &&
    'PushManager' in window &&
    typeof Notification !== 'undefined'
  )
}

export function isStandalone(): boolean {
  if (typeof window === 'undefined') {
    return false
  }
  try {
    if (
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(display-mode: standalone)').matches
    ) {
      return true
    }
  } catch {
    // A browser without matchMedia is simply not standalone.
  }
  return Boolean((navigator as Navigator & { standalone?: boolean }).standalone)
}

export async function registerServiceWorker(): Promise<ServiceWorkerRegistration | null> {
  // The public demo never registers a service worker or asks for push.
  if (isDemoMode() || isDemoPath()) {
    return null
  }
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) {
    return null
  }
  try {
    return await navigator.serviceWorker.register('/sw.js')
  } catch {
    return null
  }
}

export function urlBase64ToUint8Array(value: string): Uint8Array {
  const padding = '='.repeat((4 - (value.length % 4)) % 4)
  const base64 = (value + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = atob(base64)
  const output = new Uint8Array(raw.length)
  for (let index = 0; index < raw.length; index += 1) {
    output[index] = raw.charCodeAt(index)
  }
  return output
}

function subscriptionPayload(
  subscription: PushSubscription,
): PushSubscriptionPayload | null {
  const json = subscription.toJSON()
  const endpoint = json.endpoint
  const p256dh = json.keys?.p256dh
  const auth = json.keys?.auth
  if (!endpoint || !p256dh || !auth) {
    return null
  }
  return { endpoint, keys: { p256dh, auth } }
}

export async function currentPushState(): Promise<PushState> {
  if (!pushSupported()) {
    return 'unsupported'
  }
  const config = await getPushConfig()
  if (!config.enabled) {
    return 'unavailable'
  }
  if (Notification.permission === 'denied') {
    return 'blocked'
  }
  if (Notification.permission !== 'granted') {
    return 'off'
  }

  const registration = await navigator.serviceWorker.getRegistration()
  const subscription = await registration?.pushManager.getSubscription()
  const payload = subscription ? subscriptionPayload(subscription) : null
  if (!payload) {
    return 'off'
  }

  // The browser subscription is shared by whoever signs in on this browser.
  // Save it again so the current account owns it and a database reset or a
  // switch between accounts cannot leave the panel showing a false "on".
  try {
    await savePushSubscription(payload)
  } catch {
    return 'off'
  }
  return 'on'
}

export async function subscribeToPush(): Promise<PushState> {
  if (!pushSupported()) {
    return 'unsupported'
  }
  if (Notification.permission === 'denied') {
    return 'blocked'
  }

  // Ask while the tap is still a user gesture. Awaiting the network first makes
  // Safari/iOS drop the permission request.
  const permission =
    Notification.permission === 'granted'
      ? 'granted'
      : await Notification.requestPermission()
  if (permission === 'denied') {
    return 'blocked'
  }
  if (permission !== 'granted') {
    return 'off'
  }

  const config = await getPushConfig()
  if (!config.enabled || !config.public_key) {
    return 'unavailable'
  }

  const registration = await registerServiceWorker()
  if (!registration) {
    throw new Error('The service worker could not start.')
  }
  const ready = await navigator.serviceWorker.ready
  const existing = await ready.pushManager.getSubscription()
  let subscription = existing
  if (!subscription) {
    try {
      subscription = await ready.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(config.public_key) as BufferSource,
      })
    } catch (caught) {
      if (caught instanceof DOMException && caught.name === 'NotAllowedError') {
        return 'blocked'
      }
      throw caught
    }
  }

  const payload = subscriptionPayload(subscription)
  if (!payload) {
    throw new Error('The browser returned an incomplete push subscription.')
  }
  await savePushSubscription(payload)
  return 'on'
}

export async function disablePush(): Promise<PushState> {
  if (!pushSupported()) {
    return 'unsupported'
  }
  const registration = await navigator.serviceWorker.getRegistration()
  const subscription = await registration?.pushManager.getSubscription()
  if (!subscription) {
    return 'off'
  }

  try {
    await deletePushSubscription(subscription.endpoint)
  } catch {
    // The server may be unreachable. Unsubscribing locally still stops the ring;
    // the next push to the stale endpoint is removed when it reports 410.
  }
  await subscription.unsubscribe()
  return 'off'
}
