import { useEffect } from 'react'
import { NavLink, Outlet, useLocation, type RouteObject } from 'react-router-dom'
import Icon from './components/Icon'
import NexusPanel from './components/NexusPanel'
import PageTransition from './components/PageTransition'
import { TourProvider } from './components/AppTour'
import { useAuth } from './lib/auth'
import { describeModel, useModelStatus } from './lib/useModelStatus'
import BuilderPage from './pages/BuilderPage'
import BusinessPage from './pages/BusinessPage'
import CallsPage from './pages/CallsPage'
import ConversationPage from './pages/ConversationPage'
import EmailPage from './pages/EmailPage'
import FinderPage from './pages/FinderPage'
import HelpPage from './pages/HelpPage'
import LeaderboardPage from './pages/LeaderboardPage'
import NotFoundPage from './pages/NotFoundPage'
import OverviewPage from './pages/OverviewPage'
import PartnersPage from './pages/PartnersPage'
import PaymentsPage from './pages/PaymentsPage'
import PersonalPage from './pages/PersonalPage'
import ResearchPage from './pages/ResearchPage'
import RouterPage from './pages/RouterPage'
import SettingsPage from './pages/SettingsPage'
import TeamPage from './pages/TeamPage'
import ThreadsPage from './pages/ThreadsPage'
import WebsitesPage from './pages/WebsitesPage'
import { livePages, railGroups, workspacePages, type PageDef } from './pages/destinations'

function withBase(path: string, basePath: string): string {
  if (!basePath) {
    return path
  }
  return path === '/' ? basePath : `${basePath}${path}`
}

function pageIndex(path: string): string {
  const position = livePages.findIndex((page) => page.path === path)
  return String(position + 1).padStart(2, '0')
}

