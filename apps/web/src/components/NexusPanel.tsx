import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react'
import {
  ApiError,
  cancelReminder,
  deleteMemory,
  getConversation,
  getGreeting,
  getServerClock,
  isDemoMode,
  listMemories,
  listReminders,
  markConversationRead,
  sendChat,
  type ChatMessage,
  type ChatSource,
  type ClockInfo,
  type Greeting,
  type Memory,
  type Reminder,
} from '../lib/api'
import {
  currentPushState,
  disablePush,
  isStandalone,
  pushSupported,
  subscribeToPush,
  type PushState,
} from '../lib/push'
import { createSpeechRecognition, speechSupport, type SpeechRecognitionLike } from '../lib/speech'
import { readStored, writeStored } from '../lib/storage'
import { useAccountTimezone, useDisplayName } from '../lib/auth'
import {
  consumePendingAsk,
  consumePendingNewChat,
  NEXUS_ASK_EVENT,
  NEXUS_FOCUS_COMPOSER_EVENT,
  NEXUS_NEW_CHAT_EVENT,
} from '../lib/nexusBus'

export const CONVERSATION_STORAGE_KEY = 'nexuscore.conversation_id'
export const REMINDER_VOICE_STORAGE_KEY = 'nexuscore.reminder_voice'
const MAX_IMAGE_BYTES = 5 * 1024 * 1024
const POLL_MS = 5000
// The backend stores this marker so a saved conversation is honest about the
// image. It is rendered as a label, never as body text.
const ATTACHMENT_MARKER = '[image attached]'
const IMAGE_ONLY_PROMPT = 'What is in this image?'

type View = 'chat' | 'memory' | 'reminders'

function asSource(value: string | null): ChatSource | null {
  return value === 'mock' || value === 'model' || value === 'reminder' ? value : null
}

function currentNotificationPermission(): NotificationPermission | 'unsupported' {
  return typeof Notification === 'undefined' ? 'unsupported' : Notification.permission
}

