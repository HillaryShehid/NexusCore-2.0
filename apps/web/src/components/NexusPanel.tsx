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
  deleteMemory,
  getConversation,
  getGreeting,
  listMemories,
  sendChat,
  type ChatMessage,
  type ChatSource,
  type Greeting,
  type Memory,
} from '../lib/api'
import { createSpeechRecognition, speechSupport, type SpeechRecognitionLike } from '../lib/speech'
import { readStored, writeStored } from '../lib/storage'

export const CONVERSATION_STORAGE_KEY = 'nexuscore.conversation_id'
const MAX_IMAGE_BYTES = 5 * 1024 * 1024
// The backend stores this marker so a saved conversation is honest about the
// image. It is rendered as a label, never as body text.
const ATTACHMENT_MARKER = '[image attached]'
const IMAGE_ONLY_PROMPT = 'What is in this image?'

type View = 'chat' | 'memory'

function asSource(value: string | null): ChatSource | null {
  return value === 'mock' || value === 'model' ? value : null
}

function tabClass(active: boolean): string {
  return `rounded-lg px-2.5 py-1 text-[10px] font-medium transition ${
    active ? 'bg-teal/10 text-teal' : 'text-slate-500 hover:text-slate-300'
  }`
}

function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === 'user'
  const suffix = `\n\n${ATTACHMENT_MARKER}`
  const hasAttachment = isUser && message.content.endsWith(suffix)
  const body = hasAttachment ? message.content.slice(0, -suffix.length) : message.content
  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`max-w-[86%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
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
      </div>
    </div>
  )
}

function NexusPanel() {
  const [open, setOpen] = useState(false)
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
  const [greeting, setGreeting] = useState<Greeting | null>(null)
  const [image, setImage] = useState<string | null>(null)
  const [imageName, setImageName] = useState<string | null>(null)
  const [imageError, setImageError] = useState<string | null>(null)
  const [retryAt, setRetryAt] = useState<number | null>(null)
  const [retryLeft, setRetryLeft] = useState(0)
  const [speech] = useState(() => speechSupport())
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [voiceError, setVoiceError] = useState<string | null>(null)
  const recognition = useRef<SpeechRecognitionLike | null>(null)
  const transcript = useRef('')
  const ignoreTranscript = useRef(false)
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

  useEffect(() => {
    const stored = conversationId.current
    if (!stored) {
      return
    }

    let cancelled = false
    setRestoring(true)
    getConversation(stored)
      .then((conversation) => {
        if (cancelled) return
        setMessages(conversation.messages)
        const lastAssistant = [...conversation.messages]
          .reverse()
          .find((message) => message.role === 'assistant')
        setMode(asSource(lastAssistant?.source ?? null))
      })
      .catch(() => {
        if (cancelled) return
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
    if (open) {
      void refreshMemories()
    }
  }, [open, refreshMemories])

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
    if (open) {
      void loadGreeting()
    }
  }, [open, loadGreeting])

  useEffect(() => {
    const node = scroller.current
    if (node) {
      node.scrollTop = node.scrollHeight
    }
  }, [messages, sending, open, view])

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

  // The rail's Nexus item is a real control: it opens this same panel.
  useEffect(() => {
    const toggle = () => {
      // The rail can close the panel too; never leave the mic recording.
      cancelListening()
      setOpen((current) => !current)
    }
    window.addEventListener('nexus:toggle', toggle)
    return () => window.removeEventListener('nexus:toggle', toggle)
  }, [])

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
    setMessages((current) => [
      ...current,
      {
        id: Date.now(),
        role: 'user',
        content: text,
        source: null,
        created_at: new Date().toISOString(),
      },
    ])

    try {
      const reply = await sendChat(text, conversationId.current, attached)
      conversationId.current = reply.conversation_id
      writeStored(CONVERSATION_STORAGE_KEY, reply.conversation_id)
      // The attachment is kept until the send succeeds, so a provider error
      // does not make the user pick the file again.
      setImage(null)
      setImageName(null)
      setMessages((current) => [
        ...current,
        {
          id: Date.now() + 1,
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

  function startNewConversation() {
    cancelListening()
    stopSpeaking()
    setVoiceError(null)
    conversationId.current = null
    writeStored(CONVERSATION_STORAGE_KEY, null)
    setMessages([])
    setMode(null)
    setError(null)
    setRetryAt(null)
    setRetryLeft(0)
    setInput('')
    removeImage()
    setView('chat')
    void loadGreeting()
  }

  const statusLabel = mode === 'model' ? 'Model connected' : mode === 'mock' ? 'Mock mode' : 'Ready'
  const speechNote = !speech.recognition
    ? speech.synthesis
      ? 'Voice input is not supported in this browser. Use Chrome or Edge.'
      : 'Voice is not supported in this browser. Use Chrome or Edge.'
    : !speech.synthesis
      ? 'Spoken replies are not supported in this browser.'
      : null

  return (
    <>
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

      {open && (
        <section
          aria-label="Nexus conversation"
          className="nexus-panel"
          id="nexus-panel"
        >
          <header className="flex items-center justify-between gap-3 border-b border-line/80 px-4 py-3">
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-teal/80">
                Nexus
              </p>
              <p className="mt-0.5 text-[10px] text-slate-500">{statusLabel}</p>
            </div>
            <div className="flex items-center gap-2">
              <button
                className="rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-slate-200"
                onClick={startNewConversation}
                type="button"
              >
                New
              </button>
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
            </div>
          </header>

          <div
            className="flex items-center gap-1 border-b border-line/70 px-3 py-2"
            role="group"
            aria-label="Nexus views"
          >
            <button
              aria-pressed={view === 'chat'}
              className={tabClass(view === 'chat')}
              onClick={() => setView('chat')}
              type="button"
            >
              Chat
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
          </div>

          {view === 'chat' ? (
            <>
              <div
                aria-live="polite"
                className="flex-1 space-y-3 overflow-y-auto px-4 py-4"
                ref={scroller}
              >
                {greeting && messages.length === 0 && !restoring && (
                  <div className="rounded-2xl border border-teal/20 bg-teal/[0.06] px-3.5 py-2.5">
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

              <form className="flex items-end gap-2 border-t border-line px-3 py-3" onSubmit={handleSubmit}>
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
                  className="min-w-0 flex-1 rounded-xl border border-line bg-ink/70 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-teal/40 focus:outline-none"
                  onChange={(event) => setInput(event.target.value)}
                  placeholder="Message Nexus…"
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
          ) : (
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
          )}
        </section>
      )}
    </>
  )
}

export default NexusPanel
