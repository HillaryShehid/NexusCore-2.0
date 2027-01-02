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
  clearMemories,
  deleteMemory,
  getBestSelfMode,
  getConversation,
  getGreeting,
  getUltronStatus,
  saveUltronSettings,
  getMemorySettings,
  getServerClock,
  isDemoMode,
  listMemories,
  listReminders,
  markConversationRead,
  saveMemorySettings,
  sendChat,
  setBestSelfMode,
  type ChatMessage,
  type ChatSource,
  type ClockInfo,
  type Greeting,
  type Memory,
  type MemorySettings,
  type Reminder,
} from '../lib/api'
import { isStandalone } from '../lib/push'
import { createSpeechRecognition, speechSupport, type SpeechRecognitionLike } from '../lib/speech'
import { readStored, writeStored } from '../lib/storage'
import { useAccountTimezone, useDisplayName } from '../lib/auth'
import { litePollMs, useLiteMode } from '../lib/liteMode'
import { startVisiblePolling } from '../lib/polling'
import {
  attachNairToMessages,
  buildNairRecord,
  nairCompressionLevel,
  recordNairRequest,
} from '../lib/nair'
import {
  consumePendingAsk,
  consumePendingNewChat,
  NEXUS_ASK_EVENT,
  NEXUS_FOCUS_COMPOSER_EVENT,
  NEXUS_NEW_CHAT_EVENT,
} from '../lib/nexusBus'
import {
  publishOrbChatActivity,
  reportOrbReplyResult,
  useOrbState,
} from '../lib/orbState'
import ChatCore from './ChatCore'
import OrbModeSwitch from './OrbModeSwitch'
import CostGuardPrompt from './CostGuardPrompt'
import ChatComposer from './nexus/ChatComposer'
import ChatHeader from './nexus/ChatHeader'
import MemoryView from './nexus/MemoryView'
import MessageBubble from './nexus/MessageBubble'
import RemindersView from './nexus/RemindersView'
import usePushNotifications from './nexus/usePushNotifications'
import {
  CONVERSATION_STORAGE_KEY,
  DOCUMENT_EXTENSIONS,
  IMAGE_ONLY_PROMPT,
  MAX_DOCUMENT_BYTES,
  MAX_IMAGE_BYTES,
  POLL_MS,
  REMINDER_VOICE_STORAGE_KEY,
  asSource,
  currentGreeting,
  dateLine,
  dueLabel,
  type View,
} from './nexus/panelModel'

