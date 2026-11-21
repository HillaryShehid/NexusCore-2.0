import { NavLink, Outlet, useLocation, useRoutes, type RouteObject } from 'react-router-dom'
import NexusPanel from './components/NexusPanel'
import NotFoundPage from './pages/NotFoundPage'
import OverviewPage from './pages/OverviewPage'
import SectionPage, { sections } from './pages/SectionPage'

const navigation = [
  { label: 'Overview', path: '/', icon: '◈', index: '01' },
  ...sections.map(({ label, path, icon }, position) => ({
    label,
    path,
    icon,
    index: `0${position + 2}`,
  })),
]

const plannedGroups = [
  {
    label: 'Operations',
    items: [
      { icon: '☎', label: 'Calls' },
      { icon: '◎', label: 'Finder Queue' },
      { icon: '♧', label: 'Partners' },
      { icon: '▣', label: 'Websites' },
      { icon: '$', label: 'Payments' },
      { icon: '♙', label: 'Team' },
      { icon: '★', label: 'Leaderboard' },
    ],
  },
  {
    label: 'Communication',
    items: [
      { icon: '✉', label: 'Messages' },
      { icon: '▤', label: 'Team Chat' },
    ],
  },
  {
    label: 'System',
    items: [
      { icon: '⚙', label: 'Settings' },
      { icon: '?', label: 'Help' },
    ],
  },
]

function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <NavLink
      aria-label="NexusCore overview"
      className={`brand ${compact ? 'brand-compact' : ''}`}
      end
      to="/"
    >
      <span aria-hidden="true" className="brand-mark">
        <span />
      </span>
      <span className="brand-text">
        <span className="brand-name">NEXUSCORE</span>
        {!compact && <span className="brand-sub">OPERATING ENVIRONMENT</span>}
      </span>
    </NavLink>
  )
}

function WorkspaceNavigation({ mobile = false }: { mobile?: boolean }) {
  return (
    <nav
      aria-label={mobile ? 'Mobile navigation' : 'Primary navigation'}
      className={mobile ? 'mobile-navigation' : 'rail-navigation'}
    >
      {navigation.map((item) => (
        <NavLink
          aria-label={item.label}
          className={({ isActive }) =>
            `nav-item ${isActive ? 'nav-item-active' : ''} ${mobile ? 'mobile-nav-item' : ''}`
          }
          end={item.path === '/'}
          key={item.path}
          to={item.path}
        >
          <span aria-hidden="true" className="nav-index">
            {item.index}
          </span>
          <span aria-hidden="true" className="nav-icon">
            {item.icon}
          </span>
          <span className="nav-label">{item.label}</span>
          {item.path !== '/' && (
            <span aria-hidden="true" className="nav-tag">
              PLANNED
            </span>
          )}
        </NavLink>
      ))}
      {/* The rail holds the Nexus control on desktop; below 1024px the rail is
          gone, so the same control sits in this bar instead of floating over
          the dashboard cards. */}
      {mobile && (
        <button
          aria-label="Open Nexus assistant"
          className="nav-item mobile-nav-item mobile-nav-nexus"
          onClick={() => window.dispatchEvent(new Event('nexus:toggle'))}
          type="button"
        >
          <span aria-hidden="true" className="nav-icon">
            ◉
          </span>
          <span className="nav-label">Nexus</span>
        </button>
      )}
    </nav>
  )
}

function NexusButton() {
  return (
    <button
      className="nav-item nav-item-button"
      onClick={() => window.dispatchEvent(new Event('nexus:toggle'))}
      type="button"
    >
      <span aria-hidden="true" className="nav-icon">
        ◉
      </span>
      <span className="nav-label">Nexus</span>
      <span className="nav-plan">Assistant</span>
    </button>
  )
}

function PlannedRail() {
  return (
    <>
      {plannedGroups.slice(0, 2).map((group) => (
        <div className="rail-group" key={group.label}>
          <p className="rail-label rail-label-gap">{group.label}</p>
          {group.items.map((item) => (
            <span aria-disabled="true" className="nav-item nav-item-planned" key={item.label}>
              <span aria-hidden="true" className="nav-icon">
                {item.icon}
              </span>
              <span className="nav-label">{item.label}</span>
              <span className="nav-plan">PLANNED</span>
            </span>
          ))}
        </div>
      ))}

      <div className="rail-group">
        <p className="rail-label rail-label-gap">Intelligence</p>
        <NexusButton />
      </div>

      <div className="rail-group">
        <p className="rail-label rail-label-gap">System</p>
        {plannedGroups[2].items.map((item) => (
          <span aria-disabled="true" className="nav-item nav-item-planned" key={item.label}>
            <span aria-hidden="true" className="nav-icon">
              {item.icon}
            </span>
            <span className="nav-label">{item.label}</span>
            <span className="nav-plan">PLANNED</span>
          </span>
        ))}
      </div>
    </>
  )
}

function AppLayout() {
  const { pathname } = useLocation()
  const currentPage = navigation.find((item) => item.path === pathname)?.label ?? 'Not found'

  return (
    <div className="app-shell">
      <div className="app-frame">
        <aside className="system-rail">
          <div className="rail-head">
            <Logo />
          </div>

          <div className="rail-body">
            <p className="rail-label">Workspace</p>
            <WorkspaceNavigation />
            <PlannedRail />
          </div>

          <div className="rail-foot">
            <p>BUILD 0.1 · LOCAL</p>
            <p>GATEWAY NOT CONNECTED</p>
          </div>
        </aside>

        <main className="app-main">
          <header className="command-bar">
            <div className="command-brand">
              <Logo compact />
            </div>
            <div className="breadcrumb">
              <span className="breadcrumb-root">NEXUSCORE</span>
              <span aria-hidden="true" className="breadcrumb-divider">
                /
              </span>
              <span className="breadcrumb-current">{currentPage}</span>
            </div>
            <div className="command-actions">
              <span className="status-chip">
                <span className="dot dot-idle" />
                Gateway not connected
              </span>
              <span className="status-chip status-chip-quiet">Foundation 01</span>
              <div aria-label="NexusCore workspace" className="avatar">
                N
              </div>
            </div>
          </header>

          <WorkspaceNavigation mobile />

          <div className="page-frame">
            <Outlet />
            <footer className="site-footer">
              <span>NEXUSCORE 2.0</span>
              <span>One intelligence. Many specialized roles.</span>
              <span>Local development foundation</span>
            </footer>
          </div>
        </main>
      </div>

      <NexusPanel />
    </div>
  )
}

export const appRoutes: RouteObject[] = [
  {
    element: <AppLayout />,
    children: [
      { index: true, element: <OverviewPage /> },
      ...sections.map((section) => ({
        path: section.path.slice(1),
        element: <SectionPage section={section} />,
      })),
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

export default function App() {
  return useRoutes(appRoutes)
}
