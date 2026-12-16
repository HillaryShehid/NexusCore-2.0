// Small hand-off between the shell and the full-page chat. A command can run
// before the chat page mounts (for example from another route), so the last
// pending ask is kept until the chat consumes it.

export const NEXUS_ASK_EVENT = 'nexus:ask'
export const NEXUS_NEW_CHAT_EVENT = 'nexus:new-chat'
export const NEXUS_FOCUS_COMPOSER_EVENT = 'nexus:focus-composer'

export type NexusActivityState = 'idle' | 'listening' | 'thinking' | 'speaking'

export type NexusActivity = {
  state: NexusActivityState
  note: string | null
}

let pendingAsk: string | null = null
let pendingNewChat = false
let currentActivity: NexusActivity = { state: 'idle', note: null }
const activityListeners = new Set<(value: NexusActivity) => void>()

/** The full chat reports its live state so the docked mini orb can show it. */
export function publishNexusActivity(next: NexusActivity): void {
  if (currentActivity.state === next.state && currentActivity.note === next.note) {
    return
  }
  currentActivity = next
  activityListeners.forEach((listener) => listener(currentActivity))
}

export function subscribeNexusActivity(
  listener: (value: NexusActivity) => void,
): () => void {
  activityListeners.add(listener)
  return () => {
    activityListeners.delete(listener)
  }
}

export function getNexusActivity(): NexusActivity {
  return currentActivity
}

export function askNexus(text: string): void {
  const cleaned = text.trim()
  if (!cleaned) {
    return
  }
  pendingAsk = cleaned
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(NEXUS_ASK_EVENT, { detail: cleaned }))
  }
}

export function consumePendingAsk(): string | null {
  const value = pendingAsk
  pendingAsk = null
  return value
}

export function requestNewChat(): void {
  pendingNewChat = true
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(NEXUS_NEW_CHAT_EVENT))
  }
}

export function consumePendingNewChat(): boolean {
  const value = pendingNewChat
  pendingNewChat = false
  return value
}

export function focusComposer(): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(NEXUS_FOCUS_COMPOSER_EVENT))
  }
}
