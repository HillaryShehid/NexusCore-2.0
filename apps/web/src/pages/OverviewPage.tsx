import { lazy, Suspense } from 'react'
import { Link } from 'react-router-dom'
import CoreOrb from '../components/CoreOrb'
import { sections } from './SectionPage'

// Three.js is ~230 kB gzipped, so the core is split out and loaded after the
// page paints. The CSS orb covers the gap.
const HoloCore = lazy(() => import('../components/HoloCore'))

const capabilities = sections.filter((section) => section.cardTitle)

const reality = [
  {
    label: 'Working now',
    tone: 'live',
    items: [
      'Workspace routes and navigation',
      'Conversation storage in SQLite',
      'Durable memory with a review list',
      'Lead research API over OpenStreetMap',
    ],
  },
  {
    label: 'Not connected',
    tone: 'idle',
    items: [
      'OmniRoute or any model provider',
      'Voice and wake phrase',
      'Business and builder workflows',
      'Team accounts and permissions',
    ],
  },
  {
    label: 'Built on',
    tone: 'neutral',
    items: ['React 19 + TypeScript + Vite', 'FastAPI + SQLite', 'Tailwind CSS', 'Vitest + Pytest'],
  },
]

function OverviewPage() {
  return (
    <>
      <section className="core-hero">
        <div aria-hidden="true" className="core-hero-grid" />
        <div className="core-hero-main">
          <div className="hero-copy">
            <p className="eyebrow">
              <span className="eyebrow-dot" />
              Nexus core · concept visual
            </p>
            <h1 className="hero-title">
              One intelligence.
              <br />
              <span className="text-gradient">Many possibilities.</span>
            </h1>
            <p className="hero-lede">
              NexusCore is being built as a private command environment: one coordinating
              intelligence, specialized roles, and a dependable foundation before any workflow is
              switched on.
            </p>
            <div className="hero-actions">
              <a className="button button-primary" href="#capabilities">
                Explore the workspace
                <span aria-hidden="true">↓</span>
              </a>
              <span className="button button-quiet">
                <span className="dot dot-planned" />
                Phase 1 · Foundation
              </span>
            </div>
            <p className="hero-note">No model provider connected</p>
          </div>

          <div className="hero-visual">
            <div className="core-stage">
              <div aria-hidden="true" className="core-stage-grid" />
              <div aria-hidden="true" className="core-stage-reticle" />
              <Suspense fallback={<CoreOrb />}>
                <HoloCore />
              </Suspense>
              <div aria-hidden="true" className="core-hud">
                <span className="hud-corner hud-corner-tl" />
                <span className="hud-corner hud-corner-tr" />
                <span className="hud-corner hud-corner-bl" />
                <span className="hud-corner hud-corner-br" />
                <span className="hud hud-tl">Nexus core</span>
                <span className="hud hud-tr">Concept visual</span>
                <span className="hud hud-bl">Not live data</span>
                <span className="hud hud-br">Illustration</span>
              </div>
            </div>
          </div>
        </div>

        <div className="hero-strip">
          <div>
            <span className="strip-label">Environment</span>
            <span className="strip-value">Local foundation</span>
          </div>
          <div>
            <span className="strip-label">Model gateway</span>
            <span className="strip-value">Not configured</span>
          </div>
          <div>
            <span className="strip-label">Data</span>
            <span className="strip-value">SQLite · local</span>
          </div>
          <div>
            <span className="strip-label">Core visual</span>
            <span className="strip-value">Illustration, not telemetry</span>
          </div>
        </div>
      </section>

      <section aria-labelledby="reality-heading" className="reality">
        <div className="section-head">
          <div>
            <p className="eyebrow">Current implementation reality</p>
            <h2 className="section-title" id="reality-heading">
              What is real, what is next
            </h2>
          </div>
          <p className="section-note">Reported from the repository, not simulated activity.</p>
        </div>
        <div className="reality-grid">
          {reality.map((group) => (
            <article className={`reality-card reality-${group.tone}`} key={group.label}>
              <div className="reality-head">
                <span className={`dot dot-${group.tone}`} />
                <h3>{group.label}</h3>
              </div>
              <ul>
                {group.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </article>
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
          {capabilities.map((capability, index) => (
            <Link className="role-row" key={capability.path} to={capability.path}>
              <span className="role-index">0{index + 1}</span>
              <span aria-hidden="true" className="role-icon">
                {capability.icon}
              </span>
              <span className="role-body">
                <span className="role-title">{capability.cardTitle}</span>
                <span className="role-desc">{capability.cardDescription}</span>
              </span>
              <span className="role-state">Planned</span>
              <span aria-hidden="true" className="role-arrow">
                →
              </span>
            </Link>
          ))}
        </div>
      </section>
    </>
  )
}

export default OverviewPage
