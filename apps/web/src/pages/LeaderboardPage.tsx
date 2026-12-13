import { useState } from 'react'

const periods = ['Daily', 'Weekly', 'Monthly', 'All time'] as const
type Period = (typeof periods)[number]

const team = ['Hilal', 'Hamza', 'Talha', 'Zachariah', 'Mustafa']

const columns = ['Rank', 'Member', 'Calls', 'Leads', 'Sales', 'Revenue', 'Score']

/**
 * The leaderboard reads recorded activity only. No activity exists yet, so the
 * table is real in shape and empty in content: every score is a dash.
 */
function LeaderboardPage() {
  const [period, setPeriod] = useState<Period>('All time')

  return (
    <section aria-labelledby="leaderboard-title" className="section-page">
      <header className="section-hero">
        <span aria-hidden="true" className="section-watermark">
          ★
        </span>
        <p className="eyebrow">Operations</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="leaderboard-title">
            Leaderboard
          </h1>
          <span className="status-pill">Owner view · no records</span>
        </div>
        <p className="section-lede">
          Team performance across the whole business. Every score is calculated from recorded
          activity, so this table stays blank until that activity exists.
        </p>
      </header>

      <div className="period-bar" role="group" aria-label="Leaderboard period">
        {periods.map((option) => (
          <button
            aria-pressed={period === option}
            className={`period-button ${period === option ? 'period-button-active' : ''}`}
            key={option}
            onClick={() => setPeriod(option)}
            type="button"
          >
            {option}
          </button>
        ))}
      </div>

      <section aria-label="Team totals" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Total calls</p>
          <p className="stat-value">—</p>
          <p className="stat-foot">{period} · no data source</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Total sales</p>
          <p className="stat-value">—</p>
          <p className="stat-foot">{period} · no data source</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Total revenue</p>
          <p className="stat-value">—</p>
          <p className="stat-foot">{period} · no data source</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Top performer</p>
          <p className="stat-value">—</p>
          <p className="stat-foot">{period} · not ranked</p>
        </article>
      </section>

      <section className="panel" aria-labelledby="team-performance">
        <div className="panel-head">
          <h2 className="panel-title" id="team-performance">
            Team performance
          </h2>
          <span className="panel-tag">Not implemented</span>
        </div>
        <table className="data-table data-table-leaderboard">
          <caption className="visually-hidden">
            Team performance for {period.toLowerCase()}. No activity has been recorded.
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
            {team.map((member, index) => (
              <tr key={member}>
                <td>{index + 1}</td>
                <th scope="row">{member}</th>
                <td>—</td>
                <td>—</td>
                <td>—</td>
                <td>—</td>
                <td>—</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="panel-note">
          Scores come from recorded calls, leads, sales and revenue. No activity has been recorded
          yet, so no one is ranked.
        </p>
      </section>

      <div className="dash-grid">
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Contribution breakdown</h2>
          </div>
          <ul className="plain-list">
            <li>Calls completed and conversations held</li>
            <li>Leads discovered and follow-ups completed</li>
            <li>Sales closed and revenue generated</li>
            <li>Websites completed for customers</li>
          </ul>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Privacy</h2>
          </div>
          <p className="empty-state">
            This owner view shows the whole team. Members will only see their own statistics once
            accounts and permissions exist.
          </p>
        </section>
      </div>
    </section>
  )
}

export default LeaderboardPage
