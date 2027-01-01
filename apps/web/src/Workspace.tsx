import { lazy, Suspense, useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, type RouteObject } from 'react-router-dom'
import Icon from './components/Icon'
import NexusPanel from './components/NexusPanel'
import PageTransition from './components/PageTransition'
import CommandBar from './components/CommandBar'
import CommandPalette from './components/CommandPalette'
import BackendVersionNotice from './components/BackendVersionNotice'
import MobileNav from './components/MobileNav'
import NexusDock from './components/NexusDock'
import OrbStateWatcher from './components/OrbStateWatcher'
import { TourProvider } from './components/AppTour'
import { useAuth } from './lib/auth'
import { useLivelySurfaces } from './lib/lively'
import { syncLiteAccount } from './lib/liteMode'
import { syncThemeAccount } from './lib/theme'
import { describeModel, useModelStatus } from './lib/useModelStatus'
import { focusComposer } from './lib/nexusBus'
import { prefersReducedMotion } from './lib/motion'
import { supportsViewTransition, withBase } from './lib/paths'
import ChatHomePage from './pages/ChatHomePage'
import RouteFallback from './components/RouteFallback'

// Every non-chat page is its own chunk. The chat home stays eager so its
// first load never waits for another page's code.
const HomePage = lazy(() => import('./pages/HomePage'))
const AssistantPage = lazy(() => import('./pages/AssistantPage'))
const OverviewPage = lazy(() => import('./pages/OverviewPage'))
const RouterPage = lazy(() => import('./pages/RouterPage'))
const CallsPage = lazy(() => import('./pages/CallsPage'))
const ThreadsPage = lazy(() => import('./pages/ThreadsPage'))
const EmailPage = lazy(() => import('./pages/EmailPage'))
const TeamPage = lazy(() => import('./pages/TeamPage'))
const LeaderboardPage = lazy(() => import('./pages/LeaderboardPage'))
const BuilderPage = lazy(() => import('./pages/BuilderPage'))
const PipelinePage = lazy(() => import('./pages/PipelinePage'))
const ResearchPage = lazy(() => import('./pages/ResearchPage'))
const WebsitesPage = lazy(() => import('./pages/WebsitesPage'))
const ClientAddonsPage = lazy(() => import('./pages/ClientAddonsPage'))
const BusinessPage = lazy(() => import('./pages/BusinessPage'))
const LedgerPage = lazy(() => import('./pages/LedgerPage'))
const PaymentsPage = lazy(() => import('./pages/PaymentsPage'))
const PartnersPage = lazy(() => import('./pages/PartnersPage'))
const PersonalPage = lazy(() => import('./pages/PersonalPage'))
const MemoryBrainPage = lazy(() => import('./pages/MemoryBrainPage'))
const StudyPage = lazy(() => import('./pages/StudyPage'))
const BrandPage = lazy(() => import('./pages/BrandPage'))
const PluginsPage = lazy(() => import('./pages/PluginsPage'))
const ToolsPage = lazy(() => import('./pages/ToolsPage'))
const VisitsPage = lazy(() => import('./pages/VisitsPage'))
const Asset3DPage = lazy(() => import('./pages/Asset3DPage'))
const ConnectorsPage = lazy(() => import('./pages/ConnectorsPage'))
const LocalRunnerPage = lazy(() => import('./pages/LocalRunnerPage'))
const ControlRoomPage = lazy(() => import('./pages/ControlRoomPage'))
const PasteBinPage = lazy(() => import('./pages/PasteBinPage'))
const FinderPage = lazy(() => import('./pages/FinderPage'))
const ConversationPage = lazy(() => import('./pages/ConversationPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))
const HelpPage = lazy(() => import('./pages/HelpPage'))
const NotFoundPage = lazy(() => import('./pages/NotFoundPage'))
import {
  chatPage,
  livePages,
  railGroups,
  type PageDef,
} from './pages/destinations'

function Logo({ basePath = '' }: { basePath?: string }) {
  return (
    <NavLink
      aria-label="NexusCore home"
      className="brand nx-brand"
      end
      to={basePath || '/'}
      viewTransition={supportsViewTransition()}
    >
      <span aria-hidden="true" className="brand-mark">
        <span />
      </span>
      <span className="brand-text">
        <span className="brand-name">NEXUSCORE</span>
        <span className="brand-sub">Operating environment</span>
      </span>
    </NavLink>
  )
}

function RailLink({ item, basePath }: { item: PageDef; basePath: string }) {
  return (
    <NavLink
      aria-label={item.label}
      className={({ isActive }) =>
        `nx-rail-link${isActive ? ' nx-rail-link-active' : ''}`
      }
      end={item.path === '/'}
      title={item.label}
      to={withBase(item.path, basePath)}
      viewTransition={supportsViewTransition()}
    >
      <span aria-hidden="true" className="nav-icon">
        <Icon name={item.icon} size={19} />
      </span>
      <span className="nav-label">{item.label}</span>
    </NavLink>
  )
}

function RailGroup({
  label,
  items,
  basePath,
}: {
  label?: string
  items: PageDef[]
  basePath: string
}) {
  return (
    <div className="nx-rail-group">
      {label && <p className="nx-rail-label">{label}</p>}
      {items.map((item) => (
        <RailLink basePath={basePath} item={item} key={item.path} />
      ))}
    </div>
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
  const liteAccountId = session.user?.id ?? null
  useLivelySurfaces()

  // Lite mode is saved per account, with the shared key before sign-in.
  useEffect(() => {
    syncLiteAccount(liteAccountId)
    syncThemeAccount(liteAccountId)
    return () => {
      if (liteAccountId) syncLiteAccount(null)
      if (liteAccountId) syncThemeAccount(null)
    }
  }, [liteAccountId])
  const [paletteOpen, setPaletteOpen] = useState(false)
  const localPath =
    basePath && (pathname === basePath || pathname.startsWith(`${basePath}/`))
      ? pathname.slice(basePath.length) || '/'
      : pathname
  const chatHome = localPath === '/chat'
  const currentPage =
    localPath === '/' || localPath === '/chat'
      ? chatPage.label
      : localPath.startsWith('/conversations/')
        ? 'Conversation'
        : localPath === '/business/ledger'
          ? 'Ledger'
          : livePages.find((page) => page.path === localPath)?.label ?? 'Not found'

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPaletteOpen((open) => !open)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    setPaletteOpen(false)
  }, [pathname])

  // The bottom dock scrolls sideways on narrow screens: keep the active page in view.
  useEffect(() => {
    const nav = document.querySelector<HTMLElement>('.nx-rail-nav')
    if (!nav) return
    const active = nav.querySelector<HTMLElement>('.nx-rail-link-active')
    if (active && typeof active.scrollIntoView === 'function') {
      active.scrollIntoView({
        behavior: prefersReducedMotion() ? 'auto' : 'smooth',
        block: 'nearest',
        inline: 'center',
      })
    }
    const onWheel = (event: WheelEvent) => {
      if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return
      if (nav.scrollWidth <= nav.clientWidth) return
      event.preventDefault()
      nav.scrollLeft += event.deltaY
    }
    nav.addEventListener('wheel', onWheel, { passive: false })
    return () => nav.removeEventListener('wheel', onWheel)
  }, [pathname])

  return (
    <TourProvider basePath={basePath}>
      <div
        className={`nx-app${demo ? ' demo-shell' : ''}${chatHome ? ' nx-app-chat' : ''}`}
      >
        <OrbStateWatcher />
        <a className="nx-skip-link" href="#main">
          Skip to content
        </a>
        <aside aria-label="Workspace navigation" className="nx-rail" data-tour="rail">
          <div className="nx-rail-inner">
            <div className="nx-rail-head">
              <Logo basePath={basePath} />
            </div>

            <nav aria-label="Primary navigation" className="nx-rail-nav">
              <RailGroup basePath={basePath} items={[chatPage]} label="Home" />
              {railGroups.map((group) => (
                <RailGroup
                  basePath={basePath}
                  items={group.items}
                  key={group.label}
                  label={group.label}
                />
              ))}
            </nav>

            <div className="nx-rail-foot">
              <span className={`dot ${model.live ? 'dot-live' : 'dot-idle'}`} />
              <span className="nx-rail-foot-copy">
                <span>{session.auth_required ? 'Hosted' : 'Local'}</span>
              </span>
            </div>
          </div>
        </aside>

        <div className="nx-main" id="nx-main">
          <CommandBar
            basePath={basePath}
            chatHome={chatHome}
            demo={demo}
            model={model}
            onOpenPalette={() => setPaletteOpen(true)}
            onOrb={() => {
              if (chatHome) {
                focusComposer()
              } else {
                window.dispatchEvent(new Event('nexus:toggle'))
              }
            }}
            pageLabel={currentPage}
            session={session}
            signOut={signOut}
          />

          <main
            className={`nx-page${chatHome ? ' nx-page-chat' : ''}`}
            id="main"
            tabIndex={-1}
          >
            <BackendVersionNotice
              isOwner={!demo && Boolean(session.user?.is_admin)}
            />
            <Suspense fallback={<RouteFallback />}>
              <PageTransition disabled={chatHome}>
                <Outlet />
              </PageTransition>
            </Suspense>
            {!chatHome && (
              <footer className="nx-footer">
                <span>NEXUSCORE 2.0</span>
                <span>One intelligence. Many specialized roles.</span>
                <span>
                  {session.auth_required
                    ? 'Private account workspace'
                    : 'Local development foundation'}
                </span>
              </footer>
            )}
          </main>
        </div>

        <MobileNav basePath={basePath} />
        <NexusDock basePath={basePath} chatHome={chatHome} />
        {!chatHome && <NexusPanel showLauncher={false} />}
        <CommandPalette
          basePath={basePath}
          onClose={() => setPaletteOpen(false)}
          open={paletteOpen}
        />
      </div>
    </TourProvider>
  )
}

/** The 19 workspace destinations plus the chat home, shared by real and /demo. */
export const workspaceRoutes: RouteObject[] = [
  { index: true, element: <HomePage /> },
  { path: 'chat', element: <ChatHomePage /> },
  { path: 'assistant', element: <AssistantPage /> },
  { path: 'overview', element: <OverviewPage /> },
  { path: 'router', element: <RouterPage /> },
  { path: 'calls', element: <CallsPage /> },
  { path: 'messages', element: <ThreadsPage kind="direct" /> },
  { path: 'email', element: <EmailPage /> },
  { path: 'team-chat', element: <ThreadsPage kind="shared" /> },
  { path: 'team', element: <TeamPage /> },
  { path: 'leaderboard', element: <LeaderboardPage /> },
  { path: 'builder', element: <BuilderPage /> },
  { path: 'brand', element: <BrandPage /> },
  { path: 'plugins', element: <PluginsPage /> },
  { path: 'tools', element: <ToolsPage /> },
  { path: 'visits', element: <VisitsPage /> },
  { path: '3d', element: <Asset3DPage /> },
  { path: 'connectors', element: <ConnectorsPage /> },
  { path: 'local-runner', element: <LocalRunnerPage /> },
  { path: 'control-room', element: <ControlRoomPage /> },
  { path: 'pipeline', element: <PipelinePage /> },
  { path: 'research', element: <ResearchPage /> },
  { path: 'websites', element: <WebsitesPage /> },
  { path: 'client-addons', element: <ClientAddonsPage /> },
  { path: 'business', element: <BusinessPage /> },
  { path: 'business/ledger', element: <LedgerPage /> },
  { path: 'payments', element: <PaymentsPage /> },
  { path: 'partners', element: <PartnersPage /> },
  { path: 'personal', element: <PersonalPage /> },
  { path: 'memory', element: <MemoryBrainPage /> },
  { path: 'study', element: <StudyPage /> },
  { path: 'paste-bin', element: <PasteBinPage /> },
  { path: 'finder', element: <FinderPage /> },
  { path: 'conversations/:conversationId', element: <ConversationPage /> },
  { path: 'settings', element: <SettingsPage /> },
  { path: 'help', element: <HelpPage /> },
  { path: '*', element: <NotFoundPage /> },
]
