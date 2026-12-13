import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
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
import { readStored, writeStored } from '../lib/storage'

export const CONVERSATION_STORAGE_KEY = 'nexuscore.conversation_id'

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
  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
      <p
        className={`max-w-[86%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
          isUser
            ? 'border border-teal/20 bg-teal/10 text-slate-100'
            : 'border border-line bg-ink/70 text-slate-300'
        }`}
      >
        {message.content}
      </p>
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
  const conversationId = useRef<string | null>(readStored(CONVERSATION_STORAGE_KEY))
  const scroller = useRef<HTMLDivElement | null>(null)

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

  // The rail's Nexus item is a real control: it opens this same panel.
  useEffect(() => {
    const toggle = () => setOpen((current) => !current)
    window.addEventListener('nexus:toggle', toggle)
    return () => window.removeEventListener('nexus:toggle', toggle)
  }, [])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = input.trim()
    if (!text || sending) {
      return
    }

    setError(null)
    setInput('')
    setSending(true)
    setMessages((current) => [
      ...current,
      { id: Date.now(), role: 'user', content: text, source: null, created_at: new Date().toISOString() },
    ])

    try {
      const reply = await sendChat(text, conversationId.current)
      conversationId.current = reply.conversation_id
      writeStored(CONVERSATION_STORAGE_KEY, reply.conversation_id)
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
      // A reply may have marked a durable fact, so the list can have changed.
      void refreshMemories()
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : 'Something went wrong sending that message.',
      )
    } finally {
      setSending(false)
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

  function startNewConversation() {
    conversationId.current = null
    writeStored(CONVERSATION_STORAGE_KEY, null)
    setMessages([])
    setMode(null)
    setError(null)
    setInput('')
    setView('chat')
    void loadGreeting()
  }

  const statusLabel = mode === 'model' ? 'Model connected' : mode === 'mock' ? 'Mock mode' : 'Ready'

  return (
    <>
      <button
        aria-controls="nexus-panel"
        aria-expanded={open}
        aria-label="Nexus assistant"
        className="nexus-orb-button"
        onClick={() => setOpen((current) => !current)}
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
                onClick={() => setOpen(false)}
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
                </p>
              )}

              <form className="flex items-end gap-2 border-t border-line px-3 py-3" onSubmit={handleSubmit}>
                <input
                  aria-label="Message Nexus"
                  className="min-w-0 flex-1 rounded-xl border border-line bg-ink/70 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-teal/40 focus:outline-none"
                  onChange={(event) => setInput(event.target.value)}
                  placeholder="Message Nexus…"
                  value={input}
                />
                <button
                  className="rounded-xl border border-teal/30 bg-teal/10 px-3.5 py-2 text-xs font-medium text-teal transition hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-40"
                  disabled={sending || input.trim().length === 0}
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
                  so add a key on the Router page and tell Nexus something durable — it should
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
