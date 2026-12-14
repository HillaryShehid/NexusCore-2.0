import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  getHealth,
  getModelStatus,
  type HealthStatus,
  type ModelStatus,
} from '../lib/api'
import { livePages } from './destinations'

function HealthPanel({
  health,
  model,
  error,
}: {
  health: HealthStatus | null
  model: ModelStatus | null
  error: string | null
}) {
  if (error) {
    return <p className="empty-state">{error}</p>
  }
  return (
    <ul className="plain-list">
      <li>
        <strong>Backend</strong>:{' '}
        {health ? (health.status === 'ok' ? 'OK' : 'Degraded') : 'Reading…'}
      </li>
      <li>
        <strong>Database</strong>:{' '}
        {health
          ? `${health.database.backend === 'turso' ? 'Turso' : 'Local SQLite'} · ${
              health.database.connected ? 'connected' : 'not connected'
            }`
          : 'Reading…'}
      </li>
      <li>
        <strong>Signed-up accounts</strong>: {health?.accounts ?? 'Reading…'}
      </li>
      <li>
        <strong>Model</strong>:{' '}
        {model
          ? model.model_connected
            ? `${model.source === 'key_pool' ? 'Key pool' : 'Gateway'} · ${
                model.active_keys
              } active ${model.active_keys === 1 ? 'key' : 'keys'}`
            : 'No model connected. Nexus replies in mock mode.'
          : 'Reading…'}
      </li>
    </ul>
  )
}

function HelpPage() {
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const [model, setModel] = useState<ModelStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const [nextHealth, nextModel] = await Promise.all([getHealth(), getModelStatus()])
        if (!cancelled) {
          setHealth(nextHealth)
          setModel(nextModel)
          setError(null)
        }
      } catch (cause) {
        if (!cancelled) {
          setError(
            cause instanceof ApiError
              ? cause.message
              : 'Could not read the system status.',
          )
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <section aria-labelledby="help-title" className="section-page">
      <header className="section-hero">
        <span aria-hidden="true" className="section-watermark">
          ?
        </span>
        <p className="eyebrow">System</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="help-title">
            Help
          </h1>
          <span className="status-pill">Live · from this build</span>
        </div>
        <p className="section-lede">
          What NexusCore does today, what it does not do, and the state of the running
          system. Every item on this page comes from the app you are using.
        </p>
      </header>

      <section aria-label="Help summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Working pages</p>
          <p className="stat-value">{livePages.length}</p>
          <p className="stat-foot">Every rail page is real</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Backend</p>
          <p className="stat-value">
            {health ? (health.status === 'ok' ? 'OK' : 'Degraded') : '—'}
          </p>
          <p className="stat-foot">Live health check</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Database</p>
          <p className="stat-value">
            {health ? (health.database.backend === 'turso' ? 'Turso' : 'Local') : '—'}
          </p>
          <p className="stat-foot">
            {health
              ? health.database.connected
                ? 'Connected'
                : 'Not connected'
              : 'Reading'}
          </p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Signed-up accounts</p>
          <p className="stat-value">{health?.accounts ?? '—'}</p>
          <p className="stat-foot">Accounts with an email</p>
        </article>
      </section>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}

      <div className="dash-grid">
        <section className="panel" aria-labelledby="help-works">
          <div className="panel-head">
            <h2 className="panel-title" id="help-works">
              What works now
            </h2>
            <span className="panel-tag">Useful today</span>
          </div>
          <ul className="plain-list">
            <li>
              <strong>Accounts</strong>: create an account, sign in, change your display
              name and sign out. The owner can read every account and its chats in
              Settings.
            </li>
            <li>
              <strong>Nexus chat</strong>: conversations, durable memories and reminders.
              A reminder can notify the browser, speak aloud or ring the phone when push
              is set up.
            </li>
            <li>
              <strong>
                <Link className="inline-link" to="/calls">
                  Calls
                </Link>
              </strong>
              : add a business, log a call, set a follow-up and see real counts.
            </li>
            <li>
              <strong>
                <Link className="inline-link" to="/messages">
                  Messages
                </Link>{' '}
                and{' '}
                <Link className="inline-link" to="/team-chat">
                  Team Chat
                </Link>
              </strong>
              : start a thread, invite an account by email, send a message and see who
              wrote it and when. Unread counts mark new messages.
            </li>
            <li>
              <strong>
                <Link className="inline-link" to="/leaderboard">
                  Leaderboard
                </Link>
              </strong>
              : counts of chat messages, team messages, chats and reminders for each
              account.
            </li>
            <li>
              <strong>
                <Link className="inline-link" to="/router">
                  NexusRoute
                </Link>
              </strong>
              : saved provider keys, Fastest or Smartest routing, and custom
              OpenAI-compatible providers.
            </li>
          </ul>
        </section>

        <section className="panel" aria-labelledby="help-limits">
          <div className="panel-head">
            <h2 className="panel-title" id="help-limits">
              Known limits
            </h2>
            <span className="panel-tag">Not in this build</span>
          </div>
          <ul className="plain-list">
            <li>Messages are internal. There is no email or social inbox.</li>
            <li>Nexus does not draft or send replies for you.</li>
            <li>
              There is no website builder, payment or invoice record, partner record or
              file storage.
            </li>
            <li>There is no email verification and no password reset.</li>
            <li>
              Only one owner flag exists. Other accounts share the workspace but cannot
              open the owner view.
            </li>
            <li>
              A direct thread has exactly two members. A thread cannot be renamed, and a
              message cannot be edited or deleted.
            </li>
            <li>
              New thread messages appear when you open the page or send a message. There
              is no live push for thread messages.
            </li>
            <li>
              A sleeping free host pauses reminders and push until it wakes again.
            </li>
            <li>
              The FreeLLMAPI (local) preset works only when the backend runs on your own
              computer.
            </li>
          </ul>
        </section>
      </div>

      <div className="dash-grid">
        <section className="panel" aria-labelledby="help-how">
          <div className="panel-head">
            <h2 className="panel-title" id="help-how">
              How to use it
            </h2>
          </div>
          <ol className="plain-list">
            <li>Sign in, or use local owner mode on your own computer.</li>
            <li>
              Open the Nexus panel to chat, save a memory or set a reminder.
            </li>
            <li>
              Use Calls to record a business call, then check Follow-ups due.
            </li>
            <li>
              Use Messages for one person. Use Team Chat for a shared thread. Invite by
              the email on that person’s account.
            </li>
            <li>
              Open Leaderboard to see stored activity, and Settings to change your name.
            </li>
          </ol>
        </section>

        <section className="panel" aria-labelledby="help-system">
          <div className="panel-head">
            <h2 className="panel-title" id="help-system">
              System status
            </h2>
            <span className="panel-tag">Live</span>
          </div>
          <HealthPanel health={health} model={model} error={error} />
        </section>
      </div>
    </section>
  )
}

export default HelpPage
