import type { ChatSource } from '../../lib/api'

export const CONVERSATION_STORAGE_KEY = 'nexuscore.conversation_id'
export const REMINDER_VOICE_STORAGE_KEY = 'nexuscore.reminder_voice'
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024
export const MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
export const DOCUMENT_MARKER = '[document attached]'
export const DOCUMENT_EXTENSIONS = ['pdf', 'docx', 'txt', 'md', 'csv', 'json']
export const POLL_MS = 5000
// The backend stores this marker so a saved conversation is honest about the
// image. It is rendered as a label, never as body text.
export const ATTACHMENT_MARKER = '[image attached]'
export const IMAGE_ONLY_PROMPT = 'What is in this image?'

export type View = 'chat' | 'memory' | 'reminders'

export function asSource(value: string | null): ChatSource | null {
  return value === 'mock' || value === 'model' || value === 'reminder' || value === 'local'
    ? value
    : null
}

export function currentNotificationPermission(): NotificationPermission | 'unsupported' {
  return typeof Notification === 'undefined' ? 'unsupported' : Notification.permission
}

export function dueLabel(value: string, timeZone?: string): string {
  const due = new Date(value)
  if (Number.isNaN(due.getTime())) {
    return value
  }
  try {
    return due.toLocaleString(undefined, {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      ...(timeZone ? { timeZone } : {}),
    })
  } catch {
    return due.toLocaleString(undefined, {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    })
  }
}

export function tabClass(active: boolean): string {
  return `nx-chat-tab rounded-lg px-2.5 py-1 text-[10px] font-medium transition ${
    active ? 'bg-teal/10 text-teal' : 'text-slate-500 hover:text-slate-300'
  }`
}

export function hourInZone(date: Date, timeZone?: string): number {
  if (!timeZone) return date.getHours()
  try {
    const formatted = new Intl.DateTimeFormat('en-US', {
      hour: 'numeric',
      hour12: false,
      timeZone,
    }).format(date)
    return Number(formatted) % 24
  } catch {
    return date.getHours()
  }
}

export function currentGreeting(date = new Date(), timeZone?: string): string {
  const hour = hourInZone(date, timeZone)
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

/** Plain date and local time in the account timezone for the chat header. */
export function dateLine(date: Date, timeZone: string): string {
  const zone = timeZone.trim()
  try {
    const day = new Intl.DateTimeFormat(undefined, {
      weekday: 'long',
      month: 'long',
      day: 'numeric',
      year: 'numeric',
      timeZone: zone,
    }).format(date)
    const time = new Intl.DateTimeFormat(undefined, {
      hour: 'numeric',
      minute: '2-digit',
      timeZone: zone,
      timeZoneName: 'short',
    }).format(date)
    return `${day} · ${time} · ${zone}`
  } catch {
    return new Intl.DateTimeFormat(undefined, { dateStyle: 'full' }).format(date)
  }
}

