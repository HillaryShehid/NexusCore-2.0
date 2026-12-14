import { NavLink, Outlet, useLocation, useRoutes, type RouteObject } from 'react-router-dom'
import NexusPanel from './components/NexusPanel'
import { useAuth, AuthGate } from './lib/auth'
import { describeModel, useModelStatus } from './lib/useModelStatus'
import CallsPage from './pages/CallsPage'
import HelpPage from './pages/HelpPage'
import LeaderboardPage from './pages/LeaderboardPage'
import NotFoundPage from './pages/NotFoundPage'
import OverviewPage from './pages/OverviewPage'
import RouterPage from './pages/RouterPage'
import SettingsPage from './pages/SettingsPage'
import ThreadsPage from './pages/ThreadsPage'
import { livePages, railGroups, workspacePages, type PageDef } from './pages/destinations'

function pageIndex(path: string): string {
  const position = livePages.findIndex((page) => page.path === path)
  return String(position + 1).padStart(2, '0')
}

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
  const items = mobile ? livePages : workspacePages
  return (
    <nav
      aria-label={mobile ? 'Mobile navigation' : 'Primary navigation'}
      className={mobile ? 'mobile-navigation' : 'rail-navigation'}
    >
      {items.map((item) => (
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
            {pageIndex(item.path)}
          </span>
          <span aria-hidden="true" className="nav-icon">
            {item.icon}
          </span>
          <span className="nav-label">{item.label}</span>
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

function RailGroup({ label, items }: { label: string; items: PageDef[] }) {
  return (
    <div className="rail-group">
      <p className="rail-label rail-label-gap">{label}</p>
      {items.map((item) => (
        <NavLink
          aria-label={item.label}
          className={({ isActive }) => `nav-item ${isActive ? 'nav-item-active' : ''}`}
          key={item.path}
          to={item.path}
        >
          <span aria-hidden="true" className="nav-icon">
            {item.icon}
          </span>
          <span className="nav-label">{item.label}</span>
        </NavLink>
      ))}
    </div>
  )
}

function ModuleRail() {
  return (
    <>
      {railGroups.map((group) =>
        group.label === 'Intelligence' ? (
          <div className="rail-group" key={group.label}>
            <p className="rail-label rail-label-gap">Intelligence</p>
            <NexusButton />
          </div>
        ) : (
          <RailGroup items={group.items} key={group.label} label={group.label} />
        ),
      )}
    </>
  )
}

function AppLayout() {
  const { pathname } = useLocation()
  const { status, failed } = useModelStatus()
  const { session, signOut } = useAuth()
  const model = describeModel(status, failed)
  const currentPage = livePages.find((item) => item.path === pathname)?.label ?? 'Not found'
  const initial = session.user?.display_name?.trim().charAt(0).toUpperCase() || 'N'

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
            <ModuleRail />
          </div>

          <div className="rail-foot">
            <p>BUILD 0.1 · {session.auth_required ? 'HOSTED' : 'LOCAL'}</p>
            <p>{model.label.toUpperCase()}</p>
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
                <span className={`dot ${model.live ? 'dot-live' : 'dot-idle'}`} />
                {model.label}
              </span>
              <span className="status-chip status-chip-quiet">Foundation 01</span>
              {session.auth_required && session.user && (
                <button
                  className="signout-button"
                  onClick={() => void signOut()}
                  title={`Signed in as ${session.user.display_name}${
                    session.user.email ? ` (${session.user.email})` : ''
                  }`}
                  type="button"
                >
                  Sign out
                </button>
              )}
              <div
                aria-label={`NexusCore workspace: ${session.user?.display_name ?? 'local owner'}`}
                className="avatar"
                title={
                  session.user
                    ? `${session.user.display_name}${session.user.email ? ` · ${session.user.email}` : ''}`
                    : 'Local owner'
                }
              >
                {initial}
              </div>
            </div>
          </header>

          <WorkspaceNavigation mobile />

          <div className="page-frame">
            <Outlet />
            <footer className="site-footer">
              <span>NEXUSCORE 2.0</span>
              <span>One intelligence. Many specialized roles.</span>
              <span>{session.auth_required ? 'Private account workspace' : 'Local development foundation'}</span>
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
    element: (
      <AuthGate>
        <AppLayout />
      </AuthGate>
    ),
    children: [
      { index: true, element: <OverviewPage /> },
      { path: 'router', element: <RouterPage /> },
      { path: 'calls', element: <CallsPage /> },
      { path: 'messages', element: <ThreadsPage kind="direct" /> },
      { path: 'team-chat', element: <ThreadsPage kind="shared" /> },
      { path: 'leaderboard', element: <LeaderboardPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: 'help', element: <HelpPage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

export default function App() {
  return useRoutes(appRoutes)
}
