import { lazy, Suspense, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useDisplayName } from '../lib/auth'
import {
  ApiError,
  getCallSummary,
  getLeaderboard,
  listCalls,
  listConversations,
  listMemories,
  listReminders,
  type CallRecord,
  type CallSummary,
  type ConversationSummary,
  type LeaderboardData,
  type Memory,
  type Reminder,
} from '../lib/api'
import { describeModel, useModelStatus } from '../lib/useModelStatus'
import { useTour } from '../components/AppTour'
import CoreOrb from '../components/CoreOrb'
import Icon from '../components/Icon'
import Reveal from '../components/Reveal'
import { livePages } from './destinations'

// Three.js stays in its own chunk; the CSS orb covers first paint.
const HoloCore = lazy(() => import('../components/HoloCore'))
// Chart code is a separate chunk. The sign-in screen never downloads it.
const ChartPanel = lazy(() => import('../components/charts/ChartPanel'))

const OUTCOME_LABELS: Record<string, string> = {
  connected: 'Connected',
  no_answer: 'No answer',
  callback: 'Call back later',
  interested: 'Interested',
  not_interested: 'Not interested',
}

function currentGreeting(): string {
  const hour = new Date().getHours()
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

function openNexus() {
  window.dispatchEvent(new Event('nexus:toggle'))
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

function OverviewPage() {
  const { startTour } = useTour()
  const { status, failed } = useModelStatus()
  const model = describeModel(status, failed)
  const name = useDisplayName()
  const [summary, setSummary] = useState<CallSummary | null>(null)
  const [calls, setCalls] = useState<CallRecord[]>([])
  const [board, setBoard] = useState<LeaderboardData | null>(null)
  const [monthlyBoard, setMonthlyBoard] = useState<LeaderboardData | null>(null)
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [memories, setMemories] = useState<Memory[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const [
          nextSummary,
          nextCalls,
          nextBoard,
          nextMonthlyBoard,
          nextConversations,
          nextReminders,
          nextMemories,
        ] = await Promise.all([
          getCallSummary(),
          listCalls(),
          getLeaderboard('weekly'),
          getLeaderboard('monthly'),
          listConversations(),
          listReminders(),
          listMemories(),
        ])
        if (cancelled) return
        setSummary(nextSummary)
        setCalls(nextCalls)
        setBoard(nextBoard)
        setMonthlyBoard(nextMonthlyBoard)
        setConversations(nextConversations)
        setReminders(nextReminders)
        setMemories(nextMemories)
        setLoadError(null)
      } catch (cause) {
        if (!cancelled) {
          // A failed read must not leave old totals on the page.
          setSummary(null)
          setCalls([])
          setBoard(null)
          setMonthlyBoard(null)
          setConversations([])
          setReminders([])
          setMemories([])
          setLoadError(
            cause instanceof ApiError
              ? cause.message
              : 'Could not read the stored activity.',
          )
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  const recentCalls = calls.slice(0, 5)
  const topRows = board?.rows.filter((row) => row.total > 0).slice(0, 3) ?? []
  const monthlyActivity = monthlyBoard
    ? [
        {
          label: 'Chat',
          tableLabel: 'Chat messages',
          value: monthlyBoard.totals.chat_messages,
        },
        {
          label: 'Team',
          tableLabel: 'Team messages',
          value: monthlyBoard.totals.team_messages,
        },
        { label: 'Chats', value: monthlyBoard.totals.chats },
        { label: 'Reminders', value: monthlyBoard.totals.reminders },
      ]
    : []

  return (
    <div className="dashboard">
      <header className="dashboard-head">
        <div className="dashboard-intro">
          <p className="eyebrow">Home</p>
          <h1 className="dashboard-title">
            {currentGreeting()}, {name}.
          </h1>
          <p className="dashboard-sub">Here is what is stored across your workspace.</p>
          <p className="dashboard-note">
            Every number below is counted from records in the database. A failed read shows
            a dash, never an invented figure.
          </p>
          <p className="dashboard-note">
            New here?{' '}
            <button className="inline-link" onClick={startTour} type="button">
              Replay the tour
            </button>
            .
          </p>
        </div>

        <div className="core-card">
          <div className="core-card-head">
            <span className="core-card-label">
              <span className="dot dot-live" />
              Nexus core
            </span>
            <span>Concept visual</span>
          </div>
          <div className="core-card-stage">
            <Suspense fallback={<CoreOrb />}>
              <HoloCore />
            </Suspense>
          </div>
          <div className="core-card-foot">
            <span>Foundation mode</span>
            <span>Not telemetry</span>
          </div>
        </div>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Call overview" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Calls today</p>
          <p className="stat-value">{summary ? summary.calls_today : '—'}</p>
          <p className="stat-foot">
            {summary ? `${summary.total_calls} recorded in total` : 'Reading records'}
          </p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Follow-ups due</p>
          <p className="stat-value">{summary ? summary.follow_ups_due : '—'}</p>
          <p className="stat-foot">Date reached or passed</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Interested</p>
          <p className="stat-value">{summary ? summary.interested : '—'}</p>
          <p className="stat-foot">
            {summary ? `of ${summary.total_businesses} businesses` : 'Reading records'}
          </p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Total calls</p>
          <p className="stat-value">{summary ? summary.total_calls : '—'}</p>
          <p className="stat-foot">Stored call records</p>
        </article>
      </section>

      <Reveal>
        <Suspense fallback={<p className="empty-state">Loading chart…</p>}>
          <ChartPanel
            data={monthlyActivity}
            description="Counted from stored chats, team messages and reminders in the last 30 days. No sample data."
            emptyMessage={
              loadError
                ? 'The stored activity could not be read.'
                : monthlyBoard
                  ? 'No activity is stored for the last 30 days yet.'
                  : 'Reading stored activity…'
            }
            series={[
              { key: 'value', label: 'Count', color: 'var(--chart-line-primary)' },
            ]}
            title="Activity, last 30 days"
            valueHeading="Action"
          />
        </Suspense>
      </Reveal>

      <div className="dash-grid">
        <section className="panel" aria-labelledby="recent-calls">
          <div className="panel-head">
            <h2 className="panel-title" id="recent-calls">
              Recent calls
            </h2>
            <span className="panel-tag">Stored records</span>
          </div>
          {recentCalls.length === 0 ? (
            <p className="empty-state">
              No calls are recorded yet.{' '}
              <Link className="inline-link" to="/calls">
                Add a business and log a call.
              </Link>
            </p>
          ) : (
            <table className="data-table">
              <caption className="visually-hidden">The latest stored calls</caption>
              <thead>
                <tr>
                  <th scope="col">Business</th>
                  <th scope="col">Caller</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">When</th>
                </tr>
              </thead>
              <tbody>
                {recentCalls.map((call) => (
                  <tr key={call.id}>
                    <th scope="row">{call.business_name}</th>
                    <td>{call.caller}</td>
                    <td>{OUTCOME_LABELS[call.outcome] ?? call.outcome}</td>
                    <td>{when(call.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="panel" aria-labelledby="team-activity">
          <div className="panel-head">
            <h2 className="panel-title" id="team-activity">
              Team activity
            </h2>
            <span className="panel-tag">{board?.window_label ?? 'Reading'}</span>
          </div>
          {topRows.length === 0 ? (
            <p className="empty-state">
              No activity is stored for this week. Chat, send a thread message or set a
              reminder, then check the leaderboard.
            </p>
          ) : (
            <div className="leader-list">
              {topRows.map((row, index) => (
                <div className="leader-row" key={row.user_id}>
                  <span>{index + 1}</span>
                  <span>{row.display_name}</span>
                  <span>{row.total}</span>
                </div>
              ))}
            </div>
          )}
          <p className="panel-note">
            <Link className="inline-link" to="/leaderboard">
              Open the leaderboard
            </Link>{' '}
            for every account and every period.
          </p>
        </section>
      </div>

      <div className="dash-grid">
        <section className="panel" aria-labelledby="your-workspace" data-tour="reminders">
          <div className="panel-head">
            <h2 className="panel-title" id="your-workspace">
              Your workspace
            </h2>
            <span className="panel-tag">Counted now</span>
          </div>
          <ul className="plain-list">
            <li>
              <strong>{conversations.length}</strong>{' '}
              {conversations.length === 1 ? 'Nexus chat' : 'Nexus chats'}
            </li>
            <li>
              <strong>{reminders.length}</strong> pending{' '}
              {reminders.length === 1 ? 'reminder' : 'reminders'}
            </li>
            <li>
              <strong>{memories.length}</strong> saved{' '}
              {memories.length === 1 ? 'memory' : 'memories'}
            </li>
            <li>
              <strong>{summary?.total_businesses ?? '—'}</strong> recorded{' '}
              {summary?.total_businesses === 1 ? 'business' : 'businesses'}
            </li>
          </ul>
          <p className="panel-note">
            Open the Nexus panel for a chat, a reminder or a saved fact.
          </p>
        </section>

        <section className="panel" aria-labelledby="live-pages">
          <div className="panel-head">
            <h2 className="panel-title" id="live-pages">
              Pages that work now
            </h2>
            <span className="panel-tag">{livePages.length} pages</span>
          </div>
          <ul className="plain-list">
            {livePages
              .filter((page) => page.path !== '/')
              .slice(0, 4)
              .map((page) => (
                <li key={page.path}>
                  <Link className="inline-link" to={page.path}>
                    {page.label}
                  </Link>
                  : {page.description}
                </li>
              ))}
          </ul>
          <p className="panel-note">
            Help lists the known limits. Settings holds the account name and the owner
            view.
          </p>
        </section>
      </div>

      <section aria-label="Nexus status" className="nexus-strip">
        <span aria-hidden="true" className="nexus-strip-orb" />
        <p>
          <span className="nexus-strip-label">Nexus</span>
          <span>{model.detail}</span>
        </p>
        <button className="button button-primary nexus-strip-action" onClick={openNexus} type="button">
          Open assistant
        </button>
      </section>

      <section aria-labelledby="modules-heading" className="roles">
        <div className="roles-intro">
          <p className="eyebrow">Full workspace</p>
          <h2 className="section-title" id="modules-heading">
            Every page is live
          </h2>
          <p className="roles-lede">
            Each destination on the rail opens a page with stored data or real system
            status. There are no empty shells.
          </p>
        </div>

        <div className="role-list">
          {livePages
            .filter((page) => page.path !== '/')
            .map((page, index) => (
              <Link className="role-row" key={page.path} to={page.path}>
                <span className="role-index">{String(index + 1).padStart(2, '0')}</span>
                <span aria-hidden="true" className="role-icon">
                  <Icon name={page.icon} size={18} />
                </span>
                <span className="role-body">
                  <span className="role-title">{page.label}</span>
                  <span className="role-desc">{page.description}</span>
                </span>
                <span className="role-state">Live</span>
                <span aria-hidden="true" className="role-arrow">
                  <Icon name="arrow-right" size={16} />
                </span>
              </Link>
            ))}
        </div>
      </section>
    </div>
  )
}

export default OverviewPage
