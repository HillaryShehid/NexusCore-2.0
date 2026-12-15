import { useEffect, useState } from 'react'
import { ApiError } from '../../lib/api'
import {
  currentPushState,
  disablePush,
  pushSupported,
  subscribeToPush,
  type PushState,
} from '../../lib/push'
import { currentNotificationPermission } from './panelModel'

/**
 * Owns the browser notification and push subscription state. Keeping it out
 * of NexusPanel leaves the panel focused on the conversation itself.
 */
export default function usePushNotifications() {
  const [notificationPermission, setNotificationPermission] = useState<
    NotificationPermission | 'unsupported'
  >(() => currentNotificationPermission())
  const [pushAvailable] = useState(() => pushSupported())
  const [pushState, setPushState] = useState<PushState>(() =>
    pushSupported() ? 'off' : 'unsupported',
  )
  const [pushBusy, setPushBusy] = useState(false)
  const [pushError, setPushError] = useState<string | null>(null)

  useEffect(() => {
    if (!pushAvailable) {
      return
    }
    let cancelled = false
    void currentPushState()
      .then((state) => {
        if (!cancelled) setPushState(state)
      })
      .catch(() => {
        if (!cancelled) setPushState('off')
      })
    return () => {
      cancelled = true
    }
  }, [pushAvailable])

  async function enableNotifications() {
    if (typeof Notification === 'undefined') {
      return
    }
    try {
      setNotificationPermission(await Notification.requestPermission())
    } catch {
      setNotificationPermission(currentNotificationPermission())
    }
  }

  async function enablePush() {
    if (pushBusy || !pushAvailable) {
      return
    }
    setPushBusy(true)
    setPushError(null)
    setPushState('asking')
    try {
      const next = await subscribeToPush()
      setPushState(next)
      setNotificationPermission(currentNotificationPermission())
      if (next === 'off') {
        setPushError('Phone ringing is off. Allow notifications to turn it on.')
      }
    } catch (caught) {
      setPushState('off')
      setPushError(
        caught instanceof ApiError ? caught.message : 'Could not turn on phone ringing.',
      )
    } finally {
      setPushBusy(false)
    }
  }

  async function turnOffPush() {
    if (pushBusy || !pushAvailable) {
      return
    }
    setPushBusy(true)
    setPushError(null)
    try {
      setPushState(await disablePush())
    } catch (caught) {
      setPushError(
        caught instanceof ApiError ? caught.message : 'Could not turn off phone ringing.',
      )
    } finally {
      setPushBusy(false)
    }
  }

  return {
    notificationPermission,
    pushState,
    pushBusy,
    pushError,
    enableNotifications,
    enablePush,
    turnOffPush,
  }
}