export { CONVERSATION_STORAGE_KEY, REMINDER_VOICE_STORAGE_KEY } from './nexus/panelModel'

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
  const lite = useLiteMode()
  const orb = useOrbState()
  const {
    notificationPermission,
    pushState,
    pushBusy,
    pushError,
    enableNotifications,
    enablePush,
    turnOffPush,
  } = usePushNotifications()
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
  const [bestSelf, setBestSelf] = useState(false)
  const [bestSelfBusy, setBestSelfBusy] = useState(false)
  const [memories, setMemories] = useState<Memory[]>([])
  const [loadingMemories, setLoadingMemories] = useState(false)
  const [memoryError, setMemoryError] = useState<string | null>(null)
  const [forgettingId, setForgettingId] = useState<number | null>(null)
  const [memorySettings, setMemorySettings] = useState<MemorySettings | null>(null)
  const [savingMemorySettings, setSavingMemorySettings] = useState(false)
  const [clearingMemories, setClearingMemories] = useState(false)
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [loadingReminders, setLoadingReminders] = useState(false)
  const [reminderError, setReminderError] = useState<string | null>(null)
  const [cancellingId, setCancellingId] = useState<number | null>(null)
  const [reminderVoice, setReminderVoice] = useState(
    () => readStored(REMINDER_VOICE_STORAGE_KEY) === 'on',
  )
  const [returnedLate, setReturnedLate] = useState<{ due: string } | null>(null)
  const [greeting, setGreeting] = useState<Greeting | null>(null)
  const [image, setImage] = useState<string | null>(null)
  const [imageName, setImageName] = useState<string | null>(null)
  const [imageError, setImageError] = useState<string | null>(null)
  const [documentData, setDocumentData] = useState<string | null>(null)
  const [documentName, setDocumentName] = useState<string | null>(null)
  const [documentMime, setDocumentMime] = useState<string | null>(null)
  const [documentError, setDocumentError] = useState<string | null>(null)
  const [retryAt, setRetryAt] = useState<number | null>(null)
  const [retryLeft, setRetryLeft] = useState(0)
  const [costQuestion, setCostQuestion] = useState<{
    message: string
    text: string
    attached: string | null
    document: { data: string; name: string; mime: string | null } | null
    speak: boolean
  } | null>(null)

  // Read the real server clock for this account's timezone and refresh it, so
  // a wrong device clock never changes the date shown in chat.
  useEffect(() => {
    let cancelled = false
    const sync = () =>
      getServerClock()
        .then((info) => {
          if (!cancelled) setClockInfo(info)
        })
        .catch(() => {
          // Keep the local display if the clock endpoint is unreachable.
        })
    void sync()
    const stop = startVisiblePolling(sync, litePollMs(15_000))
    return () => {
      cancelled = true
      stop()
    }
  }, [accountTimezone, lite.effective])

  useEffect(() => {
    if (demo) return
    let cancelled = false
    getBestSelfMode()
      .then((result) => {
        if (!cancelled) setBestSelf(Boolean(result.enabled))
      })
      .catch(() => {
        // Keep the default off state if the mode cannot be read.
      })
    return () => {
      cancelled = true
    }
  }, [demo])

  async function toggleBestSelf() {
    if (demo || bestSelfBusy) return
    setBestSelfBusy(true)
    try {
      const result = await setBestSelfMode(!bestSelf)
      setBestSelf(Boolean(result.enabled))
      setError(null)
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Could not change Best Self mode.')
    } finally {
      setBestSelfBusy(false)
    }
  }

  const clockNow = clockInfo ? new Date(clockInfo.now) : new Date()
  const todayLine = clockInfo?.date_line || dateLine(clockNow, accountTimezone)
  const [speech] = useState(() => speechSupport())
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [voiceError, setVoiceError] = useState<string | null>(null)
  const [wakeWord, setWakeWord] = useState(
    () => readStored('nexus.ultron.wakeWord') || 'ultron',
  )
  const [wakeOn, setWakeOn] = useState(false)
  const wakeWordRef = useRef(wakeWord)
  const wakeRecognition = useRef<SpeechRecognitionLike | null>(null)
  const wakeShouldListen = useRef(false)
  const wakeHeard = useRef('')
  useEffect(() => {
    wakeWordRef.current = wakeWord
  }, [wakeWord])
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
  const documentPicker = useRef<HTMLInputElement | null>(null)

  // The shared orb store mirrors the live chat state on every screen.
  useEffect(() => {
    publishOrbChatActivity({
      state: listening ? 'listening' : speaking ? 'speaking' : sending ? 'thinking' : 'idle',
      note: listening
        ? 'Listening for your voice…'
        : speaking
          ? 'Reading the reply aloud…'
          : sending
            ? 'Composing a reply…'
            : null,
    })
  }, [listening, speaking, sending])

  useEffect(
    () => () => {
      publishOrbChatActivity({ state: 'idle', note: null })
    },
    [],
  )

  // On small screens the floating assistant shares the bottom edge with the
  // dock, so the dock steps aside while that panel is open.
  useEffect(() => {
    if (isPage || !open) return
    document.body.classList.add('nx-assistant-open')
    return () => document.body.classList.remove('nx-assistant-open')
  }, [isPage, open])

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

  const refreshMemorySettings = useCallback(async () => {
    try {
      setMemorySettings(await getMemorySettings())
    } catch {
      // Keep the plain memory list if settings cannot be read yet.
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
        setMessages(attachNairToMessages(conversation.messages))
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

      getConversation(conversation, { fresh: true })
        .then((current) => {
          const newMessages = attachNairToMessages(
            current.messages.filter(
              (message) => !knownMessageIds.current.has(message.id),
            ),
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
    }, litePollMs(POLL_MS))

    return () => window.clearInterval(timer)
  }, [sending, refreshReminders, lite.effective])

  // A reminder stays unread until the conversation is actually on screen.
  useEffect(() => {
    if (!visible || view !== 'chat') {
      return
    }
    const conversation = conversationId.current
    if (!conversation || !messages.some((message) => message.unread)) {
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
  }, [visible, view, messages])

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

  // Read the saved Ultron wake word; never start the mic without a click.
  useEffect(() => {
    if (demo) return
    let cancelled = false
    getUltronStatus()
      .then((status) => {
        if (cancelled) return
        const word = status.wake_word || 'ultron'
        setWakeWord(word)
        wakeWordRef.current = word
        writeStored('nexus.ultron.wakeWord', word)
      })
      .catch(() => {
        // Keep the default wake word if the setting cannot be read.
      })
    return () => {
      cancelled = true
    }
  }, [demo])

  // Never leave the mic or a spoken reply running after the panel unmounts.
  useEffect(() => {
    return () => {
      ignoreTranscript.current = true
      wakeShouldListen.current = false
      wakeRecognition.current?.abort()
      wakeRecognition.current = null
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

  function pickDocument(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) {
      return
    }
    const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
    if (!DOCUMENT_EXTENSIONS.includes(extension)) {
      setDocumentError('Choose a PDF, DOCX, TXT, MD, CSV or JSON file.')
      return
    }
    if (file.size > MAX_DOCUMENT_BYTES) {
      setDocumentError('That file is larger than 5 MB.')
      return
    }
    if (file.size === 0) {
      setDocumentError('That file is empty.')
      return
    }

    const reader = new FileReader()
    reader.onload = () => {
      setDocumentData(String(reader.result))
      setDocumentName(file.name)
      setDocumentMime(file.type || null)
      setDocumentError(null)
    }
    reader.onerror = () => setDocumentError('Could not read that file.')
    reader.readAsDataURL(file)
  }

  function removeDocument() {
    setDocumentData(null)
    setDocumentName(null)
    setDocumentMime(null)
    setDocumentError(null)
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

  function beginWakeRecognition() {
    if (!wakeShouldListen.current || !speech.recognition) return
    if (wakeRecognition.current) {
      try {
        wakeRecognition.current.abort()
      } catch {
        // Already stopped.
      }
      wakeRecognition.current = null
    }
    const instance = createSpeechRecognition()
    if (!instance) return
    wakeHeard.current = ''
    instance.continuous = true
    instance.interimResults = true
    instance.lang = navigator.language || 'en-US'
    instance.onresult = (event) => {
      let heard = ''
      for (let index = 0; index < event.results.length; index += 1) {
        heard += ` ${event.results[index][0].transcript}`
      }
      wakeHeard.current = heard.trim()
      const word = wakeWordRef.current.toLowerCase()
      const lower = wakeHeard.current.toLowerCase()
      const at = lower.indexOf(word)
      if (at < 0) return
      const rest = wakeHeard.current
        .slice(at + word.length)
        .replace(/^[\s,.:;!?-]+/, '')
        .trim()
      wakeShouldListen.current = false
      wakeHeard.current = ''
      try {
        instance.abort()
      } catch {
        // Already stopped.
      }
      wakeRecognition.current = null
      setWakeOn(false)
      writeStored('nexus.ultron.wakeEnabled', '0')
      if (rest.length > 1) {
        setInput(rest)
        void deliver(
          rest,
          image,
          true,
          false,
          documentData && documentName
            ? { data: documentData, name: documentName, mime: documentMime }
            : null,
        )
      } else {
        window.setTimeout(() => startListening(), 150)
      }
    }
    instance.onerror = (event) => {
      if (event.error === 'aborted') return
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        wakeShouldListen.current = false
        wakeRecognition.current = null
        setWakeOn(false)
        setVoiceError('Microphone permission was blocked.')
      }
    }
    instance.onend = () => {
      if (wakeRecognition.current === instance) wakeRecognition.current = null
      if (!wakeShouldListen.current) return
      window.setTimeout(() => beginWakeRecognition(), 500)
    }
    wakeRecognition.current = instance
    try {
      instance.start()
    } catch {
      // The next onend or click will try again.
    }
  }

  function startWake() {
    if (!speech.recognition) {
      setVoiceError('Voice input is not supported in this browser.')
      return
    }
    if (listening) stopListening()
    stopSpeaking()
    setVoiceError(null)
    wakeShouldListen.current = true
    setWakeOn(true)
    writeStored('nexus.ultron.wakeEnabled', '1')
    void saveUltronSettings({ wake_enabled: true }).catch(() => {})
    beginWakeRecognition()
  }

  function stopWake() {
    wakeShouldListen.current = false
    setWakeOn(false)
    writeStored('nexus.ultron.wakeEnabled', '0')
    void saveUltronSettings({ wake_enabled: false }).catch(() => {})
    const instance = wakeRecognition.current
    wakeRecognition.current = null
    if (instance) {
      try {
        instance.abort()
      } catch {
        // Already stopped.
      }
    }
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
      void deliver(
        said,
        image,
        true,
        false,
        documentData && documentName
          ? { data: documentData, name: documentName, mime: documentMime }
          : null,
      )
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

  async function deliver(
    text: string,
    attached: string | null,
    speak: boolean,
    approveCost: boolean = false,
    doc: { data: string; name: string; mime: string | null } | null = null,
  ) {
    if ((!text && !attached && !doc) || sending || retryLeft > 0) {
      return
    }

    // Chat shortcut: "/study text" opens Study Mode with the text ready.
    const studyMatch = text.trim().match(/^\/study(?:\s+([\s\S]+))?$/i)
    if (studyMatch && !attached && !doc) {
      const ask = (studyMatch[1] || '').trim()
      setInput('')
      const base = window.location.pathname.startsWith('/demo') ? '/demo/study' : '/study'
      window.location.assign(`${base}${ask ? `?ask=${encodeURIComponent(ask)}` : ''}`)
      return
    }

    const startedAt = Date.now()
    let recorded = false
    stopSpeaking()
    setError(null)
    setCostQuestion(null)
    setInput('')
    setImageError(null)
    setDocumentError(null)
    // A new send clears the previous reply failure; this one is now thinking.
    reportOrbReplyResult(true)
    setSending(true)
    // A poll that overlaps a failed send can find the same user message in
    // the database. Negative ids mark the optimistic copy so it can be removed.
    const optimisticId = -Date.now()
    const optimisticContent =
      text.length > 2000
        ? `Pasted text (${text.length.toLocaleString()} characters) · saving in Paste bin…`
        : text || (doc ? 'Read this file and tell me what matters in it.' : '')
    const docBase64 = doc ? (doc.data.split(',')[1] ?? '') : ''
    const optimisticDocument = doc
      ? {
          name: doc.name,
          kind: doc.name.split('.').pop()?.toLowerCase() ?? '',
          size_bytes: Math.max(0, Math.floor((docBase64.length * 3) / 4)),
          status: 'ready',
          error: '',
        }
      : undefined
    setMessages((current) => [
      ...current,
      {
        id: optimisticId,
        role: 'user',
        content: optimisticContent,
        source: null,
        document: optimisticDocument,
        created_at: new Date().toISOString(),
      },
    ])

    try {
      const reply = await sendChat(
        text,
        conversationId.current,
        attached,
        accountTimezone,
        approveCost,
        doc,
      )
      conversationId.current = reply.conversation_id
      writeStored(CONVERSATION_STORAGE_KEY, reply.conversation_id)
      // The attachment is kept until the send succeeds, so a provider error
      // does not make the user pick the file again.
      setImage(null)
      setImageName(null)
      setDocumentData(null)
      setDocumentName(null)
      setDocumentMime(null)
      const userId = reply.user_message_id ?? optimisticId
      knownMessageIds.current.add(userId)
      setMessages((current) =>
        current.map((message) =>
          message.id === optimisticId
            ? {
                ...message,
                id: userId,
                content: reply.user_content ?? message.content,
                paste_id: reply.user_paste_id ?? message.paste_id ?? null,
                document: reply.document ?? message.document ?? null,
              }
            : message,
        ),
      )
      const assistantId = reply.assistant_message_id ?? Date.now() + 1
      knownMessageIds.current.add(assistantId)
      const compressionLevel = nairCompressionLevel(reply.compression?.level)
      const routing = reply.routing
        ? { ...reply.routing, compression_level: compressionLevel }
        : null
      setMessages((current) => [
        ...current,
        {
          id: assistantId,
          role: 'assistant',
          content: reply.reply,
          source: reply.source,
          created_at: reply.created_at,
          nair: routing,
        },
      ])
      recordNairRequest(
        buildNairRecord(routing, {
          latencyMs: Date.now() - startedAt,
          ok: true,
          assistantMessageId: assistantId,
        }),
      )
      recorded = true
      setMode(reply.source)
      reportOrbReplyResult(true)
      if (speak) {
        speakReply(reply.reply)
      }
      if (reply.reminder) {
        void refreshReminders()
      }
      // A reply may have marked a durable fact, so the list can have changed.
      void refreshMemories()
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === 'cost_guard' && !approveCost) {
        // The paid job stopped before the backend saved or sent anything.
        // Remove the optimistic copy and show the one-line question instead.
        setMessages((current) => current.filter((message) => message.id !== optimisticId))
        setInput(text)
        setImage(attached)
        setDocumentData(doc?.data ?? null)
        setDocumentName(doc?.name ?? null)
        setDocumentMime(doc?.mime ?? null)
        setError(null)
        setRetryAt(null)
        setCostQuestion({
          message: caught.message,
          text,
          attached,
          document: doc,
          speak,
        })
        reportOrbReplyResult(false, caught.message)
        return
      }
      if (!recorded) {
        recordNairRequest(
          buildNairRecord(null, {
            latencyMs: Date.now() - startedAt,
            ok: false,
          }),
        )
      }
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
        reportOrbReplyResult(false, caught.message)
        if (caught.retryAfter && caught.retryAfter > 0) {
          setRetryLeft(caught.retryAfter)
          setRetryAt(Date.now() + caught.retryAfter * 1000)
        } else {
          setRetryAt(null)
        }
      } else {
        const failed = 'Something went wrong sending that message.'
        setError(failed)
        reportOrbReplyResult(false, failed)
        setRetryAt(null)
      }
    } finally {
      setSending(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const attached = image
    const doc =
      documentData && documentName
        ? { data: documentData, name: documentName, mime: documentMime }
        : null
    const text = input.trim() || (attached && !doc ? IMAGE_ONLY_PROMPT : '')
    if ((!text && !attached && !doc) || sending || retryLeft > 0) {
      return
    }
    await deliver(text, attached, false, false, doc)
  }

  async function toggleMemory(enabled: boolean) {
    setMemoryError(null)
    setSavingMemorySettings(true)
    try {
      setMemorySettings(await saveMemorySettings(enabled))
    } catch (caught) {
      setMemoryError(
        caught instanceof ApiError ? caught.message : 'Could not save the memory setting.',
      )
    } finally {
      setSavingMemorySettings(false)
    }
  }

  async function clearAllMemories() {
    setMemoryError(null)
    setClearingMemories(true)
    try {
      await clearMemories()
      setMemories([])
    } catch (caught) {
      setMemoryError(
        caught instanceof ApiError ? caught.message : 'Could not clear your memories.',
      )
    } finally {
      setClearingMemories(false)
    }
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

  function toggleReminderVoice() {
    const next = !reminderVoice
    setReminderVoice(next)
    writeStored(REMINDER_VOICE_STORAGE_KEY, next ? 'on' : 'off')
  }

  function startNewConversation() {
    cancelListening()
    stopSpeaking()
    setVoiceError(null)
    setCostQuestion(null)
    conversationId.current = null
    writeStored(CONVERSATION_STORAGE_KEY, null)
    knownMessageIds.current = new Set()
    restored.current = true
    setMessages([])
    setMode(null)
    setReturnedLate(null)
    reportOrbReplyResult(true)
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
          : mode === 'local'
            ? 'Local notice'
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

  function selectView(next: View) {
    if (next !== 'chat') cancelListening()
    setView(next)
    if (next === 'memory') {
      void refreshMemories()
      void refreshMemorySettings()
    }
    if (next === 'reminders') void refreshReminders()
  }

  const conversation = (
    <section
      aria-label="Nexus conversation"
      className={isPage ? 'nexus-panel nexus-panel-page' : 'nexus-panel'}
      id="nexus-panel"
    >
      <ChatHeader
        bestSelf={bestSelf}
        bestSelfBusy={bestSelfBusy || demo}
        isPage={isPage}
        memoryCount={memories.length}
        onClose={() => {
          cancelListening()
          setOpen(false)
        }}
        onNewChat={startNewConversation}
        onSelectView={selectView}
        onToggleBestSelf={() => void toggleBestSelf()}
        reminderCount={reminders.length}
        statusLabel={statusLabel}
        todayLine={todayLine}
        unreadReminders={unreadReminders}
        view={view}
      />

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
          {costQuestion && (
            <CostGuardPrompt
              busy={sending}
              message={costQuestion.message}
              onCancel={() => {
                const pending = costQuestion
                setCostQuestion(null)
                setInput(pending.text)
                if (pending.document) {
                  setDocumentData(pending.document.data)
                  setDocumentName(pending.document.name)
                  setDocumentMime(pending.document.mime)
                }
                setError(null)
              }}
              onRunAnyway={() => {
                const pending = costQuestion
                setCostQuestion(null)
                void deliver(
                  pending.text,
                  pending.attached,
                  pending.speak,
                  true,
                  pending.document,
                )
              }}
            />
          )}
          <ChatComposer
            composerInputRef={composerInput}
            error={error}
            document={documentData}
            documentError={documentError}
            documentName={documentName}
            documentPickerRef={documentPicker}
            filePickerRef={filePicker}
            image={image}
            imageError={imageError}
            imageName={imageName}
            input={input}
            listening={listening}
            onInputChange={setInput}
            onPickDocument={pickDocument}
            onPickImage={pickImage}
            onRemoveDocument={removeDocument}
            onRemoveImage={removeImage}
            onStopSpeaking={stopSpeaking}
            onSubmit={handleSubmit}
            onToggleVoice={() => (listening ? stopListening() : startListening())}
            retryLeft={retryLeft}
            sending={sending}
            speaking={speaking}
            speechNote={speechNote}
            speechRecognitionAvailable={Boolean(speech.recognition)}
            voiceError={voiceError}
            wakeEnabled={wakeOn}
            wakeWord={wakeWord}
            onToggleWake={() => (wakeOn ? stopWake() : startWake())}
          />
        </>
      ) : view === 'memory' ? (
        <MemoryView
          clearing={clearingMemories}
          error={memoryError}
          forgettingId={forgettingId}
          loading={loadingMemories}
          memories={memories}
          onClearAll={() => void clearAllMemories()}
          onForget={(id) => void forgetMemory(id)}
          onToggle={(enabled) => void toggleMemory(enabled)}
          savingSettings={savingMemorySettings}
          settings={memorySettings}
        />
      ) : (
        <RemindersView
          accountTimezone={accountTimezone}
          cancellingId={cancellingId}
          demo={demo}
          error={reminderError}
          loading={loadingReminders}
          notificationPermission={notificationPermission}
          onCancelReminder={(id) => void removeReminder(id)}
          onEnableNotifications={() => void enableNotifications()}
          onEnablePush={() => void enablePush()}
          onToggleReminderVoice={toggleReminderVoice}
          onTurnOffPush={() => void turnOffPush()}
          pushBusy={pushBusy}
          pushError={pushError}
          pushState={pushState}
          reminderVoice={reminderVoice}
          reminders={reminders}
          speechSynthesisAvailable={Boolean(speech.synthesis)}
          standalone={isStandalone()}
        />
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
              {currentGreeting(clockNow, accountTimezone)},{' '}
              <em className="nx-chat-name">{displayName}.</em>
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
            {bestSelf && (
              <p className="nx-chat-date text-teal-200/90">
                Best Self mode is on. Answers use your real profile, memories and lessons.
              </p>
            )}
          </div>
          <div className="nx-chat-orb">
            <ChatCore />
            <OrbModeSwitch />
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
          data-state={orb.state}
          onClick={togglePanel}
          title={orb.title}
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
