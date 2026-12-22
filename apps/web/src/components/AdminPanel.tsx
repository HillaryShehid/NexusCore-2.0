import { useEffect, useRef, useState } from 'react'
import {
  ApiError,
  listAdminAccounts,
  listAdminConversations,
  listAdminMessages,
  type AdminAccount,
  type AdminConversation,
  type AdminMessage,
} from '../lib/api'
import OwnerBackendFacts from './OwnerBackendFacts'
import OwnerMemoryCard from './OwnerMemoryCard'
import OwnerMoneyCard from './OwnerMoneyCard'
import OwnerWatchCard from './OwnerWatchCard'

const PLURALS: Record<string, string> = { memory: 'memories' }

function count(value: number, word: string): string {
  return `${value} ${value === 1 ? word : (PLURALS[word] ?? `${word}s`)}`
}

function formatWhen(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

/** The owner's read-only view of every account and its chats. */
function AdminPanel() {
  const [accounts, setAccounts] = useState<AdminAccount[] | null>(null)
  const [account, setAccount] = useState<AdminAccount | null>(null)
  const [conversations, setConversations] = useState<AdminConversation[] | null>(null)
  const [conversation, setConversation] = useState<AdminConversation | null>(null)
  const [messages, setMessages] = useState<AdminMessage[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [failed, setFailed] = useState<'accounts' | 'conversations' | 'messages' | null>(
    null,
  )
  const requestId = useRef(0)

  useEffect(() => {
    let active = true
    listAdminAccounts()
      .then((rows) => {
        if (active) setAccounts(rows)
      })
      .catch((cause) => {
        if (!active) return
        setFailed('accounts')
        setError(
          cause instanceof ApiError ? cause.message : 'The accounts could not be read.',
        )
      })
    return () => {
      active = false
    }
  }, [])

  async function openAccount(next: AdminAccount) {
    const token = ++requestId.current
    setAccount(next)
    setConversation(null)
    setConversations(null)
    setMessages(null)
    setError(null)
    setFailed(null)
    try {
      const rows = await listAdminConversations(next.id)
      if (token === requestId.current) setConversations(rows)
    } catch (cause) {
      if (token !== requestId.current) return
      setFailed('conversations')
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'The conversations could not be read.',
      )
    }
  }

  async function openConversation(next: AdminConversation) {
    const token = ++requestId.current
    setConversation(next)
    setMessages(null)
    setError(null)
    setFailed(null)
    try {
      const rows = await listAdminMessages(next.id)
      if (token === requestId.current) setMessages(rows)
    } catch (cause) {
      if (token !== requestId.current) return
      setFailed('messages')
      setError(
        cause instanceof ApiError ? cause.message : 'The messages could not be read.',
      )
    }
  }

  return (
    <section aria-labelledby="admin-heading" className="panel admin-panel">
      <div className="panel-head">
        <h2 className="panel-title" id="admin-heading">
          Owner view
        </h2>
        <span className="panel-tag">Read only</span>
      </div>
      <p className="admin-lede">
        Every account and the chats it made. Only the owner can see this page. Nothing
        here can be edited or deleted.
      </p>

      <OwnerBackendFacts />
      <OwnerMemoryCard />
      <OwnerMoneyCard />
      <OwnerWatchCard />

      {error && (
        <p className="auth-error" role="alert">
          {error}
        </p>
      )}

      <div className="admin-grid">
        <div className="admin-column">
          <h3 className="admin-column-title">Accounts</h3>
          <div className="admin-list">
            {accounts === null && failed !== 'accounts' && (
              <p className="admin-empty">Loading accounts…</p>
            )}
            {accounts?.length === 0 && <p className="admin-empty">No accounts.</p>}
            {accounts?.map((row) => (
              <button
                aria-pressed={row.id === account?.id}
                className={`admin-row ${row.id === account?.id ? 'admin-row-active' : ''}`}
                key={row.id}
                onClick={() => void openAccount(row)}
                type="button"
              >
                <span className="admin-row-name">{row.name}</span>
                <span className="admin-row-email">
                  {row.email ?? 'Local owner, no email'}
                </span>
                <span className="admin-row-counts">
                  {count(row.conversations, 'chat')} ·{' '}
                  {count(row.messages, 'message')} ·{' '}
                  {count(row.reminders, 'reminder')} ·{' '}
                  {count(row.memories, 'memory')}
                </span>
                <span className="admin-row-meta">
                  Created {formatWhen(row.created_at)}
                </span>
              </button>
            ))}
          </div>
        </div>

        <div className="admin-column">
          <h3 className="admin-column-title">Conversations</h3>
          <div className="admin-list">
            {!account && <p className="admin-empty">Choose an account.</p>}
            {account && conversations === null && failed !== 'conversations' && (
              <p className="admin-empty">Loading conversations…</p>
            )}
            {account && conversations?.length === 0 && (
              <p className="admin-empty">This account has no conversations.</p>
            )}
            {conversations?.map((row) => (
              <button
                aria-pressed={row.id === conversation?.id}
                className={`admin-row ${
                  row.id === conversation?.id ? 'admin-row-active' : ''
                }`}
                key={row.id}
                onClick={() => void openConversation(row)}
                type="button"
              >
                <span className="admin-row-name">{row.title}</span>
                <span className="admin-row-meta">
                  {count(row.message_count, 'message')} · {formatWhen(row.created_at)}
                </span>
              </button>
            ))}
          </div>
        </div>

        <div className="admin-column">
          <h3 className="admin-column-title">Messages</h3>
          <div className="admin-messages">
            {!conversation && <p className="admin-empty">Choose a conversation.</p>}
            {conversation && messages === null && failed !== 'messages' && (
              <p className="admin-empty">Loading messages…</p>
            )}
            {conversation && messages?.length === 0 && (
              <p className="admin-empty">This conversation has no messages.</p>
            )}
            {messages?.map((row) => (
              <article
                className={`admin-message admin-message-${row.role}`}
                key={row.id}
              >
                <div className="admin-message-head">
                  <span>{row.role === 'user' ? 'Person' : 'Nexus'}</span>
                  <span>{formatWhen(row.created_at)}</span>
                </div>
                <p>{row.content}</p>
              </article>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}

export default AdminPanel
