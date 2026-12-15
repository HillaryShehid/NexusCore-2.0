import { lazy, Suspense, useEffect, useState } from 'react'
import {
  ApiError,
  getLeaderboard,
  type LeaderboardData,
  type LeaderboardPeriod,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { leaderboardPage } from './destinations'
import Reveal from '../components/Reveal'

const ChartPanel = lazy(() => import('../components/charts/ChartPanel'))

const periods: { id: LeaderboardPeriod; label: string }[] = [
  { id: 'daily', label: 'Daily' },
  { id: 'weekly', label: 'Weekly' },
  { id: 'monthly', label: 'Monthly' },
  { id: 'all', label: 'All time' },
]

const columns = [
  'Rank',
  'Member',
  'Chat messages',
  'Team messages',
  'Chats',
  'Reminders',
  'Total',
]

function LeaderboardPage() {
  const [period, setPeriod] = useState<LeaderboardPeriod>('all')
  const [data, setData] = useState<LeaderboardData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    // Do not show the previous period under the new selection.
    setData(null)
    void (async () => {
      try {
        const next = await getLeaderboard(period)
        if (!cancelled) {
          setData(next)
          setError(null)
        }
      } catch (cause) {
        if (!cancelled) {
          setData(null)
          setError(
            cause instanceof ApiError
              ? cause.message
              : 'Could not read the leaderboard.',
          )
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [period])

  const totals = data?.totals
  const activeAccounts = data?.rows.filter((row) => row.total > 0).length ?? 0
  const chartRows =
    data?.rows
      .filter((row) => row.total > 0)
      .slice(0, 8)
      .map((row, index) => {
        const shortName =
          row.display_name.length > 10
            ? `${row.display_name.slice(0, 9)}…`
            : row.display_name
        return {
          // A zero-width suffix keeps two accounts with the same short name
          // as separate bars. The table still shows the full name.
          label: `${shortName}${'\u200B'.repeat(index)}`,
          tableLabel: row.display_name,
          value: row.total,
        }
      }) ?? []
  const windowText = !data
    ? 'Loading'
    : data.window_start
      ? `${data.window_label} · ${data.window_start} to ${data.window_end}`
      : `${data.window_label} · through ${data.window_end}`

  return (
    <section aria-labelledby="leaderboard-title" className="section-page">
      <header className="section-hero" data-tour="leaderboard">
        <PageHeaderIcon page={leaderboardPage} />
        <p className="eyebrow">Operations</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="leaderboard-title">
            Leaderboard
          </h1>
          <span className="status-pill">Live · stored activity only</span>
        </div>
        <p className="section-lede">
          Every number is counted from records in the database. The total is the sum of
          the four columns, with no separate score and no sample data.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}

      <div className="period-bar" role="group" aria-label="Leaderboard period">
        {periods.map((option) => (
          <button
            aria-pressed={period === option.id}
            className={`period-button ${period === option.id ? 'period-button-active' : ''}`}
            key={option.id}
            onClick={() => setPeriod(option.id)}
            type="button"
          >
            {option.label}
          </button>
        ))}
      </div>

      <p className="panel-note leaderboard-window">{windowText}</p>

      <section aria-label="Team totals" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Total activity</p>
          <p className="stat-value">{totals ? totals.total : '—'}</p>
          <p className="stat-foot">Sum of all four columns</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Chat messages</p>
          <p className="stat-value">{totals ? totals.chat_messages : '—'}</p>
          <p className="stat-foot">Messages sent to Nexus</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Team messages</p>
          <p className="stat-value">{totals ? totals.team_messages : '—'}</p>
          <p className="stat-foot">Messages and Team Chat</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Active accounts</p>
          <p className="stat-value">{data ? activeAccounts : '—'}</p>
          <p className="stat-foot">At least one action</p>
        </article>
      </section>

      <Reveal>
        <Suspense fallback={<p className="empty-state">Loading chart…</p>}>
          <ChartPanel
            data={chartRows}
            description={`Top accounts by total activity for ${data?.window_label.toLowerCase() ?? 'this period'}. Counted from stored records.`}
            emptyMessage={
              error
                ? 'The leaderboard could not be read.'
                : loading
                  ? 'Reading stored activity…'
                  : 'No activity is stored for this period yet.'
            }
            series={[
              {
                key: 'value',
                label: 'Total activity',
                color: 'var(--chart-line-primary)',
              },
            ]}
            title="Activity by account"
            valueHeading="Account"
          />
        </Suspense>
      </Reveal>

      <section className="panel" aria-labelledby="team-performance">
        <div className="panel-head">
          <h2 className="panel-title" id="team-performance">
            Team performance
          </h2>
          <span className="panel-tag">
            {data ? `${data.rows.length} accounts` : 'Loading'}
          </span>
        </div>
        {loading && !data ? (
          <p className="empty-state">Loading leaderboard…</p>
        ) : data && data.rows.length === 0 ? (
          <p className="empty-state">
            No accounts exist yet, so there is nothing to count.
          </p>
        ) : (
          <div className="leaderboard-table-scroll">
            <table className="data-table data-table-leaderboard">
              <caption className="visually-hidden">
                Team activity for {data?.window_label.toLowerCase()}. Every number is
                counted from stored records.
              </caption>
              <thead>
                <tr>
                  {columns.map((column) => (
                    <th key={column} scope="col">
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data?.rows.map((row, index) => (
                  <tr key={row.user_id}>
                    <td>{index + 1}</td>
                    <th scope="row">{row.display_name}</th>
                    <td>{row.chat_messages}</td>
                    <td>{row.team_messages}</td>
                    <td>{row.chats}</td>
                    <td>{row.reminders}</td>
                    <td>{row.total}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="panel-note leaderboard-scroll-note">
          Swipe the table sideways to see every count.
        </p>
        <p className="panel-note">
          Ranked by total activity. A tie is ordered by account name. Accounts with no
          activity stay at zero, not hidden.
        </p>
      </section>

      <div className="dash-grid">
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">What each number counts</h2>
          </div>
          <ul className="plain-list">
            <li>
              <strong>Chat messages</strong>: messages you sent to Nexus.
            </li>
            <li>
              <strong>Team messages</strong>: messages you posted in Messages or Team
              Chat.
            </li>
            <li>
              <strong>Chats</strong>: Nexus conversations you started.
            </li>
            <li>
              <strong>Reminders</strong>: reminders you created.
            </li>
            <li>
              <strong>Total</strong>: the sum of the four columns. No weights.
            </li>
          </ul>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Window</h2>
            <span className="panel-tag">{data?.window_label ?? 'Loading'}</span>
          </div>
          <p className="empty-state">
            Daily is today. Weekly is the last 7 days. Monthly is the last 30 days.
            All time has no start. The window uses your browser’s time zone, and the
            dates above show the exact range.
          </p>
          <p className="panel-note">
            This page shows counts only. It never shows the text of a chat, message or
            reminder.
          </p>
        </section>
      </div>
    </section>
  )
}

export default LeaderboardPage
