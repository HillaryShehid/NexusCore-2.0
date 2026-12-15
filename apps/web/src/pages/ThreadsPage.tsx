import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  createThread,
  getThread,
  inviteThreadMember,
  listThreads,
  markThreadRead,
  sendThreadMessage,
  type ThreadDetail,
  type ThreadKind,
  type ThreadSummary,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { messagesPage, teamChatPage } from './destinations'

type ThreadsPageProps = {
  kind: ThreadKind
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function ThreadsPage({ kind }: ThreadsPageProps) {
  const isTeam = kind === 'shared'
  const [threads, setThreads] = useState<ThreadSummary[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<ThreadDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)

  const [name, setName] = useState('')
  const [invite, setInvite] = useState('')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [createNotice, setCreateNotice] = useState<string | null>(null)

  const [body, setBody] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState<string | null>(null)

  const [memberEmail, setMemberEmail] = useState('')
  const [inviting, setInviting] = useState(false)
  const [inviteError, setInviteError] = useState<string | null>(null)
  const [inviteNotice, setInviteNotice] = useState<string | null>(null)

  const refresh = useCallback(
    async (selectId?: string) => {
      try {
        const rows = await listThreads(kind)
        setThreads(rows)
        setLoadError(null)
        setSelectedId((current) => {
          if (selectId && rows.some((thread) => thread.id === selectId)) {
            return selectId
          }
          if (current && rows.some((thread) => thread.id === current)) {
            return current
          }
          return rows[0]?.id ?? null
        })
      } catch (cause) {
        setLoadError(message(cause, 'Could not read the threads.'))
      } finally {
        setLoading(false)
      }
    },
    [kind],
  )

  useEffect(() => {
    setLoading(true)
    setSelectedId(null)
    setDetail(null)
    void refresh()
  }, [refresh])

  useEffect(() => {
    if (!selectedId) {
      setDetail(null)
      return
    }
    let cancelled = false
    void (async () => {
      try {
        const next = await getThread(selectedId)
        if (cancelled) return
        setDetail(next)
        setLoadError(null)
        if (next.is_member && next.unread_count > 0) {
          await markThreadRead(selectedId)
          if (!cancelled) {
            setThreads((current) =>
              current.map((thread) =>
                thread.id === next.id ? { ...thread, unread_count: 0 } : thread,
              ),
            )
          }
        }
      } catch (cause) {
        if (!cancelled) {
          setLoadError(message(cause, 'Could not open that thread.'))
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [selectedId, revision])

  async function submitThread(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setCreateError(null)
    setCreateNotice(null)
    if (!name.trim()) {
      setCreateError('Give the thread a name first.')
      return
    }
    if (!isTeam && !invite.trim()) {
      setCreateError('Invite one account by email to start a direct message.')
      return
    }

    setCreating(true)
    try {
      const created = await createThread({
        name: name.trim(),
        kind,
        member_emails: invite.trim() ? [invite.trim()] : [],
      })
      setName('')
      setInvite('')
      setCreateNotice(`${created.name} is ready.`)
      await refresh(created.id)
    } catch (cause) {
      setCreateError(message(cause, 'Could not create that thread.'))
    } finally {
      setCreating(false)
    }
  }

  async function submitMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!detail || !body.trim()) return
    setSendError(null)
    setSending(true)
    try {
      await sendThreadMessage(detail.id, body.trim())
      setBody('')
      await refresh()
      setRevision((current) => current + 1)
    } catch (cause) {
      setSendError(message(cause, 'Could not send that message.'))
    } finally {
      setSending(false)
    }
  }

  async function submitInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!detail || !memberEmail.trim()) return
    setInviteError(null)
    setInviteNotice(null)
    setInviting(true)
    try {
      const member = await inviteThreadMember(detail.id, memberEmail.trim())
      setMemberEmail('')
      setInviteNotice(`${member.display_name} can now read this thread.`)
      await refresh()
      setRevision((current) => current + 1)
    } catch (cause) {
      setInviteError(message(cause, 'Could not invite that account.'))
    } finally {
      setInviting(false)
    }
  }

  const unread = threads.reduce((total, thread) => total + thread.unread_count, 0)
  const messages = threads.reduce((total, thread) => total + thread.message_count, 0)
  const people = new Set(
    threads.flatMap((thread) => thread.members.map((member) => member.id)),
  ).size
  const directFull = detail?.kind === 'direct' && detail.members.length >= 2

  return (
    <section aria-labelledby="threads-title" className="section-page">
      <header className="section-hero" data-tour="messages">
        <PageHeaderIcon page={isTeam ? teamChatPage : messagesPage} />
        <p className="eyebrow">Communication</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="threads-title">
            {isTeam ? 'Team Chat' : 'Messages'}
          </h1>
          <span className="status-pill">Live · saved to the database</span>
        </div>
        <p className="section-lede">
          {isTeam
            ? 'Shared threads for the whole team. Every signed-in account can read a shared thread; members can post and invite another account by email.'
            : 'Direct threads between two accounts. Invite one account by email, then send a message. Only the two members can read it.'}
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Thread summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Threads</p>
          <p className="stat-value">{loading ? '—' : threads.length}</p>
          <p className="stat-foot">{isTeam ? 'Shared threads' : 'Direct threads'}</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Unread</p>
          <p className="stat-value">{loading ? '—' : unread}</p>
          <p className="stat-foot">Waiting for you</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Messages</p>
          <p className="stat-value">{loading ? '—' : messages}</p>
          <p className="stat-foot">Stored in the database</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">People</p>
          <p className="stat-value">{loading ? '—' : people}</p>
          <p className="stat-foot">Across these threads</p>
        </article>
      </section>

      <section className="panel" aria-labelledby="new-thread-title">
        <div className="panel-head">
          <h2 className="panel-title" id="new-thread-title">
            {isTeam ? 'Start a shared thread' : 'Start a direct message'}
          </h2>
          <span className="panel-tag">Invite by account email</span>
        </div>
        <form className="form-grid" onSubmit={submitThread}>
          <label className="field" htmlFor="thread-name">
            <span>Thread name</span>
            <input
              id="thread-name"
              maxLength={80}
              onChange={(event) => setName(event.target.value)}
              placeholder={isTeam ? 'Launch room' : 'Budget review'}
              value={name}
            />
          </label>
          <label className="field" htmlFor="thread-invite">
            <span>{isTeam ? 'Invite by email (optional)' : 'Invite one account by email'}</span>
            <input
              id="thread-invite"
              maxLength={254}
              onChange={(event) => setInvite(event.target.value)}
              placeholder="name@example.com"
              type="email"
              value={invite}
            />
          </label>
          <div className="form-actions">
            <button className="button button-primary" disabled={creating} type="submit">
              {creating
                ? 'Creating…'
                : isTeam
                  ? 'Start shared thread'
                  : 'Start direct message'}
            </button>
          </div>
          {createNotice && <p className="form-note">{createNotice}</p>}
          {createError && (
            <p className="form-note form-note-error" role="alert">
              {createError}
            </p>
          )}
        </form>
      </section>

      <div className="threads-grid">
        <section className="panel" aria-labelledby="thread-list-title">
          <div className="panel-head">
            <h2 className="panel-title" id="thread-list-title">
              {isTeam ? 'Shared threads' : 'Direct messages'}
            </h2>
            <span className="panel-tag">{threads.length}</span>
          </div>
          {loading ? (
            <p className="empty-state">Loading threads…</p>
          ) : threads.length === 0 ? (
            <p className="empty-state">
              {isTeam
                ? 'No shared threads yet. Start one above; anyone on the team can read it.'
                : 'No direct messages yet. Start one above and invite one account by email.'}
            </p>
          ) : (
            <div className="thread-list">
              {threads.map((thread) => (
                <button
                  aria-pressed={selectedId === thread.id}
                  className={`thread-row ${
                    selectedId === thread.id ? 'thread-row-active' : ''
                  }`}
                  key={thread.id}
                  onClick={() => setSelectedId(thread.id)}
                  type="button"
                >
                  <span className="thread-row-top">
                    <span className="thread-name">{thread.name}</span>
                    {thread.unread_count > 0 && (
                      <span className="thread-unread" aria-label={`${thread.unread_count} unread`}>
                        {thread.unread_count}
                      </span>
                    )}
                  </span>
                  <span className="thread-preview">
                    {thread.last_message
                      ? `${thread.last_message.author_name}: ${thread.last_message.body}`
                      : 'No messages yet.'}
                  </span>
                  <span className="thread-meta">
                    {thread.last_message
                      ? when(thread.last_message.created_at)
                      : `${thread.members.length} members`}
                    {!thread.is_member ? ' · Read only' : ''}
                  </span>
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="panel thread-panel" aria-labelledby="thread-detail-title">
          {!detail ? (
            <p className="empty-state">
              {threads.length === 0
                ? 'A thread will appear here once you start one.'
                : 'Choose a thread to read it.'}
            </p>
          ) : (
            <>
              <div className="panel-head">
                <div>
                  <h2 className="panel-title" id="thread-detail-title">
                    {detail.name}
                  </h2>
                  <p className="thread-members">
                    {detail.members.map((member) => member.display_name).join(' · ')}
                  </p>
                </div>
                <span className="panel-tag">
                  {detail.kind === 'shared' ? 'Shared' : 'Direct'} · {detail.message_count}{' '}
                  {detail.message_count === 1 ? 'message' : 'messages'}
                </span>
              </div>

              <div className="thread-messages" aria-live="polite">
                {detail.messages.length === 0 ? (
                  <p className="empty-state">No messages yet. Write the first one.</p>
                ) : (
                  detail.messages.map((item) => (
                    <article className="thread-message" key={item.id}>
                      <div className="thread-message-head">
                        <span>{item.author_name}</span>
                        <time dateTime={item.created_at}>{when(item.created_at)}</time>
                      </div>
                      <p>{item.body}</p>
                    </article>
                  ))
                )}
              </div>

              {detail.is_member ? (
                <form className="thread-composer" onSubmit={submitMessage}>
                  <label className="visually-hidden" htmlFor="thread-body">
                    Message
                  </label>
                  <textarea
                    id="thread-body"
                    maxLength={4000}
                    onChange={(event) => setBody(event.target.value)}
                    placeholder={`Write to ${detail.name}…`}
                    rows={3}
                    value={body}
                  />
                  <div className="thread-composer-actions">
                    <span className="panel-note">Saved to the database.</span>
                    <button
                      className="button button-primary"
                      disabled={sending || !body.trim()}
                      type="submit"
                    >
                      {sending ? 'Sending…' : 'Send'}
                    </button>
                  </div>
                  {sendError && (
                    <p className="form-note form-note-error" role="alert">
                      {sendError}
                    </p>
                  )}
                </form>
              ) : (
                <p className="thread-readonly">
                  Read only. You are not a member of this thread, so you can read it
                  but not post.
                </p>
              )}

              {detail.is_member && !directFull && (
                <form className="thread-invite" onSubmit={submitInvite}>
                  <label className="field" htmlFor="thread-member-email">
                    <span>Invite another account</span>
                    <input
                      id="thread-member-email"
                      maxLength={254}
                      onChange={(event) => setMemberEmail(event.target.value)}
                      placeholder="name@example.com"
                      type="email"
                      value={memberEmail}
                    />
                  </label>
                  <button
                    className="button button-quiet"
                    disabled={inviting || !memberEmail.trim()}
                    type="submit"
                  >
                    {inviting ? 'Inviting…' : 'Invite'}
                  </button>
                </form>
              )}
              {directFull && (
                <p className="panel-note">
                  This direct message already has its two members.
                </p>
              )}
              {inviteNotice && <p className="form-note">{inviteNotice}</p>}
              {inviteError && (
                <p className="form-note form-note-error" role="alert">
                  {inviteError}
                </p>
              )}
            </>
          )}
        </section>
      </div>
    </section>
  )
}

export default ThreadsPage
