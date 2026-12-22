import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  ApiError,
  getConversation,
  markConversationRead,
  type Conversation,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { messagesPage } from './destinations'

function when(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function ConversationPage() {
  const { conversationId } = useParams()
  const [conversation, setConversation] = useState<Conversation | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    if (!conversationId) {
      setError('That conversation has no ID.')
      setLoading(false)
      return
    }
    void (async () => {
      try {
        const next = await getConversation(conversationId)
        if (cancelled) return
        setConversation(next)
        setError(null)
        if (next.messages.some((message) => message.unread)) {
          try {
            await markConversationRead(next.id)
          } catch {
            // Reading a conversation must still work if the read marker fails.
          }
        }
      } catch (cause) {
        if (!cancelled) {
          setError(
            cause instanceof ApiError
              ? cause.message
              : 'Could not open that conversation.',
          )
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [conversationId])

  return (
    <section aria-labelledby="conversation-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={messagesPage} />
        <p className="eyebrow">Workspace</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="conversation-title">
            {conversation?.title ?? 'Conversation'}
          </h1>
          <span className="status-pill">Live · saved chat</span>
        </div>
        <p className="section-lede">
          A saved Nexus conversation opened from Finder. Only this account can read it.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}

      <section className="panel" aria-labelledby="conversation-messages-title">
        <div className="panel-head">
          <h2 className="panel-title" id="conversation-messages-title">
            Messages
          </h2>
          <span className="panel-tag">
            {conversation ? conversation.messages.length : 'Reading'}
          </span>
        </div>
        {loading ? (
          <p className="empty-state">Reading the conversation…</p>
        ) : !conversation ? (
          <p className="empty-state">That conversation is not in this account.</p>
        ) : conversation.messages.length === 0 ? (
          <p className="empty-state">
            This conversation has no messages yet.{' '}
            <Link className="inline-link" to="/">
              Open Nexus to start it.
            </Link>
          </p>
        ) : (
          <div className="thread-messages">
            {conversation.messages.map((message) => (
              <article className="thread-message" key={message.id}>
                <div className="thread-message-head">
                  <span>{message.role === 'assistant' ? 'Nexus' : 'You'}</span>
                  <time dateTime={message.created_at}>{when(message.created_at)}</time>
                </div>
                {message.paste_id ? (
                  <p>
                    {message.content.replace(/\s*·\s*open in Paste bin\s*$/i, '')} ·{' '}
                    <Link
                      className="inline-link"
                      to={`/paste-bin?paste=${encodeURIComponent(message.paste_id)}`}
                    >
                      open in Paste bin
                    </Link>
                  </p>
                ) : (
                  <p>{message.content}</p>
                )}
              </article>
            ))}
          </div>
        )}
        <p className="panel-note">
          <Link className="inline-link" to="/finder">
            Back to Finder
          </Link>
        </p>
      </section>
    </section>
  )
}

export default ConversationPage
