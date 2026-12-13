import { lazy, Suspense } from 'react'
import { Link } from 'react-router-dom'
import { useDisplayName } from '../lib/auth'
import { describeModel, useModelStatus } from '../lib/useModelStatus'
import CoreOrb from '../components/CoreOrb'
import { sections } from './SectionPage'
import { modules } from './modules'

// Three.js stays in its own chunk; the CSS orb covers first paint.
const HoloCore = lazy(() => import('../components/HoloCore'))

const statCards = [
  { label: 'Businesses', foot: 'No data source' },
  { label: 'Called', foot: 'No data source' },
  { label: 'Interested', foot: 'No data source' },
  { label: 'Sold', foot: 'No data source' },
]

const pipelineRows = [
  ['Found', 'Assigned', 'Called', 'Follow-up'],
  ['Interested', 'Sold', 'Payment', 'Deployed'],
]

function currentGreeting(): string {
  const hour = new Date().getHours()
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

function openNexus() {
  window.dispatchEvent(new Event('nexus:toggle'))
}

function OverviewPage() {
  const { status, failed } = useModelStatus()
  const model = describeModel(status, failed)
  const name = useDisplayName()
  return (
    <div className="dashboard">
      <header className="dashboard-head">
        <div className="dashboard-intro">
          <p className="eyebrow">Home</p>
          <h1 className="dashboard-title">{currentGreeting()}, {name}.</h1>
          <p className="dashboard-sub">Here's what's happening across your business.</p>
          <p className="dashboard-note">
            No business data source is connected, so every figure below is blank rather than
            invented.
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

      <section aria-label="Business overview" className="stat-row">
        {statCards.map((card) => (
          <article className="stat-card" key={card.label}>
            <p className="stat-label">{card.label}</p>
            <p className="stat-value">—</p>
            <p className="stat-foot">{card.foot}</p>
          </article>
        ))}
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2 className="panel-title">Business pipeline</h2>
          <span className="panel-tag">Not implemented</span>
        </div>
        <div className="pipeline-rows">
          {pipelineRows.map((row) => (
            <div className="pipeline-track" key={row[0]}>
              {row.map((stage) => (
                <div className="pipeline-stage" key={stage}>
                  <span>{stage}</span>
                  <strong>—</strong>
                </div>
              ))}
            </div>
          ))}
        </div>
      </section>

      <div className="dash-grid">
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Revenue overview</h2>
            <span className="panel-tag">Not connected</span>
          </div>
          <div className="revenue-row">
            <span>Revenue</span>
            <span>CAD $—</span>
          </div>
          <div className="revenue-row">
            <span>Pending</span>
            <span>CAD $—</span>
          </div>
          <div className="revenue-row">
            <span>Maintenance</span>
            <span>$—</span>
          </div>
          <div className="chart-placeholder">No revenue data</div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Team leaderboard</h2>
            <span className="panel-tag">Not implemented</span>
          </div>
          <div className="leader-head">
            <span>#</span>
            <span>Member</span>
            <span>Sales</span>
          </div>
          {[1, 2, 3].map((rank) => (
            <div className="leader-row" key={rank}>
              <span>{rank}</span>
              <span>—</span>
              <span>—</span>
            </div>
          ))}
          <p className="panel-note">Team accounts and recorded performance are not implemented.</p>
        </section>
      </div>

      <div className="dash-grid">
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Recent activity</h2>
          </div>
          <p className="empty-state">
            No business activity has been recorded. Conversation storage and durable memory are
            working; business records are not connected.
          </p>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Active website projects</h2>
          </div>
          <p className="empty-state">No website projects. Builder is not implemented.</p>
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
            Every module, in one place
          </h2>
          <p className="roles-lede">
            Each destination on the rail has a page now. None has a data source, so every figure
            stays blank until records exist.
          </p>
        </div>

        <div className="role-list">
          {modules.map((module, index) => (
            <Link className="role-row" key={module.path} to={module.path}>
              <span className="role-index">{String(index + 1).padStart(2, '0')}</span>
              <span aria-hidden="true" className="role-icon">
                {module.icon}
              </span>
              <span className="role-body">
                <span className="role-title">{module.title}</span>
                <span className="role-desc">{module.purpose}</span>
              </span>
              <span className="role-state">{module.live ? 'Live' : 'No data'}</span>
              <span aria-hidden="true" className="role-arrow">
                →
              </span>
            </Link>
          ))}
        </div>
      </section>

      <section aria-labelledby="capabilities-heading" className="roles" id="capabilities">
        <div className="roles-intro">
          <p className="eyebrow">Built with intention</p>
          <h2 className="section-title" id="capabilities-heading">
            A dependable core, first
          </h2>
          <p className="roles-lede">
            Nexus coordinates four specialized roles. Their interfaces exist so the shape of the
            system is visible; their workflows are not switched on yet.
          </p>
          <p className="roles-note">Capabilities shown are planned, not yet available</p>
        </div>

        <div className="role-list">
          {sections.map((section, index) => (
            <Link className="role-row" key={section.path} to={section.path}>
              <span className="role-index">0{index + 1}</span>
              <span aria-hidden="true" className="role-icon">
                {section.icon}
              </span>
              <span className="role-body">
                <span className="role-title">{section.cardTitle}</span>
                <span className="role-desc">{section.cardDescription}</span>
              </span>
              <span className="role-state">Planned</span>
              <span aria-hidden="true" className="role-arrow">
                →
              </span>
            </Link>
          ))}
        </div>
      </section>
    </div>
  )
}

export default OverviewPage