function dueLabel(value: string, timeZone?: string): string {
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

function tabClass(active: boolean): string {
  return `nx-chat-tab rounded-lg px-2.5 py-1 text-[10px] font-medium transition ${
    active ? 'bg-teal/10 text-teal' : 'text-slate-500 hover:text-slate-300'
  }`
}

function hourInZone(date: Date, timeZone?: string): number {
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

function currentGreeting(date = new Date(), timeZone?: string): string {
  const hour = hourInZone(date, timeZone)
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

/** Plain date and local time in the account timezone for the chat header. */
function dateLine(date: Date, timeZone: string): string {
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

function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === 'user'
  const suffix = `\n\n${ATTACHMENT_MARKER}`
  const hasAttachment = isUser && message.content.endsWith(suffix)
  const body = hasAttachment ? message.content.slice(0, -suffix.length) : message.content
  return (
    <div className={`nx-message-row flex ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`nx-bubble max-w-[86%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
          isUser ? 'nx-bubble-user' : 'nx-bubble-assistant'
        } ${
          isUser
            ? 'border border-teal/20 bg-teal/10 text-slate-100'
            : 'border border-line bg-ink/70 text-slate-300'
        }`}
      >
        <p className="whitespace-pre-wrap">{body}</p>
        {hasAttachment && (
          <p className="mt-1 text-[9px] uppercase tracking-[0.14em] text-teal/60">
            Image attached
          </p>
        )}
        {message.unread && message.source === 'reminder' && (
          <p className="mt-1 text-[9px] uppercase tracking-[0.14em] text-teal/70">
            New reminder
          </p>
        )}
      </div>
    </div>
  )
}

type NexusPanelProps = {
  /** 'panel' is the floating assistant; 'page' is the full-width chat home. */
  variant?: 'panel' | 'page'
  /** The shell provides its own orb in the command bar. */
  showLauncher?: boolean
}

function NexusPanel({ variant = 'panel', showLauncher = true }: NexusPanelProps = {}) {
  const isPage = variant === 'page'
  const demo = isDemoMode()
  const displayName = useDisplayName()
  const accountTimezone = useAccountTimezone()
  const [clockInfo, setClockInfo] = useState<ClockInfo | null>(null)
  const [open, setOpen] = useState(isPage)
  const visible = isPage || open
  const [view, setView] = useState<View>('chat')
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [restoring, setRestoring] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [mode, setMode] = useState<ChatSource | null>(null)
  const [memories, setMemories] = useState<Memory[]>([])
  const [loadingMemories, setLoadingMemories] = useState(false)
  const [memoryError, setMemoryError] = useState<string | null>(null)
  const [forgettingId, setForgettingId] = useState<number | null>(null)
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [loadingReminders, setLoadingReminders] = useState(false)
  const [reminderError, setReminderError] = useState<string | null>(null)
  const [cancellingId, setCancellingId] = useState<number | null>(null)
  const [reminderVoice, setReminderVoice] = useState(
    () => readStored(REMINDER_VOICE_STORAGE_KEY) === 'on',
  )
  const [notificationPermission, setNotificationPermission] = useState<
    NotificationPermission | 'unsupported'
  >(() => currentNotificationPermission())
  const [pushAvailable] = useState(() => pushSupported())
  const [pushState, setPushState] = useState<PushState>(() =>
    pushSupported() ? 'off' : 'unsupported',
  )
  const [pushBusy, setPushBusy] = useState(false)
  const [pushError, setPushError] = useState<string | null>(null)
  const [returnedLate, setReturnedLate] = useState<{ due: string } | null>(null)
  const [greeting, setGreeting] = useState<Greeting | null>(null)
  const [image, setImage] = useState<string | null>(null)
  const [imageName, setImageName] = useState<string | null>(null)
  const [imageError, setImageError] = useState<string | null>(null)
  const [retryAt, setRetryAt] = useState<number | null>(null)
  const [retryLeft, setRetryLeft] = useState(0)

  // Read the real server clock for this account's timezone and refresh it, so
  // a wrong device clock never changes the date shown in chat.
  useEffect(() => {
    let cancelled = false
    const sync = () => {
      getServerClock()
        .then((info) => {
          if (!cancelled) setClockInfo(info)
        })
        .catch(() => {
          // Keep the local display if the clock endpoint is unreachable.
        })
    }
    sync()
    const timer = window.setInterval(sync, 30_000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [accountTimezone])

  const clockNow = clockInfo ? new Date(clockInfo.now) : new Date()
  const todayLine = clockInfo?.date_line || dateLine(clockNow, accountTimezone)
  const [speech] = useState(() => speechSupport())
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [voiceError, setVoiceError] = useState<string | null>(null)
  // The page-only effect below consumes the pending ask, so StrictMode's double
  // effect run cannot send the same question twice.
  const [queuedAsk, setQueuedAsk] = useState<string | null>(null)
  const recognition = useRef<SpeechRecognitionLike | null>(null)
  const composerInput = useRef<HTMLInputElement | null>(null)
  const transcript = useRef('')
  const ignoreTranscript = useRef(false)
  const knownMessageIds = useRef<Set<number>>(new Set())
  const restored = useRef(false)
  const reminderVoiceRef = useRef(reminderVoice)
  const spokenReminderIds = useRef<Set<number>>(new Set())
  const conversationId = useRef<string | null>(readStored(CONVERSATION_STORAGE_KEY))
  const scroller = useRef<HTMLDivElement | null>(null)
  const filePicker = useRef<HTMLInputElement | null>(null)

  const refreshMemories = useCallback(async () => {
    setLoadingMemories(true)
    setMemoryError(null)
    try {
      const stored = await listMemories()
      setMemories(Array.isArray(stored) ? stored : [])
    } catch (caught) {
      setMemoryError(
        caught instanceof ApiError ? caught.message : 'Could not load what Nexus remembers.',
      )
    } finally {
      setLoadingMemories(false)
    }
  }, [])

  const refreshReminders = useCallback(async () => {
    setLoadingReminders(true)
    setReminderError(null)
    try {
      const stored = await listReminders()
      setReminders(Array.isArray(stored) ? stored : [])
    } catch (caught) {
      setReminderError(
        caught instanceof ApiError ? caught.message : 'Could not load your reminders.',
      )
    } finally {
      setLoadingReminders(false)
    }
  }, [])

  useEffect(() => {
    // A notification tap opens /?reminder=1&conversation=...&message=....
    // Use that conversation, speak the reminder if voice is on, then clean the
    // URL so a refresh does not speak it again.
    const params = new URLSearchParams(window.location.search)
    let pushedMessageId: number | null = null
    if (params.get('reminder') === '1') {
      const pushedConversation = params.get('conversation')
      const rawMessage = params.get('message')
      if (pushedConversation) {
        conversationId.current = pushedConversation
        writeStored(CONVERSATION_STORAGE_KEY, pushedConversation)
      }
      if (rawMessage) {
        const parsed = Number(rawMessage)
        if (Number.isFinite(parsed)) {
          pushedMessageId = parsed
        }
      }
      const clean = new URL(window.location.href)
      clean.searchParams.delete('reminder')
      clean.searchParams.delete('conversation')
      clean.searchParams.delete('message')
      window.history.replaceState({}, '', `${clean.pathname}${clean.search}${clean.hash}`)
    }

    const stored = conversationId.current
    if (!stored) {
      restored.current = true
      return
    }

    let cancelled = false
    setRestoring(true)
    getConversation(stored)
      .then((conversation) => {
        if (cancelled) return
        knownMessageIds.current = new Set(conversation.messages.map((message) => message.id))
        restored.current = true
        setMessages(conversation.messages)
        const lastAssistant = [...conversation.messages]
          .reverse()
          .find((message) => message.role === 'assistant')
        setMode(asSource(lastAssistant?.source ?? null))
        // The backend can deliver on time while this page is closed. On return,
        // say plainly that the reminder reached the user late and when it was due.
        const awayReminder = [...conversation.messages]
          .reverse()
          .find(
            (message) =>
              message.role === 'assistant' &&
              message.source === 'reminder' &&
              message.unread &&
              message.reminder_due_at &&
              Date.now() - new Date(message.reminder_due_at).getTime() > 10_000 &&
              !message.content.includes('This reminder is late.'),
          )
        setReturnedLate(
          awayReminder?.reminder_due_at ? { due: awayReminder.reminder_due_at } : null,
        )
        if (pushedMessageId !== null) {
          setOpen(true)
          setView('chat')
          const pushed = conversation.messages.find(
            (message) => message.id === pushedMessageId,
          )
          if (pushed) {
            speakReminder(pushed.id, pushed.content, { force: true })
          }
        }
      })
      .catch(() => {
        if (cancelled) return
        knownMessageIds.current = new Set()
        restored.current = true
        conversationId.current = null
        writeStored(CONVERSATION_STORAGE_KEY, null)
      })
      .finally(() => {
        if (!cancelled) setRestoring(false)
      })

    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (visible) {
      void refreshMemories()
      void refreshReminders()
    }
  }, [visible, refreshMemories, refreshReminders])

  // Nexus opens the conversation itself: the greeting is built from the clock,
  // the last conversation and stored facts, so it is never invented.
  const loadGreeting = useCallback(async () => {
    try {
      setGreeting(await getGreeting())
    } catch {
      setGreeting(null)
    }
  }, [])

  useEffect(() => {
    if (visible) {
      void loadGreeting()
    }
  }, [visible, loadGreeting])

  useEffect(() => {
    const node = scroller.current
    if (node) {
      node.scrollTop = node.scrollHeight
    }
  }, [messages, sending, visible, view])

  useEffect(() => {
    reminderVoiceRef.current = reminderVoice
  }, [reminderVoice])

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

  // A notification tap on an already-open page posts the reminder here. Speak
  // it only when the reminder voice setting is on.
  useEffect(() => {
    if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) {
      return
    }
    const onMessage = (event: MessageEvent) => {
      const data = event.data as {
        type?: string
        text?: string
        message_id?: number | null
      } | null
      if (data?.type !== 'nexus:reminder' || typeof data.text !== 'string') {
        return
      }
      setOpen(true)
      setView('chat')
      speakReminder(data.message_id, data.text, { force: true })
    }
    navigator.serviceWorker.addEventListener('message', onMessage)
    return () => navigator.serviceWorker.removeEventListener('message', onMessage)
  }, [])

  // Polling is how Nexus speaks first. It runs while the page is open, even
  // when the panel is closed, so a due reminder can notify and speak.
  useEffect(() => {
    if (sending) {
      return
    }

    const timer = window.setInterval(() => {
      const conversation = conversationId.current
      if (!conversation || !restored.current) {
        return
      }

      getConversation(conversation)
        .then((current) => {
          const newMessages = current.messages.filter(
            (message) => !knownMessageIds.current.has(message.id),
          )
          if (newMessages.length === 0) {
            return
          }
          for (const message of newMessages) {
            knownMessageIds.current.add(message.id)
          }

          setMessages((existing) => {
            let next = existing
            for (const message of newMessages) {
              if (message.role !== 'user') continue
              const optimistic = next.findIndex(
                (item) =>
                  item.id < 0 && item.role === 'user' && item.content === message.content,
              )
              if (optimistic >= 0) {
                next = [...next.slice(0, optimistic), ...next.slice(optimistic + 1)]
              }
            }
            return [...next, ...newMessages]
          })

          let reminderArrived = false
          for (const message of newMessages) {
            if (message.source === 'reminder' && message.role === 'assistant' && message.unread) {
              reminderArrived = true
              announceReminder(message)
            }
          }
          if (reminderArrived) {
            void refreshReminders()
          }
        })
        .catch(() => {
          // The backend can be briefly unreachable; the next poll retries.
        })
    }, POLL_MS)

    return () => window.clearInterval(timer)
  }, [sending, refreshReminders])

  // A reminder stays unread until the conversation is actually on screen.
  useEffect(() => {
    if (!visible || view !== 'chat') {
      return
    }
    const conversation = conversationId.current
    if (!conversation) {
      return
    }

    let cancelled = false
    markConversationRead(conversation)
      .then(() => {
        if (cancelled) return
        setMessages((current) =>
          current.some((message) => message.unread)
            ? current.map((message) =>
                message.unread ? { ...message, unread: false } : message,
              )
            : current,
        )
      })
      .catch(() => {
        // Reading is best effort; a failed call leaves the marker in place.
      })

    return () => {
      cancelled = true
    }
  }, [visible, view, messages.length])

  // A keyless rate limit is a wait, not a crash: count the real seconds down
  // and clear the message when the window ends. The conversation stays put.
  useEffect(() => {
    if (retryAt === null) {
      setRetryLeft(0)
      return
    }
    const tick = () => {
      const left = Math.max(0, Math.ceil((retryAt - Date.now()) / 1000))
      setRetryLeft(left)
      if (left === 0) {
        setRetryAt(null)
        setError(null)
      }
    }
    tick()
    const timer = window.setInterval(tick, 500)
    return () => window.clearInterval(timer)
  }, [retryAt])

  // The command bar orb and quick actions drive this same component.
  useEffect(() => {
    const toggle = () => {
      if (isPage) return
      // The orb can close the panel too; never leave the mic recording.
      cancelListening()
      setOpen((current) => !current)
    }
    window.addEventListener('nexus:toggle', toggle)
    return () => window.removeEventListener('nexus:toggle', toggle)
  }, [isPage])

  // Page-only hand-offs from the command palette and command bar.
  useEffect(() => {
    if (!isPage) {
      return
    }
    const onAsk = (event: Event) => {
      const detail = (event as CustomEvent<string>).detail
      const pending = consumePendingAsk()
      const text = typeof detail === 'string' && detail.trim() ? detail : pending
      if (text) setQueuedAsk(text.trim())
    }
    const onNewChat = () => {
      consumePendingNewChat()
      startNewConversation()
    }
    const onFocusComposer = () => {
      composerInput.current?.focus()
      composerInput.current?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
    }
    window.addEventListener(NEXUS_ASK_EVENT, onAsk)
    window.addEventListener(NEXUS_NEW_CHAT_EVENT, onNewChat)
    window.addEventListener(NEXUS_FOCUS_COMPOSER_EVENT, onFocusComposer)
    const pendingAsk = consumePendingAsk()
    if (pendingAsk) setQueuedAsk(pendingAsk)
    if (consumePendingNewChat()) startNewConversation()
    return () => {
      window.removeEventListener(NEXUS_ASK_EVENT, onAsk)
      window.removeEventListener(NEXUS_NEW_CHAT_EVENT, onNewChat)
      window.removeEventListener(NEXUS_FOCUS_COMPOSER_EVENT, onFocusComposer)
    }
    // startNewConversation only uses refs and state setters from this render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPage])

  useEffect(() => {
    if (!isPage || !queuedAsk || sending || retryLeft > 0) {
      return
    }
    const text = queuedAsk
    setQueuedAsk(null)
    void deliver(text, null, false)
    // deliver is intentionally read from the render that is ready to send.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPage, queuedAsk, sending, retryLeft])

  // Keep the composer above the software keyboard on phones. Where the browser
  // resizes the visual viewport, expose its height and hide the bottom chrome.
  useEffect(() => {
    if (!isPage || typeof window === 'undefined' || !window.visualViewport) {
      return
    }
    const viewport = window.visualViewport
    const root = document.documentElement
    const update = () => {
      const keyboard = Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop)
      const openKeyboard = keyboard > 120
      document.body.classList.toggle('nx-keyboard-open', openKeyboard)
      root.style.setProperty('--nx-vh', `${Math.round(viewport.height)}px`)
    }
    viewport.addEventListener('resize', update)
    viewport.addEventListener('scroll', update)
    update()
    return () => {
      viewport.removeEventListener('resize', update)
      viewport.removeEventListener('scroll', update)
      document.body.classList.remove('nx-keyboard-open')
      root.style.removeProperty('--nx-vh')
    }
  }, [isPage])

  // Never leave the mic or a spoken reply running after the panel unmounts.
  useEffect(() => {
    return () => {
      ignoreTranscript.current = true
      recognition.current?.abort()
      if (speech.synthesis) {
        window.speechSynthesis?.cancel()
      }
    }
  }, [speech.synthesis])

  function pickImage(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) {
      return
    }
    if (!file.type.startsWith('image/')) {
      setImageError('Choose an image file.')
      return
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setImageError('That image is larger than 5 MB.')
      return
    }

    const reader = new FileReader()
    reader.onload = () => {
      setImage(String(reader.result))
      setImageName(file.name)
      setImageError(null)
    }
    reader.onerror = () => setImageError('Could not read that image.')
    reader.readAsDataURL(file)
  }

  function removeImage() {
    setImage(null)
    setImageName(null)
    setImageError(null)
  }

  function stopSpeaking() {
    if (speech.synthesis) {
      window.speechSynthesis?.cancel()
    }
    setSpeaking(false)
  }

  function speakReply(text: string) {
    if (!speech.synthesis || !text.trim()) {
      return
    }
    try {
      const synth = window.speechSynthesis
      synth.cancel()
      const utterance = new SpeechSynthesisUtterance(text)
      utterance.onend = () => setSpeaking(false)
      utterance.onerror = () => setSpeaking(false)
      setSpeaking(true)
      synth.speak(utterance)
    } catch {
      setSpeaking(false)
      setVoiceError('Could not play the spoken reply.')
    }
  }

  function speakReminder(
    id: number | null | undefined,
    text: string,
    options: { force?: boolean } = {},
  ) {
    if (!reminderVoiceRef.current) {
      return
    }
    if (typeof id === 'number') {
      if (!options.force && spokenReminderIds.current.has(id)) {
        return
      }
      spokenReminderIds.current.add(id)
    }
    speakReply(text)
  }

  function announceReminder(message: ChatMessage) {
    // This is the open-page fallback, so it runs even when phone ringing is on.
    // A same-tag notification replaces the push copy if both arrive.
    if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      try {
        const options: NotificationOptions & { vibrate?: number[] } = {
          body: message.content,
          tag: `nexus-reminder-${message.id}`,
          requireInteraction: true,
          vibrate: [500, 250, 500, 250, 500],
          silent: false,
        }
        const notification = new Notification('Nexus reminder', options)
        notification.onclick = () => {
          window.focus()
          setOpen(true)
          setView('chat')
          speakReminder(message.id, message.content, { force: true })
        }
      } catch {
        // Some browsers only allow notifications from a service worker.
      }
    }
    speakReminder(message.id, message.content)
  }

  function stopListening() {
    recognition.current?.stop()
  }

  function cancelListening() {
    // Leaving the mic (close, new chat, another view) discards the recording.
    // It must never submit words the user did not finish sending.
    const instance = recognition.current
    recognition.current = null
    transcript.current = ''
    ignoreTranscript.current = true
    setListening(false)
    if (instance) {
      try {
        instance.abort()
      } catch {
        // An already-stopped recogniser has nothing to abort.
      }
    }
  }

  function togglePanel() {
    if (isPage) {
      composerInput.current?.focus()
      return
    }
    if (open) {
      // Closing the panel must never leave the microphone recording.
      cancelListening()
    }
    setOpen(!open)
  }

  function startListening() {
    if (listening) {
      stopListening()
      return
    }
    if (!speech.recognition) {
      setVoiceError('Voice input is not supported in this browser.')
      return
    }
    const instance = createSpeechRecognition()
    if (!instance) {
      setVoiceError('Voice input is not supported in this browser.')
      return
    }

    // The mic is push-to-talk: stop any spoken reply before recording, so
    // Nexus does not record its own voice.
    stopSpeaking()
    setVoiceError(null)
    transcript.current = ''
    ignoreTranscript.current = false
    instance.continuous = false
    instance.interimResults = true
    instance.lang = navigator.language || 'en-US'
    instance.onresult = (event) => {
      let heard = ''
      for (let index = 0; index < event.results.length; index += 1) {
        heard += event.results[index][0].transcript
      }
      if (heard.trim()) {
        transcript.current = heard.trim()
      }
    }
    instance.onerror = (event) => {
      setListening(false)
      recognition.current = null
      transcript.current = ''
      if (event.error === 'aborted') {
        return
      }
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        setVoiceError('Microphone permission was blocked.')
      } else if (event.error === 'no-speech') {
        setVoiceError('No speech was heard. Try again.')
      } else {
        setVoiceError('Voice input stopped. Try again.')
      }
    }
    instance.onend = () => {
      setListening(false)
      recognition.current = null
      const said = transcript.current.trim()
      transcript.current = ''
      if (ignoreTranscript.current) {
        ignoreTranscript.current = false
        return
      }
      if (!said) {
        return
      }
      setInput(said)
      // The transcript uses the same send path as typed chat, including the
      // saved conversation and the keyless countdown.
      void deliver(said, image, true)
    }
    recognition.current = instance
    try {
      instance.start()
      setListening(true)
    } catch {
      recognition.current = null
      setListening(false)
      setVoiceError('Voice input could not start.')
    }
  }

  async function deliver(text: string, attached: string | null, speak: boolean) {
    if (!text || sending || retryLeft > 0) {
      return
    }

    stopSpeaking()
    setError(null)
    setInput('')
    setImageError(null)
    setSending(true)
    // A poll that overlaps a failed send can find the same user message in
    // the database. Negative ids mark the optimistic copy so it can be removed.
    const optimisticId = -Date.now()
    setMessages((current) => [
      ...current,
      {
        id: optimisticId,
        role: 'user',
        content: text,
        source: null,
        created_at: new Date().toISOString(),
      },
    ])

    try {
      const reply = await sendChat(text, conversationId.current, attached, accountTimezone)
      conversationId.current = reply.conversation_id
      writeStored(CONVERSATION_STORAGE_KEY, reply.conversation_id)
      // The attachment is kept until the send succeeds, so a provider error
      // does not make the user pick the file again.
      setImage(null)
      setImageName(null)
      const userId = reply.user_message_id ?? optimisticId
      knownMessageIds.current.add(userId)
      setMessages((current) =>
        current.map((message) =>
          message.id === optimisticId ? { ...message, id: userId } : message,
        ),
      )
      const assistantId = reply.assistant_message_id ?? Date.now() + 1
      knownMessageIds.current.add(assistantId)
      setMessages((current) => [
        ...current,
        {
          id: assistantId,
          role: 'assistant',
          content: reply.reply,
          source: reply.source,
          created_at: reply.created_at,
        },
      ])
      setMode(reply.source)
      if (speak) {
        speakReply(reply.reply)
      }
      if (reply.reminder) {
        void refreshReminders()
      }
      // A reply may have marked a durable fact, so the list can have changed.
      void refreshMemories()
    } catch (caught) {
      setInput(text)
      // Never speak an error: a keyless wait stays silent and shows the
      // existing countdown banner instead.
      if (caught instanceof ApiError) {
        // The backend saved the user message before the limit. Keep its
        // conversation id so the retry continues the same thread.
        if (caught.conversationId) {
          conversationId.current = caught.conversationId
          writeStored(CONVERSATION_STORAGE_KEY, caught.conversationId)
        }
        setError(caught.message)
        if (caught.retryAfter && caught.retryAfter > 0) {
          setRetryLeft(caught.retryAfter)
          setRetryAt(Date.now() + caught.retryAfter * 1000)
        } else {
          setRetryAt(null)
        }
      } else {
        setError('Something went wrong sending that message.')
        setRetryAt(null)
      }
    } finally {
      setSending(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const attached = image
    const text = input.trim() || (attached ? IMAGE_ONLY_PROMPT : '')
    if ((!text && !attached) || sending || retryLeft > 0) {
      return
    }
    await deliver(text, attached, false)
  }

  async function forgetMemory(id: number) {
    setMemoryError(null)
    setForgettingId(id)
    try {
      await deleteMemory(id)
      setMemories((current) => current.filter((memory) => memory.id !== id))
    } catch (caught) {
      setMemoryError(
        caught instanceof ApiError ? caught.message : 'Could not forget that fact.',
      )
    } finally {
      setForgettingId(null)
    }
  }

  async function removeReminder(id: number) {
    setReminderError(null)
    setCancellingId(id)
    try {
      await cancelReminder(id)
      setReminders((current) => current.filter((reminder) => reminder.id !== id))
    } catch (caught) {
      setReminderError(
        caught instanceof ApiError ? caught.message : 'Could not cancel that reminder.',
      )
    } finally {
      setCancellingId(null)
    }
  }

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

  function toggleReminderVoice() {
    const next = !reminderVoice
    setReminderVoice(next)
    writeStored(REMINDER_VOICE_STORAGE_KEY, next ? 'on' : 'off')
  }

  function startNewConversation() {
    cancelListening()
    stopSpeaking()
    setVoiceError(null)
    conversationId.current = null
    writeStored(CONVERSATION_STORAGE_KEY, null)
    knownMessageIds.current = new Set()
    restored.current = true
    setMessages([])
    setMode(null)
    setReturnedLate(null)
    setError(null)
    setRetryAt(null)
    setRetryLeft(0)
    setInput('')
    removeImage()
    setView('chat')
    void loadGreeting()
  }

  const statusLabel =
    mode === 'model'
      ? 'Model connected'
      : mode === 'mock'
        ? 'Mock mode'
        : mode === 'reminder'
          ? 'Reminder'
          : 'Ready'
  const unreadReminders = messages.filter(
    (message) => message.unread && message.source === 'reminder',
  ).length
  const speechNote = demo
    ? 'Voice input and spoken replies are off in demo mode.'
    : !speech.recognition
      ? speech.synthesis
        ? 'Voice input is not supported in this browser. Use Chrome or Edge.'
        : 'Voice is not supported in this browser. Use Chrome or Edge.'
      : !speech.synthesis
        ? 'Spoken replies are not supported in this browser.'
        : null

  const conversation = (
    <section
      aria-label="Nexus conversation"
      className={isPage ? 'nexus-panel nexus-panel-page' : 'nexus-panel'}
      id="nexus-panel"
    >
      <header
        className={
          isPage
            ? 'nx-chat-panel-head'
            : 'nx-chat-panel-head flex items-center justify-between gap-3 border-b border-line/80 px-4 py-3'
        }
      >
        <div>
          <p className="nx-chat-panel-kicker text-[10px] font-semibold uppercase tracking-[0.18em] text-teal/80">
            Nexus
          </p>
          <p className="nx-chat-panel-status mt-0.5 text-[10px] text-slate-500">
            {statusLabel}
          </p>
          {!isPage && (
            <p className="nx-chat-panel-date mt-0.5 text-[10px] text-slate-500">
              {todayLine}
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button
            className="nx-new-chat-button rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-slate-200"
            onClick={startNewConversation}
            type="button"
          >
            New chat
          </button>
          {!isPage && (
            <button
              aria-label="Close Nexus panel"
              className="rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-slate-200"
              onClick={() => {
                cancelListening()
                setOpen(false)
              }}
              type="button"
            >
              Close
            </button>
          )}
        </div>
      </header>

      <div
        className="nx-chat-tabs flex flex-wrap items-center gap-1 border-b border-line/70 px-3 py-2"
        role="group"
        aria-label="Nexus views"
      >
            <button
              aria-pressed={view === 'chat'}
              className={tabClass(view === 'chat')}
              onClick={() => setView('chat')}
              type="button"
            >
              Chat{unreadReminders > 0 ? ` (${unreadReminders})` : ''}
            </button>
            <button
              aria-pressed={view === 'memory'}
              className={tabClass(view === 'memory')}
              onClick={() => {
                cancelListening()
                setView('memory')
                void refreshMemories()
              }}
              type="button"
            >
              Remembers ({memories.length})
            </button>
            <button
              aria-pressed={view === 'reminders'}
              className={tabClass(view === 'reminders')}
              data-tour="reminders"
              onClick={() => {
                cancelListening()
                setView('reminders')
                void refreshReminders()
              }}
              type="button"
            >
              Reminders ({reminders.length})
            </button>
      </div>

      {view === 'chat' ? (
        <>
          <div
            aria-live="polite"
            className="nx-messages flex-1 space-y-3 overflow-y-auto px-4 py-4"
            ref={scroller}
          >
                {returnedLate && (
                  <div
                    className="rounded-2xl border border-amber-400/25 bg-amber-400/[0.06] px-3.5 py-2.5"
                    role="status"
                  >
                    <p className="text-[9px] font-semibold uppercase tracking-[0.16em] text-amber-200/80">
                      You were away
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-amber-100">
                      This reminder reached you late. It was due at{' '}
                      {dueLabel(returnedLate.due, accountTimezone)}.
                    </p>
                  </div>
                )}
                {greeting && messages.length === 0 && !restoring && (
                  <div className="nx-greeting rounded-2xl border border-teal/20 bg-teal/[0.06] px-3.5 py-2.5">
                    <p className="text-[9px] font-semibold uppercase tracking-[0.16em] text-teal/70">
                      Nexus spoke first
                    </p>
                    <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-slate-200">
                      {greeting.text}
                    </p>
                  </div>
                )}
                {!greeting && messages.length === 0 && !restoring && (
                  <p className="text-xs leading-relaxed text-slate-500">
                    Ask Nexus anything. This conversation is saved, so it survives a restart.
                  </p>
                )}
                {restoring && (
                  <p className="text-xs text-slate-500">Restoring your last conversation…</p>
                )}
                {messages.map((message) => (
                  <MessageBubble key={message.id} message={message} />
                ))}
                {sending && <p className="text-xs text-slate-500">Nexus is thinking…</p>}
              </div>

              {error && (
                <p
                  className="border-t border-rose-500/20 bg-rose-500/10 px-4 py-2.5 text-[11px] leading-relaxed text-rose-200"
                  role="alert"
                >
                  {error}
                  {retryLeft > 0
                    ? ` Retry in ${retryLeft} second${retryLeft === 1 ? '' : 's'}.`
                    : ''}
                </p>
              )}

              {image && (
                <div className="flex items-center gap-2 border-t border-line px-3 py-2">
                  <img
                    alt="Attached preview"
                    className="h-10 w-10 rounded-lg border border-line object-cover"
                    src={image}
                  />
                  <p className="min-w-0 flex-1 truncate text-[10px] text-slate-500">{imageName}</p>
                  <button
                    aria-label="Remove image"
                    className="rounded-lg border border-line px-2 py-1 text-[10px] text-slate-400 hover:border-rose-400/40 hover:text-rose-200"
                    onClick={removeImage}
                    type="button"
                  >
                    Remove
                  </button>
                </div>
              )}

              {imageError && (
                <p className="border-t border-amber-400/20 bg-amber-400/10 px-3 py-1.5 text-[10px] text-amber-200">
                  {imageError}
                </p>
              )}

              {speaking && (
                <div className="flex items-center justify-between gap-2 border-t border-teal/15 bg-teal/[0.04] px-3 py-2">
                  <p className="text-[10px] text-teal/80">Nexus is speaking…</p>
                  <button
                    aria-label="Stop voice"
                    className="rounded-lg border border-teal/30 px-2 py-1 text-[10px] text-teal transition hover:bg-teal/10"
                    onClick={stopSpeaking}
                    type="button"
                  >
                    Stop voice
                  </button>
                </div>
              )}

              {voiceError ? (
                <p
                  className="border-t border-amber-400/20 bg-amber-400/10 px-3 py-1.5 text-[10px] text-amber-200"
                  role="status"
                >
                  {voiceError}
                </p>
              ) : speechNote ? (
                <p className="border-t border-line px-3 py-1.5 text-[10px] text-slate-500">
                  {speechNote}
                </p>
              ) : null}

              <form
                className="nx-composer flex items-end gap-2 border-t border-line px-3 py-3"
                data-tour="chat-composer"
                onSubmit={handleSubmit}
              >
                <input
                  accept="image/png,image/jpeg,image/webp,image/gif"
                  aria-label="Image file"
                  className="sr-only"
                  onChange={pickImage}
                  ref={filePicker}
                  type="file"
                />
                <button
                  aria-label="Attach image"
                  className="shrink-0 rounded-xl border border-line px-2.5 py-2 text-xs text-slate-400 transition hover:border-teal/30 hover:text-teal"
                  onClick={() => filePicker.current?.click()}
                  type="button"
                >
                  Image
                </button>
                <button
                  aria-label={listening ? 'Stop voice input' : 'Start voice input'}
                  className={`shrink-0 rounded-xl border px-2.5 py-2 text-[10px] transition disabled:cursor-not-allowed disabled:opacity-40 ${
                    listening
                      ? 'border-teal/40 bg-teal/15 text-teal'
                      : 'border-line text-slate-400 hover:border-teal/30 hover:text-teal'
                  }`}
                  disabled={!speech.recognition || sending || retryLeft > 0}
                  onClick={() => (listening ? stopListening() : startListening())}
                  type="button"
                >
                  {listening ? 'Stop' : 'Mic'}
                </button>
                <input
                  aria-label="Message Nexus"
                  className="nx-composer-input min-w-0 flex-1 rounded-xl border border-line bg-ink/70 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-teal/40 focus:outline-none"
                  onChange={(event) => setInput(event.target.value)}
                  placeholder="Message Nexus…"
                  ref={composerInput}
                  value={input}
                />
                <button
                  className="shrink-0 rounded-xl border border-teal/30 bg-teal/10 px-3.5 py-2 text-xs font-medium text-teal transition hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-40"
                  disabled={sending || retryLeft > 0 || (input.trim().length === 0 && !image)}
                  type="submit"
                >
                  Send
                </button>
              </form>
            </>
          ) : view === 'memory' ? (
            <div className="flex-1 overflow-y-auto px-3 py-3">
              <p className="px-1 pb-2 text-[10px] leading-relaxed text-slate-500">
                Facts Nexus keeps between conversations. It saves one only when the model
                explicitly marks it, so mock replies never write memory.
              </p>

              {loadingMemories && (
                <p className="px-1 text-[11px] text-slate-500">Loading memories…</p>
              )}

              {!loadingMemories && memories.length === 0 && (
                <p className="px-1 text-[11px] leading-relaxed text-slate-500">
                  Nothing remembered yet. Replies only mark a fact when a real model writes one,
                  so add a key on the NexusRoute page and tell Nexus something durable — it should
                  appear here.
                </p>
              )}

              <ul className="space-y-2">
                {memories.map((memory) => (
                  <li
                    className="flex items-start gap-2 rounded-xl border border-line bg-ink/50 px-3 py-2"
                    key={memory.id}
                  >
                    <p className="flex-1 text-[11px] leading-relaxed text-slate-300">
                      {memory.fact}
                    </p>
                    <button
                      aria-label={`Forget ${memory.fact}`}
                      className="rounded-lg border border-line px-1.5 py-0.5 text-[10px] text-slate-500 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-40"
                      disabled={forgettingId === memory.id}
                      onClick={() => void forgetMemory(memory.id)}
                      type="button"
                    >
                      Forget
                    </button>
                  </li>
                ))}
              </ul>

              {memoryError && (
                <p
                  className="mt-2 rounded-lg border border-rose-500/20 bg-rose-500/10 px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                  role="alert"
                >
                  {memoryError}
                </p>
              )}
            </div>
          ) : (
            <div className="flex-1 overflow-y-auto px-3 py-3">
              <p className="px-1 pb-2 text-[10px] leading-relaxed text-slate-500">
                Reminders Nexus will speak first with. Set one in chat by typing
                “remind me in 10 minutes to take the chicken out”. Times follow your
                account timezone ({accountTimezone}).
              </p>

              <div className="mb-3 space-y-2 rounded-xl border border-line bg-ink/50 px-3 py-2.5">
                {demo ? (
                  <p className="text-[10px] leading-relaxed text-slate-500">
                    Demo mode keeps alerts quiet. Browser notifications, spoken reminders
                    and phone ringing are off; you can still cancel a sample reminder below.
                  </p>
                ) : (
                  <>
                {notificationPermission === 'unsupported' && (
                  <p className="text-[10px] leading-relaxed text-slate-500">
                    Browser notifications are not supported here. The reminder still
                    appears in the chat.
                  </p>
                )}
                {notificationPermission === 'default' && (
                  <button
                    className="rounded-lg border border-teal/30 bg-teal/10 px-2.5 py-1.5 text-[10px] font-medium text-teal transition hover:bg-teal/20"
                    onClick={() => void enableNotifications()}
                    type="button"
                  >
                    Enable browser notifications
                  </button>
                )}
                {notificationPermission === 'granted' && (
                  <p className="text-[10px] text-teal/80">Browser notifications are on.</p>
                )}
                {notificationPermission === 'denied' && (
                  <p className="text-[10px] leading-relaxed text-amber-200">
                    Browser notifications are blocked in this browser. Allow them in
                    site settings to see reminders outside this tab.
                  </p>
                )}
                {speech.synthesis ? (
                  <label className="flex items-center gap-2 text-[11px] text-slate-300">
                    <input
                      aria-label="Speak reminders aloud"
                      checked={reminderVoice}
                      className="accent-teal"
                      onChange={toggleReminderVoice}
                      type="checkbox"
                    />
                    Speak reminders aloud
                  </label>
                ) : (
                  <p className="text-[10px] leading-relaxed text-slate-500">
                    Spoken reminders are not supported in this browser.
                  </p>
                )}

                <div className="mt-2 border-t border-line/70 pt-2">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-[11px] font-medium text-slate-300">Ring my phone</p>
                    {pushState === 'on' ? (
                      <button
                        className="rounded-lg border border-line px-2 py-1 text-[10px] text-slate-400 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-40"
                        disabled={pushBusy}
                        onClick={() => void turnOffPush()}
                        type="button"
                      >
                        Turn off
                      </button>
                    ) : pushState === 'off' || pushState === 'blocked' ? (
                      <button
                        className="rounded-lg border border-teal/30 bg-teal/10 px-2.5 py-1.5 text-[10px] font-medium text-teal transition hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-40"
                        disabled={pushBusy}
                        onClick={() => void enablePush()}
                        type="button"
                      >
                        {pushState === 'blocked' ? 'Try again' : 'Turn on'}
                      </button>
                    ) : pushState === 'asking' ? (
                      <button
                        className="rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-500"
                        disabled
                        type="button"
                      >
                        Asking…
                      </button>
                    ) : null}
                  </div>
                  {pushState === 'on' && (
                    <p className="mt-1 text-[10px] leading-relaxed text-teal/80">
                      On. A due reminder rings this phone even when Nexus is closed.
                    </p>
                  )}
                  {pushState === 'off' && (
                    <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                      Off. Turn it on to let a due reminder ring this phone.
                    </p>
                  )}
                  {pushState === 'asking' && (
                    <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                      Asking this browser for notification permission…
                    </p>
                  )}
                  {pushState === 'unsupported' && (
                    <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                      This browser cannot ring your phone yet. On iPhone, add Nexus to
                      your home screen first. Reminders still appear in the chat.
                    </p>
                  )}
                  {pushState === 'unavailable' && (
                    <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                      Phone ringing is not set up on this server.
                    </p>
                  )}
                  {pushState === 'blocked' && (
                    <p className="mt-1 text-[10px] leading-relaxed text-amber-200">
                      Notifications are blocked. Allow them in site settings, then try
                      again.
                    </p>
                  )}
                  {pushError && (
                    <p className="mt-1 text-[10px] leading-relaxed text-amber-200" role="alert">
                      {pushError}
                    </p>
                  )}
                  {!isStandalone() && (
                    <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                      Add Nexus to your home screen to let it ring your phone.
                    </p>
                  )}
                </div>
                  </>
                )}
              </div>

              {loadingReminders && (
                <p className="px-1 text-[11px] text-slate-500">Loading reminders…</p>
              )}

              {!loadingReminders && reminders.length === 0 && (
                <p className="px-1 text-[11px] leading-relaxed text-slate-500">
                  No reminders waiting. Try “remind me in 10 minutes to take the
                  chicken out”, “remind me at 6pm to call Sam”, or “remind me tomorrow
                  at 9am to send the invoice”.
                </p>
              )}

              <ul className="space-y-2">
                {reminders.map((reminder) => (
                  <li
                    className="rounded-xl border border-line bg-ink/50 px-3 py-2"
                    key={reminder.id}
                  >
                    <p className="text-[11px] leading-relaxed text-slate-300">
                      {reminder.text}
                    </p>
                    <div className="mt-1 flex items-center justify-between gap-2">
                      <p className="text-[10px] text-slate-500">{dueLabel(reminder.due_at, reminder.timezone)}</p>
                      <button
                        aria-label={`Cancel reminder: ${reminder.text}`}
                        className="rounded-lg border border-line px-1.5 py-0.5 text-[10px] text-slate-500 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-40"
                        disabled={cancellingId === reminder.id}
                        onClick={() => void removeReminder(reminder.id)}
                        type="button"
                      >
                        Cancel
                      </button>
                    </div>
                  </li>
                ))}
              </ul>

              {reminderError && (
                <p
                  className="mt-2 rounded-lg border border-rose-500/20 bg-rose-500/10 px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                  role="alert"
                >
                  {reminderError}
                </p>
              )}
            </div>
          )}
    </section>
  )

  if (isPage) {
    return (
      <div className="nx-chat-page">
        <header className="nx-chat-hero">
          <div className="nx-chat-hero-copy">
            <p className="eyebrow">Nexus · {statusLabel}</p>
            <h1 className="nx-chat-title">
              {currentGreeting(clockNow, accountTimezone)}, {displayName}.
            </h1>
            <p className="nx-chat-sub">
              Ask anything, set a reminder, or drop in a picture. Your conversation is saved,
              and the rest of NexusCore is one shortcut away.
            </p>
            <p
              className="nx-chat-date"
              title={
                clockInfo
                  ? 'Date and time from the server clock'
                  : 'Date and time in your account timezone'
              }
            >
              {todayLine}
            </p>
          </div>
          <div aria-hidden="true" className="nx-chat-hero-chip">
            <kbd>⌘K</kbd>
            <span>jump anywhere</span>
          </div>
        </header>
        {conversation}
      </div>
    )
  }

  return (
    <>
      {showLauncher && (
        <button
          aria-controls="nexus-panel"
          aria-expanded={open}
          aria-label="Nexus assistant"
          className="nexus-orb-button"
          onClick={togglePanel}
          type="button"
        >
          <span aria-hidden="true" className="nexus-orb-rings">
            <span />
            <span />
            <span />
            <span />
            <span />
          </span>
          <span aria-hidden="true" className="nexus-orb-core" />
        </button>
      )}

      {open && conversation}
    </>
  )
}

export default NexusPanel
