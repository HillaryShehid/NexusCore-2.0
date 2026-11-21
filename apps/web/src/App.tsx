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
    </nav>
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
          </div>

          <div className="rail-presence">
            <div aria-hidden="true" className="presence-orb">
              <span />
              <span />
              <span />
              <span />
            </div>
            <div className="presence-copy">
              <p className="presence-title">Nexus</p>
              <p className="presence-state">Presence · foundation</p>
            </div>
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
