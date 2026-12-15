import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  getThread,
  listThreads,
  removeThreadMember,
  type ThreadDetail,
  type ThreadSummary,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { teamPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function joined(value: string | undefined): string {
  if (!value) return 'Not recorded'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function TeamPage() {
  const [threads, setThreads] = useState<ThreadSummary[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<ThreadDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)
  const [removingId, setRemovingId] = useState<string | null>(null)
  const [removeError, setRemoveError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const rows = await listThreads('shared')
      setThreads(rows)
      setLoadError(null)
      setSelectedId((current) => {
        if (current && rows.some((thread) => thread.id === current)) return current
        return rows[0]?.id ?? null
      })
    } catch (cause) {
      setLoadError(message(cause, 'Could not read the shared threads.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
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
        if (!cancelled) {
          setDetail(next)
          setLoadError(null)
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

  async function remove(memberId: string, name: string) {
    if (!detail) return
    setRemovingId(memberId)
    setRemoveError(null)
    setNotice(null)
    try {
      await removeThreadMember(detail.id, memberId)
      setNotice(`${name} was removed from ${detail.name}.`)
      await refresh()
      setRevision((current) => current + 1)
    } catch (cause) {
      setRemoveError(message(cause, 'Could not remove that member.'))
    } finally {
      setRemovingId(null)
    }
  }

  const uniquePeople = new Set(
    threads.flatMap((thread) => thread.members.map((member) => member.id)),
  ).size
  const messageCount = threads.reduce((total, thread) => total + thread.message_count, 0)
  const ownerCount = new Set(
    threads.flatMap((thread) =>
      thread.members.filter((member) => member.role === 'owner').map((member) => member.id),
    ),
  ).size

  return (
    <section aria-labelledby="team-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={teamPage} />
        <p className="eyebrow">Operations</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="team-title">
            Team
          </h1>
          <span className="status-pill">Live · from thread membership</span>
        </div>
        <p className="section-lede">
          The people in your shared threads. Every name, email, role and join date comes
          from the existing thread tables. Messages stay in Team Chat.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Team summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Shared threads</p>
          <p className="stat-value">{loading ? '—' : threads.length}</p>
          <p className="stat-foot">Stored now</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">People</p>
          <p className="stat-value">{loading ? '—' : uniquePeople}</p>
          <p className="stat-foot">Across these threads</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Messages</p>
          <p className="stat-value">{loading ? '—' : messageCount}</p>
          <p className="stat-foot">Counted from threads</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Creators</p>
          <p className="stat-value">{loading ? '—' : ownerCount}</p>
          <p className="stat-foot">Cannot be removed</p>
        </article>
      </section>

      {!loading && threads.length === 0 ? (
        <section className="panel" aria-labelledby="team-empty-title">
          <div className="panel-head">
            <h2 className="panel-title" id="team-empty-title">
              No shared threads yet
            </h2>
            <span className="panel-tag">Empty</span>
          </div>
          <p className="empty-state">
            A shared thread holds its members here. Start one in{' '}
            <Link className="inline-link" to="/team-chat">
              Team Chat
            </Link>
            , invite an account by email, then return to see the member list.
          </p>
        </section>
      ) : (
        <div className="threads-grid">
          <section className="panel" aria-labelledby="team-thread-list">
            <div className="panel-head">
              <h2 className="panel-title" id="team-thread-list">
                Shared threads
              </h2>
              <span className="panel-tag">{loading ? 'Reading' : threads.length}</span>
            </div>
            {loading ? (
              <p className="empty-state">Loading threads…</p>
            ) : (
              <div className="thread-list">
                {threads.map((thread) => (
                  <button
                    aria-pressed={selectedId === thread.id}
                    className={`thread-row ${
                      selectedId === thread.id ? 'thread-row-active' : ''
                    }`}
                    key={thread.id}
                    onClick={() => {
                      setSelectedId(thread.id)
                      setRemoveError(null)
                      setNotice(null)
                    }}
                    type="button"
                  >
                    <span className="thread-row-top">
                      <span className="thread-name">{thread.name}</span>
                      <span className="thread-meta">
                        {thread.members.length} {thread.members.length === 1 ? 'member' : 'members'}
                      </span>
                    </span>
                    <span className="thread-meta">
                      {thread.message_count}{' '}
                      {thread.message_count === 1 ? 'message' : 'messages'}
                      {thread.is_member ? ' · You are a member' : ' · Read only'}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </section>

          <section className="panel thread-panel" aria-labelledby="team-members-title">
            {!detail ? (
              <p className="empty-state">
                {loading ? 'Reading members…' : 'Choose a thread to see its members.'}
              </p>
            ) : (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title" id="team-members-title">
                      {detail.name} members
                    </h2>
                    <p className="thread-members">
                      {detail.members.length}{' '}
                      {detail.members.length === 1 ? 'person' : 'people'} in this thread
                    </p>
                  </div>
                  <span className="panel-tag">{detail.is_member ? 'Member' : 'Read only'}</span>
                </div>

                <table className="data-table">
                  <caption className="visually-hidden">
                    Members of {detail.name}
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Member</th>
                      <th scope="col">Role</th>
                      <th scope="col">Joined</th>
                      <th scope="col">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.members.map((member) => (
                      <tr key={member.id}>
                        <th scope="row">
                          {member.display_name}
                          <br />
                          <span className="thread-meta">
                            {member.email || 'No email on this account'}
                          </span>
                        </th>
                        <td>{member.role === 'owner' ? 'Owner' : 'Member'}</td>
                        <td>{joined(member.joined_at)}</td>
                        <td>
                          {member.role === 'owner' ? (
                            <span className="panel-tag">Creator</span>
                          ) : detail.is_member ? (
                            <button
                              className="row-action"
                              disabled={removingId === member.id}
                              onClick={() => void remove(member.id, member.display_name)}
                              type="button"
                            >
                              {removingId === member.id ? 'Removing…' : 'Remove'}
                            </button>
                          ) : (
                            <span className="panel-tag">No access</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {notice && <p className="form-note">{notice}</p>}
                {removeError && (
                  <p className="form-note form-note-error" role="alert">
                    {removeError}
                  </p>
                )}
                <p className="panel-note">
                  Need to write a message or invite someone?{' '}
                  <Link className="inline-link" to="/team-chat">
                    Open Team Chat
                  </Link>
                  . The creator cannot be removed. Any other member can be removed by a
                  member of this thread.
                </p>
              </>
            )}
          </section>
        </div>
      )}
    </section>
  )
}

export default TeamPage
