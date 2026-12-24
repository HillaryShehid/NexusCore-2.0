import { useCallback, useContext, useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { AuthContext } from '../lib/auth'
import { useLiteMode } from '../lib/liteMode'
import {
  ApiError,
  createAssistantKey,
  getAssistantConversation,
  getAssistantKeyUsage,
  getAssistantModels,
  getAssistantSettings,
  listAssistantConversations,
  listAssistantKeys,
  revokeAssistantKey,
  saveAssistantSettings,
  sendAssistantMessage,
  type AssistantConversation,
  type AssistantConversationSummary,
  type AssistantKey,
  type AssistantKeyUsage,
  type AssistantMessage,
  type AssistantSettings,
  type AssistantSlotInfo,
  type AssistantToolLine,
} from '../lib/api'
import '../styles/40-assistant.css'

const SCOPES: { value: string; label: string; hint: string }[] = [
  { value: 'chat', label: 'Talk to Nexus', hint: 'Send messages to the assistant.' },
  { value: 'jobs', label: 'Start jobs', hint: 'Check jobs and start browser actions.' },
  { value: 'sites', label: 'Build sites', hint: 'Start a website build.' },
  { value: 'email', label: 'Email', hint: 'Save email drafts for approval.' },
  { value: 'read', label: 'Read runs', hint: 'Read the run log, lessons and Money guard.' },
]

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function isMissingRoute(cause: unknown): boolean {
  return (
    cause instanceof ApiError &&
    (cause.code === 'not_found' || /not found|404/i.test(cause.message))
  )
}

function when(value?: string | null): string {
  if (!value) return 'Never'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function NexusIcon({ size = 18 }: { size?: number }) {
  return (
    <svg aria-hidden="true" fill="none" height={size} viewBox="0 0 24 24" width={size}>
      <path
        d="M12 3.5l6.5 3.75v7.5L12 18.5l-6.5-3.75v-7.5L12 3.5Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.7"
      />
      <path
        d="M12 8.2l2.7 1.55v3.1L12 14.4l-2.7-1.55v-3.1L12 8.2Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.5"
      />
    </svg>
  )
}

function SendIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16">
      <path
        d="M4 12l16-7-5.5 15-3-6.5L4 12Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  )
}

function PlusIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M12 5v14M5 12h14"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function KeyIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <circle cx="8" cy="12" r="3.2" stroke="currentColor" strokeWidth="1.8" />
      <path
        d="M11.2 12H20M16 12v3M19 12v2.2"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  )
}

function CopyIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <rect
        height="11"
        rx="2"
        stroke="currentColor"
        strokeWidth="1.8"
        width="11"
        x="9"
        y="8"
      />
      <path
        d="M15 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  )
}

function CheckIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="14" viewBox="0 0 24 24" width="14">
      <path
        d="M5 12.5l4.5 4.5L19 7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function XIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="14" viewBox="0 0 24 24" width="14">
      <path
        d="M6 6l12 12M18 6L6 18"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function RefreshIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="14" viewBox="0 0 24 24" width="14">
      <path
        d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function ToolLines({ lines }: { lines: AssistantToolLine[] }) {
  if (!lines.length) return null
  return (
    <div className="assistant-did">
      <span className="assistant-did-label">What Nexus did</span>
      <ul className="assistant-tool-lines">
        {lines.map((line, index) => (
          <li
            className={`assistant-tool-line ${line.ok ? 'is-ok' : 'is-failed'}`}
            key={`${line.tool}-${index}`}
          >
            <span aria-hidden="true" className="assistant-tool-icon">
              {line.ok ? <CheckIcon /> : <XIcon />}
            </span>
            <span>{line.line}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Nexus assistant: talks, remembers, starts work and shows what it did. */
export default function AssistantPage() {
  const auth = useContext(AuthContext)
  const lite = useLiteMode()
  const liteMode = Boolean(lite.effective)
  const isOwner =
    !auth?.session.user ||
    Boolean(auth.session.user.is_admin || auth.session.user.local)
  const [models, setModels] = useState<AssistantSlotInfo | null>(null)
  const [conversations, setConversations] = useState<AssistantConversationSummary[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [messages, setMessages] = useState<AssistantMessage[]>([])
  const [loading, setLoading] = useState(true)
  const [unavailable, setUnavailable] = useState(false)
  const [loadingTalk, setLoadingTalk] = useState(false)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const composerRef = useRef<HTMLTextAreaElement | null>(null)
  const autoSelected = useRef(false)

  const [showKeys, setShowKeys] = useState(false)
  const [settings, setSettings] = useState<AssistantSettings | null>(null)
  const [keys, setKeys] = useState<AssistantKey[]>([])
  const [keysAll, setKeysAll] = useState(false)
  const [usage, setUsage] = useState<Record<string, AssistantKeyUsage>>({})
  const [keyName, setKeyName] = useState('')
  const [keyScopes, setKeyScopes] = useState<string[]>(['chat', 'read'])
  const [perMinute, setPerMinute] = useState(30)
  const [perDay, setPerDay] = useState(500)
  const [newSecret, setNewSecret] = useState<{ name: string; secret: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const [keySaving, setKeySaving] = useState(false)
  const [slotDraft, setSlotDraft] = useState('nexusroute')
  const [localPathDraft, setLocalPathDraft] = useState('')
  const [allowMembersDraft, setAllowMembersDraft] = useState(false)
  const [settingsSaving, setSettingsSaving] = useState(false)

  const openConversation = useCallback(async (id: string) => {
    setActiveId(id)
    setLoadingTalk(true)
    setError(null)
    try {
      const conversation: AssistantConversation = await getAssistantConversation(id)
      setMessages(conversation.messages)
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Could not open that talk.'))
      }
    } finally {
      setLoadingTalk(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const [nextModels, listed] = await Promise.all([
          getAssistantModels(),
          listAssistantConversations(),
        ])
        if (!active) return
        setModels(nextModels)
        setConversations(listed.items)
        setUnavailable(false)
        setLoading(false)
        if (!autoSelected.current && listed.items.length > 0) {
          autoSelected.current = true
          void openConversation(listed.items[0].id)
        }
      } catch (cause) {
        if (!active) return
        if (isMissingRoute(cause)) {
          setUnavailable(true)
        } else {
          setError(message(cause, 'Could not read the Nexus assistant.'))
        }
        setLoading(false)
      }
    })()
    return () => {
      active = false
    }
  }, [openConversation])

  const loadKeysPanel = useCallback(async () => {
    if (!isOwner) return
    try {
      const [nextSettings, listed] = await Promise.all([
        getAssistantSettings(),
        listAssistantKeys(),
      ])
      setSettings(nextSettings)
      setSlotDraft(nextSettings.slot || nextSettings.active || 'nexusroute')
      setLocalPathDraft(nextSettings.local_model_path || '')
      setAllowMembersDraft(Boolean(nextSettings.allow_member_keys))
      setKeys(listed.items)
      setKeysAll(Boolean(listed.all))
      setShowKeys(true)
    } catch (cause) {
      // Older backend or member without key access: hide this section cleanly.
      if (isMissingRoute(cause)) {
        setShowKeys(false)
      } else if (cause instanceof ApiError && /403|only the owner/i.test(cause.message)) {
        setShowKeys(false)
      } else {
        setShowKeys(false)
      }
    }
  }, [isOwner])

  useEffect(() => {
    void loadKeysPanel()
  }, [loadKeysPanel])

  async function refreshConversations() {
    try {
      const listed = await listAssistantConversations()
      setConversations(listed.items)
    } catch {
      // The talk still stands if the saved list refreshes later.
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const text = draft.trim()
    if (!text || sending) return
    setSending(true)
    setError(null)
    setNotice(null)
    try {
      const result = await sendAssistantMessage(text, activeId)
      const now = new Date().toISOString()
      const userLine: AssistantMessage = {
        id: Date.now(),
        role: 'user',
        content: text,
        created_at: now,
      }
      setMessages((rows) => [...rows, userLine, result.message])
      setActiveId(result.conversation_id)
      setDraft('')
      if (result.slot_label) {
        setModels((current) =>
          current
            ? {
                ...current,
                active: result.slot || current.active,
                label: result.slot_label,
                indicator: `Thinking with ${result.slot_label}`,
              }
            : current,
        )
      }
      await refreshConversations()
      composerRef.current?.focus()
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Nexus could not answer that message.'))
      }
    } finally {
      setSending(false)
    }
  }

  function startNewTalk() {
    setActiveId(null)
    setMessages([])
    setError(null)
    setNotice(null)
    composerRef.current?.focus()
  }

  async function saveSlotSettings(event: FormEvent) {
    event.preventDefault()
    if (settingsSaving) return
    setSettingsSaving(true)
    setError(null)
    setNotice(null)
    try {
      const saved = await saveAssistantSettings({
        slot: slotDraft,
        local_model_path: localPathDraft,
        allow_member_keys: allowMembersDraft,
      })
      setSettings(saved)
      setModels(saved)
      setNotice(
        saved.slot === 'local'
          ? 'Assistant slot saved: local model.'
          : 'Assistant slot saved: NexusRoute.',
      )
    } catch (cause) {
      setError(message(cause, 'Could not save the assistant slot.'))
    } finally {
      setSettingsSaving(false)
    }
  }

  function toggleScope(value: string) {
    setKeyScopes((current) =>
      current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value],
    )
  }

  async function createKey(event: FormEvent) {
    event.preventDefault()
    if (keySaving) return
    setKeySaving(true)
    setError(null)
    setNotice(null)
    try {
      const created = await createAssistantKey({
        name: keyName.trim(),
        scopes: keyScopes,
        requests_per_minute: perMinute,
        requests_per_day: perDay,
      })
      if (created.secret) {
        setNewSecret({ name: created.name, secret: created.secret })
        setCopied(false)
      }
      setKeyName('')
      setNotice(`Created the key "${created.name}". Copy the secret now. It is shown once.`)
      await loadKeysPanel()
    } catch (cause) {
      setError(message(cause, 'Could not create that API key.'))
    } finally {
      setKeySaving(false)
    }
  }

  async function copySecret() {
    if (!newSecret) return
    try {
      await navigator.clipboard?.writeText(newSecret.secret)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  async function revokeKey(key: AssistantKey) {
    setKeySaving(true)
    setError(null)
    setNotice(null)
    try {
      await revokeAssistantKey(key.id)
      setNotice(`Revoked the key "${key.name}". It can no longer call Nexus.`)
      await loadKeysPanel()
    } catch (cause) {
      setError(message(cause, 'Could not revoke that API key.'))
    } finally {
      setKeySaving(false)
    }
  }

  async function showUsage(key: AssistantKey) {
    try {
      const next = await getAssistantKeyUsage(key.id)
      setUsage((rows) => ({ ...rows, [key.id]: next }))
    } catch (cause) {
      setError(message(cause, 'Could not read usage for that key.'))
    }
  }

  if (unavailable) return null

  const slotText = models?.indicator || 'Thinking with NexusRoute'

  return (
    <section
      aria-labelledby="assistant-title"
      className={`section-page assistant-page${liteMode ? ' is-lite' : ''}`}
      id="nexus-assistant"
    >
      <header className="section-hero assistant-hero">
        <div className="assistant-hero-mark" aria-hidden="true">
          <NexusIcon size={24} />
        </div>
        <p className="eyebrow">Nexus assistant</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="assistant-title">
            Nexus assistant
          </h1>
          <span className="assistant-slot-pill" role="status">
            <span aria-hidden="true" className="assistant-slot-dot" />
            {slotText}
          </span>
        </div>
        <p className="section-lede">
          Nexus remembers you, works in your Nexus voice and starts real work for you.
          Each answer shows what Nexus did in plain words. The model is one swappable
          part, so a trained local model can sit in the same slot later.
        </p>
      </header>

      {error && (
        <p className="error-banner assistant-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="account-help assistant-notice" role="status">
          {notice}
        </p>
      )}

      <div className="assistant-grid">
        <aside aria-label="Saved talks" className="panel assistant-talks">
          <div className="panel-head assistant-panel-head">
            <h2 className="panel-title">Saved talks</h2>
            <button
              className="button button-quiet assistant-small-button"
              onClick={startNewTalk}
              type="button"
            >
              <PlusIcon />
              <span>New talk</span>
            </button>
          </div>
          {loading ? (
            <p className="empty-state">Reading saved talks…</p>
          ) : conversations.length === 0 ? (
            <p className="empty-state">No saved talks yet. Ask Nexus something.</p>
          ) : (
            <ul className="assistant-talk-list">
              {conversations.map((item) => (
                <li key={item.id}>
                  <button
                    aria-current={activeId === item.id ? 'true' : undefined}
                    className={`assistant-talk${activeId === item.id ? ' is-active' : ''}`}
                    onClick={() => void openConversation(item.id)}
                    type="button"
                  >
                    <span className="assistant-talk-title">{item.title}</span>
                    <span className="assistant-talk-meta">
                      {item.message_count} {item.message_count === 1 ? 'line' : 'lines'} ·{' '}
                      {when(item.updated_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <section aria-label="Talk with Nexus" className="panel assistant-chat">
          <div className="panel-head assistant-panel-head">
            <div>
              <h2 className="panel-title">
                {activeId
                  ? conversations.find((item) => item.id === activeId)?.title || 'Talk'
                  : 'New talk'}
              </h2>
              <p className="panel-note">
                Ask a question, or tell Nexus to start work. Risky steps stop for your OK.
              </p>
            </div>
            <span className="assistant-model-chip">
              <NexusIcon size={14} />
              {models?.label || 'NexusRoute'}
            </span>
          </div>

          <div aria-live="polite" className="assistant-thread">
            {loadingTalk ? (
              <p className="empty-state">Opening the saved talk…</p>
            ) : messages.length === 0 ? (
              <div className="assistant-empty">
                <strong>Ask Nexus anything.</strong>
                <p>
                  Try “build a site for Maple Bean” or “what ran today?”. Nexus says
                  what it did in one line under each answer.
                </p>
              </div>
            ) : (
              messages.map((item) => (
                <article
                  className={`assistant-message is-${item.role}`}
                  key={`${item.role}-${item.id}`}
                >
                  <div className="assistant-message-head">
                    <span>{item.role === 'assistant' ? 'Nexus' : 'You'}</span>
                    <time dateTime={item.created_at}>{when(item.created_at)}</time>
                  </div>
                  <p className="assistant-message-text">{item.content}</p>
                  {item.role === 'assistant' && (
                    <ToolLines lines={item.tool_lines || []} />
                  )}
                </article>
              ))
            )}
            {sending && (
              <p className="assistant-thinking" role="status">
                Nexus is thinking…
              </p>
            )}
          </div>

          <form className="assistant-composer" onSubmit={(event) => void submit(event)}>
            <label className="sr-only" htmlFor="assistant-message-input">
              Message Nexus
            </label>
            <textarea
              id="assistant-message-input"
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault()
                  event.currentTarget.form?.requestSubmit()
                }
              }}
              placeholder="Ask Nexus or tell it what to start…"
              ref={composerRef}
              rows={2}
              value={draft}
            />
            <button
              className="button assistant-send"
              disabled={sending || !draft.trim()}
              type="submit"
            >
              <SendIcon />
              <span>{sending ? 'Sending…' : 'Send'}</span>
            </button>
          </form>
        </section>
      </div>

      {isOwner && showKeys && (
        <section aria-labelledby="assistant-keys-title" className="panel assistant-keys">
          <div className="panel-head assistant-panel-head">
            <div>
              <h2 className="panel-title" id="assistant-keys-title">
                API keys for other apps
              </h2>
              <p className="panel-note">
                A key lets another app talk to this same Nexus assistant. Keys are
                masked after you create them. The secret is shown once.
              </p>
            </div>
            <span className="panel-tag">
              <KeyIcon /> {keys.length} {keys.length === 1 ? 'key' : 'keys'}
            </span>
          </div>

          {settings && (
            <form className="assistant-settings" onSubmit={(event) => void saveSlotSettings(event)}>
              <h3>Assistant model slot</h3>
              <div
                aria-label="Assistant model slot"
                className="account-role-options assistant-slot-options"
                role="group"
              >
                <button
                  aria-pressed={slotDraft === 'nexusroute'}
                  className={`account-role-option${slotDraft === 'nexusroute' ? ' is-selected' : ''}`}
                  disabled={settingsSaving}
                  onClick={() => setSlotDraft('nexusroute')}
                  type="button"
                >
                  <strong>NexusRoute</strong>
                  <span>Use the existing NexusRoute gateway and key pool.</span>
                </button>
                <button
                  aria-pressed={slotDraft === 'local'}
                  className={`account-role-option${slotDraft === 'local' ? ' is-selected' : ''}`}
                  disabled={settingsSaving}
                  onClick={() => setSlotDraft('local')}
                  type="button"
                >
                  <strong>Local model</strong>
                  <span>Load a trained model from a folder on the server.</span>
                </button>
              </div>
              <div className="assistant-settings-row">
                <label htmlFor="assistant-local-path">Local model path</label>
                <input
                  disabled={settingsSaving}
                  id="assistant-local-path"
                  onChange={(event) => setLocalPathDraft(event.target.value)}
                  placeholder="For example /models/nexus-tuned"
                  type="text"
                  value={localPathDraft}
                />
              </div>
              <label className="assistant-check assistant-check-inline">
                <input
                  checked={allowMembersDraft}
                  disabled={settingsSaving}
                  onChange={(event) => setAllowMembersDraft(event.target.checked)}
                  type="checkbox"
                />
                <span>Allow members to create their own API keys (off by default)</span>
              </label>
              <div className="assistant-settings-actions">
                <button
                  className="button button-quiet assistant-small-button"
                  disabled={settingsSaving}
                  type="submit"
                >
                  {settingsSaving ? 'Saving…' : 'Save model slot'}
                </button>
              </div>
            </form>
          )}

          {newSecret && (
            <div className="assistant-secret-box" role="status">
              <strong>Secret for “{newSecret.name}”</strong>
              <p>Copy this now. It is shown once and cannot be shown again.</p>
              <div className="assistant-secret-row">
                <code>{newSecret.secret}</code>
                <button
                  className="button button-quiet assistant-small-button"
                  onClick={() => void copySecret()}
                  type="button"
                >
                  {copied ? <CheckIcon /> : <CopyIcon />}
                  <span>{copied ? 'Copied' : 'Copy'}</span>
                </button>
              </div>
              <button
                className="button button-quiet assistant-small-button"
                onClick={() => setNewSecret(null)}
                type="button"
              >
                I saved it
              </button>
            </div>
          )}

          <form className="assistant-key-form" onSubmit={(event) => void createKey(event)}>
            <div className="assistant-settings-row">
              <label htmlFor="assistant-key-name">Key name</label>
              <input
                disabled={keySaving}
                id="assistant-key-name"
                onChange={(event) => setKeyName(event.target.value)}
                placeholder="For example Booking site"
                type="text"
                value={keyName}
              />
            </div>
            <fieldset className="assistant-scopes">
              <legend>What can this key do?</legend>
              {SCOPES.map((scope) => (
                <label className="assistant-check" key={scope.value}>
                  <input
                    checked={keyScopes.includes(scope.value)}
                    disabled={keySaving}
                    onChange={() => toggleScope(scope.value)}
                    type="checkbox"
                  />
                  <span>
                    <strong>{scope.label}</strong> <em>({scope.value})</em> — {scope.hint}
                  </span>
                </label>
              ))}
            </fieldset>
            <div className="assistant-limit-row">
              <div className="assistant-settings-row">
                <label htmlFor="assistant-key-minute">Requests per minute</label>
                <input
                  disabled={keySaving}
                  id="assistant-key-minute"
                  min={1}
                  max={600}
                  onChange={(event) => setPerMinute(Number(event.target.value))}
                  type="number"
                  value={perMinute}
                />
              </div>
              <div className="assistant-settings-row">
                <label htmlFor="assistant-key-day">Requests per day</label>
                <input
                  disabled={keySaving}
                  id="assistant-key-day"
                  min={1}
                  max={100000}
                  onChange={(event) => setPerDay(Number(event.target.value))}
                  type="number"
                  value={perDay}
                />
              </div>
            </div>
            <div className="assistant-settings-actions">
              <button
                className="button assistant-create-key"
                disabled={keySaving || !keyName.trim() || keyScopes.length === 0}
                type="submit"
              >
                <KeyIcon />
                <span>{keySaving ? 'Creating…' : 'Create key'}</span>
              </button>
            </div>
          </form>

          {keys.length === 0 ? (
            <p className="empty-state">
              No API keys yet. Create one above when another app needs to call Nexus.
            </p>
          ) : (
            <ul aria-label="Assistant API keys" className="assistant-key-list">
              {keys.map((key) => {
                const detail = usage[key.id]
                return (
                  <li className={`assistant-key-row${key.revoked ? ' is-revoked' : ''}`} key={key.id}>
                    <div className="assistant-key-top">
                      <strong>{key.name}</strong>
                      <span className={`assistant-key-state${key.revoked ? ' is-revoked' : ''}`}>
                        {key.revoked ? 'Revoked' : 'Active'}
                      </span>
                      {keysAll && key.account_label && (
                        <span className="assistant-key-account">{key.account_label}</span>
                      )}
                    </div>
                    <code className="assistant-key-mask">{key.masked_key}</code>
                    <div className="assistant-key-scopes">
                      {key.scopes.map((scope) => (
                        <span className="assistant-scope-chip" key={scope}>
                          {scope}
                        </span>
                      ))}
                    </div>
                    <p className="assistant-key-usage-line">
                      Used {key.usage?.total ?? 0} times · {key.usage?.last_day ?? 0} today ·{' '}
                      {key.usage?.last_minute ?? 0} in the last minute.
                      {' '}Limits: {key.requests_per_minute}/min, {key.requests_per_day}/day.
                    </p>
                    <p className="assistant-key-meta">
                      Created {when(key.created_at)} · Last used {when(key.last_used_at)}
                    </p>
                    <div className="assistant-key-actions">
                      <button
                        className="button button-quiet assistant-small-button"
                        onClick={() => void showUsage(key)}
                        type="button"
                      >
                        <RefreshIcon />
                        <span>Usage</span>
                      </button>
                      {!key.revoked && (
                        <button
                          className="button button-quiet assistant-small-button"
                          disabled={keySaving}
                          onClick={() => void revokeKey(key)}
                          type="button"
                        >
                          <XIcon />
                          <span>Revoke</span>
                        </button>
                      )}
                    </div>
                    {detail && (
                      <div className="assistant-usage-detail">
                        <p>
                          Total {detail.total} calls · {detail.last_day} today ·{' '}
                          {detail.last_minute} in the last minute.
                        </p>
                        {detail.recent.length > 0 && (
                          <ul>
                            {detail.recent.slice(0, 5).map((entry) => (
                              <li key={entry.id}>
                                {when(entry.created_at)} · {entry.scope || 'chat'} ·{' '}
                                {entry.outcome}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      )}

      <p className="assistant-footnote">
        Other apps call <code>POST /api/assistant/message</code> with a Bearer key.
        The model slot is one swappable part.{' '}
        <Link className="inline-link" to="/settings">
          Account settings
        </Link>
      </p>
    </section>
  )
}
