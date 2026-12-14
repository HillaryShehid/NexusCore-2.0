import { NavLink, Outlet, useLocation, useRoutes, type RouteObject } from 'react-router-dom'
import NexusPanel from './components/NexusPanel'
import { AuthGate, useAuth } from './lib/auth'
import { describeModel, useModelStatus } from './lib/useModelStatus'
import CallsPage from './pages/CallsPage'
import LeaderboardPage from './pages/LeaderboardPage'
import ModulePage from './pages/ModulePage'
import NotFoundPage from './pages/NotFoundPage'
import OverviewPage from './pages/OverviewPage'
import RouterPage from './pages/RouterPage'
import SectionPage, { sections } from './pages/SectionPage'
import ThreadsPage from './pages/ThreadsPage'
import { moduleGroups, modules } from './pages/modules'

type NavigationItem = {
  label: string
  path: string
  icon: string
  index?: string
  ready?: boolean
}

/** The six primary destinations. Phones show only these plus Nexus. */
const navigation: NavigationItem[] = [
  { label: 'Overview', path: '/', icon: '◈', index: '01' },
  ...sections.map(({ label, path, icon }, position) => ({
    label,
    path,
    icon,
    index: `0${position + 2}`,
  })),
  { label: 'NexusRoute', path: '/router', icon: '⚡', index: '06', ready: true },
]

const leaderboardLink: NavigationItem = { label: 'Leaderboard', path: '/leaderboard', icon: '★' }

/** Everything the rail can reach, used for the breadcrumb label. */
const allDestinations: NavigationItem[] = [
  ...navigation,
  ...modules.map(({ label, path, icon }) => ({ label, path, icon })),
  leaderboardLink,
]

const railGroups: { label: string; items: NavigationItem[] }[] = [
  { label: 'Operations', items: [...moduleGroups[0].items, leaderboardLink] },
  { label: 'Communication', items: moduleGroups[1].items },
  { label: 'Intelligence', items: [] },
  { label: 'System', items: moduleGroups[2].items },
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
            `nav-item ${isActive ? 'nav-item-active' : ''} ${mobile ? 'mobile-nav-item' : ''} ${
              mobile && item.path === '/router' ? 'mobile-nav-wide' : ''
            }`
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
          {item.path !== '/' && !item.ready && (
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

function ModuleRail() {
  return (
    <>
      {railGroups.map((group) => (
        <div className="rail-group" key={group.label}>
          <p className="rail-label rail-label-gap">{group.label}</p>
          {group.label === 'Intelligence' ? (
            <NexusButton />
          ) : (
            group.items.map((item) => (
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
                <span className="nav-plan">{item.path === '/calls' ? 'LIVE' : 'NO DATA'}</span>
              </NavLink>
            ))
          )}
        </div>
      ))}
    </>
  )
}

function AppLayout() {
  const { pathname } = useLocation()
  const { status, failed } = useModelStatus()
  const { session, signOut } = useAuth()
  const model = describeModel(status, failed)
  const currentPage = allDestinations.find((item) => item.path === pathname)?.label ?? 'Not found'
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
      { path: 'leaderboard', element: <LeaderboardPage /> },
      { path: 'messages', element: <ThreadsPage kind="direct" /> },
      { path: 'team-chat', element: <ThreadsPage kind="shared" /> },
      ...sections.map((section) => ({
        path: section.path.slice(1),
        element: <SectionPage section={section} />,
      })),
      ...modules
        .filter(
          (module) => !['/calls', '/messages', '/team-chat'].includes(module.path),
        )
        .map((module) => ({
          path: module.path.slice(1),
          element: <ModulePage module={module} />,
        })),
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

export default function App() {
  return useRoutes(appRoutes)
}
