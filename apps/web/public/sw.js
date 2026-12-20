/* Nexus service worker: receives Web Push and opens the reminder on tap. */
self.addEventListener('install', () => {
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim())
})

self.addEventListener('push', (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = { body: event.data ? event.data.text() : 'A reminder is due.' }
  }

  const title = data.title || 'Nexus reminder'
  const body = data.body || data.text || 'A reminder is due.'
  // Use the payload flags. A routine notice must not force renotify or
  // requireInteraction, so an old or low-priority notice cannot keep ringing.
  const options = {
    body,
    icon: data.icon || '/icons/icon-192.png',
    badge: data.badge || '/icons/icon-192.png',
    tag: data.tag || 'nexus-reminder',
    renotify: data.renotify === true,
    requireInteraction: data.requireInteraction === true,
    vibrate: data.vibrate || [200],
    silent: data.silent === true,
    timestamp: data.timestamp || Date.now(),
    data: {
      url: data.url || '/',
      text: data.text || body,
      conversation_id: data.conversation_id || null,
      message_id: data.message_id ?? null,
      reminder_id: data.reminder_id ?? null,
    },
  }

  event.waitUntil(self.registration.showNotification(title, options))
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const data = event.notification.data || {}
  const target = new URL(data.url || '/', self.location.origin).href

  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({
        type: 'window',
        includeUncontrolled: true,
      })
      const existing = windows.find(
        (client) => new URL(client.url).origin === self.location.origin,
      )
      if (existing) {
        const existingUrl = new URL(existing.url)
        if (existingUrl.pathname !== '/') {
          // The app is open on another route. Load the reminder URL so the
          // conversation query is handled by the page, then focus it.
          try {
            await existing.navigate(target)
          } catch {
            existing.postMessage({
              type: 'nexus:reminder',
              text: data.text || data.body || '',
              conversation_id: data.conversation_id || null,
              message_id: data.message_id ?? null,
            })
          }
        } else {
          try {
            await existing.focus()
          } catch {
            // Focus can fail on some mobile browsers; the message still helps.
          }
          existing.postMessage({
            type: 'nexus:reminder',
            text: data.text || data.body || '',
            conversation_id: data.conversation_id || null,
            message_id: data.message_id ?? null,
          })
        }
        return
      }
      await self.clients.openWindow(target)
    })(),
  )
})