function Logo({ compact = false, basePath = '' }: { compact?: boolean; basePath?: string }) {
  return (
    <NavLink
      aria-label="NexusCore overview"
      className={`brand ${compact ? 'brand-compact' : ''}`}
      end
      to={basePath || '/'}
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

function WorkspaceNavigation({
  mobile = false,
  basePath = '',
}: {
  mobile?: boolean
  basePath?: string
}) {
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
          to={withBase(item.path, basePath)}
        >
          <span aria-hidden="true" className="nav-index">
            {pageIndex(item.path)}
          </span>
          <span aria-hidden="true" className="nav-icon">
            <Icon name={item.icon} size={20} />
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
          data-tour="nexus"
          onClick={() => window.dispatchEvent(new Event('nexus:toggle'))}
          type="button"
        >
          <span aria-hidden="true" className="nav-icon">
            <Icon name="nexus" size={20} />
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
      data-tour="nexus"
      onClick={() => window.dispatchEvent(new Event('nexus:toggle'))}
      type="button"
    >
      <span aria-hidden="true" className="nav-icon">
        <Icon name="nexus" size={20} />
      </span>
      <span className="nav-label">Nexus</span>
      <span className="nav-plan">Assistant</span>
    </button>
  )
}

function RailGroup({
  label,
  items,
  basePath,
}: {
  label: string
  items: PageDef[]
  basePath: string
}) {
  return (
    <div className="rail-group">
      <p className="rail-label rail-label-gap">{label}</p>
      {items.map((item) => (
        <NavLink
          aria-label={item.label}
          className={({ isActive }) => `nav-item ${isActive ? 'nav-item-active' : ''}`}
          key={item.path}
          to={withBase(item.path, basePath)}
        >
          <span aria-hidden="true" className="nav-icon">
            <Icon name={item.icon} size={20} />
          </span>
          <span className="nav-label">{item.label}</span>
        </NavLink>
      ))}
    </div>
  )
}

function ModuleRail({ basePath }: { basePath: string }) {
  return (
    <>
      {railGroups.map((group) => (
        <RailGroup
          basePath={basePath}
          items={group.items}
          key={group.label}
          label={group.label}
        />
      ))}
    </>
  )
}

/** The shared shell for the real workspace and the public /demo route. */
export function AppLayout({
  basePath = '',
  demo = false,
}: {
  basePath?: string
  demo?: boolean
}) {
  const { pathname } = useLocation()
  const { status, failed } = useModelStatus()
  const { session, signOut } = useAuth()
  const model = describeModel(status, failed)
  const localPath =
    basePath && (pathname === basePath || pathname.startsWith(`${basePath}/`))
      ? pathname.slice(basePath.length) || '/'
      : pathname
  const currentPage =
    livePages.find((item) => item.path === localPath)?.label ??
    (localPath.startsWith('/conversations/') ? 'Conversation' : 'Not found')
  const initial = session.user?.display_name?.trim().charAt(0).toUpperCase() || 'N'

  useEffect(() => {
    // With 18 destinations the phone strip can start scrolled away from the
    // current page. Bring its active item back into view.
    const active = document.querySelector('.mobile-nav-item[aria-current="page"]')
    active?.scrollIntoView?.({ block: 'nearest', inline: 'center' })
  }, [pathname])

  return (
    <TourProvider basePath={basePath}>
      <div className={demo ? 'app-shell demo-shell' : 'app-shell'}>
        <div className="app-frame">
          <aside className="system-rail" data-tour="rail">
            <div className="rail-head">
              <Logo basePath={basePath} />
            </div>

            <div className="rail-body">
              <p className="rail-label">Workspace</p>
              <WorkspaceNavigation basePath={basePath} />
              <NexusButton />
              <ModuleRail basePath={basePath} />
            </div>

            <div className="rail-foot">
              <p>BUILD 0.1 · {session.auth_required ? 'HOSTED' : 'LOCAL'}</p>
              <p>{model.label.toUpperCase()}</p>
            </div>
          </aside>

          <main className="app-main">
            <header className="command-bar">
              <div className="command-brand">
                <Logo basePath={basePath} compact />
              </div>
              <div className="breadcrumb">
                <span className="breadcrumb-root">NEXUSCORE</span>
                <span aria-hidden="true" className="breadcrumb-divider">
                  /
                </span>
                <span className="breadcrumb-current">{currentPage}</span>
              </div>
              <div className="command-actions">
                {demo && <span className="demo-pill">Demo — sample data</span>}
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

            <WorkspaceNavigation basePath={basePath} mobile />

            <div className="page-frame">
              <PageTransition>
                <Outlet />
              </PageTransition>
              <footer className="site-footer">
                <span>NEXUSCORE 2.0</span>
                <span>One intelligence. Many specialized roles.</span>
                <span>
                  {session.auth_required
                    ? 'Private account workspace'
                    : 'Local development foundation'}
                </span>
              </footer>
            </div>
          </main>
        </div>

        <NexusPanel />
      </div>
    </TourProvider>
  )
}

/** The 19 workspace destinations, shared by the real and demo routes. */
export const workspaceRoutes: RouteObject[] = [
  { index: true, element: <OverviewPage /> },
  { path: 'router', element: <RouterPage /> },
  { path: 'calls', element: <CallsPage /> },
  { path: 'messages', element: <ThreadsPage kind="direct" /> },
  { path: 'email', element: <EmailPage /> },
  { path: 'team-chat', element: <ThreadsPage kind="shared" /> },
  { path: 'team', element: <TeamPage /> },
  { path: 'leaderboard', element: <LeaderboardPage /> },
  { path: 'builder', element: <BuilderPage /> },
  { path: 'research', element: <ResearchPage /> },
  { path: 'websites', element: <WebsitesPage /> },
  { path: 'business', element: <BusinessPage /> },
  { path: 'payments', element: <PaymentsPage /> },
  { path: 'partners', element: <PartnersPage /> },
  { path: 'personal', element: <PersonalPage /> },
  { path: 'finder', element: <FinderPage /> },
  { path: 'conversations/:conversationId', element: <ConversationPage /> },
  { path: 'settings', element: <SettingsPage /> },
  { path: 'help', element: <HelpPage /> },
  { path: '*', element: <NotFoundPage /> },
]
