import { NavLink, Outlet, useLocation, useRoutes, type RouteObject } from 'react-router-dom'
import NexusPanel from './components/NexusPanel'
import NotFoundPage from './pages/NotFoundPage'
import OverviewPage from './pages/OverviewPage'
import SectionPage, { sections } from './pages/SectionPage'

const navigation = [
  { label: 'Overview', path: '/', icon: '◈' },
  ...sections.map(({ label, path, icon }) => ({ label, path, icon })),
]

function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <NavLink
      aria-label="NexusCore overview"
      className={`flex items-center gap-3 ${compact ? 'gap-2.5' : ''}`}
      end
      to="/"
    >
      <div aria-hidden="true" className={`brand-mark ${compact ? 'brand-mark-small' : ''}`}>
        <span />
      </div>
      <div>
        <p className={`${compact ? 'text-xs' : 'text-[15px]'} font-semibold tracking-[0.16em] text-white`}>
          NEXUSCORE
        </p>
        {!compact && (
          <p className="mt-1 text-[10px] font-medium tracking-[0.22em] text-slate-500">
            OPERATING SYSTEM
          </p>
        )}
      </div>
    </NavLink>
  )
}

function WorkspaceNavigation({ mobile = false }: { mobile?: boolean }) {
  return (
    <nav
      aria-label={mobile ? 'Mobile navigation' : 'Primary navigation'}
      className={mobile ? 'mobile-navigation lg:hidden' : 'space-y-1'}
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
          <span aria-hidden="true" className="w-5 text-center text-base">
            {item.icon}
          </span>
          <span>{item.label}</span>
          {item.path !== '/' && (
            <span
              aria-hidden="true"
              className="mobile-planned-label ml-auto text-[9px] uppercase tracking-wider text-slate-600"
            >
              Planned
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
    <div className="min-h-screen bg-ink text-slate-100">
      <div className="mx-auto flex min-h-screen max-w-[1600px]">
        <aside className="hidden w-[244px] shrink-0 border-r border-line/80 px-5 py-7 lg:flex lg:flex-col">
          <Logo />

          <div className="mt-12">
            <p className="mb-3 px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-600">
              Workspace
            </p>
            <WorkspaceNavigation />
          </div>

          <div className="mt-auto rounded-2xl border border-line bg-panel/70 p-4">
            <div className="flex items-center gap-2">
              <span className="h-1.5 w-1.5 rounded-full bg-teal shadow-[0_0_10px_#4ce0c1]" />
              <p className="text-xs font-medium text-slate-300">Foundation phase</p>
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
              Building the reliable core before adding intelligence and workflows.
            </p>
          </div>
        </aside>

        <main className="min-w-0 flex-1">
          <header className="flex h-[76px] items-center justify-between border-b border-line/80 px-5 sm:px-8 lg:px-10">
            <div className="lg:hidden">
              <Logo compact />
            </div>
            <div className="hidden items-center gap-2 text-xs text-slate-500 lg:flex">
              <span>Workspace</span>
              <span className="text-slate-700">/</span>
              <span className="text-slate-300">{currentPage}</span>
            </div>
            <div className="flex items-center gap-3">
              <span className="hidden rounded-full border border-line bg-panel px-3 py-1.5 text-[10px] font-medium tracking-wide text-slate-400 sm:inline-flex">
                FOUNDATION IN PROGRESS
              </span>
              <div
                aria-label="NexusCore workspace"
                className="flex h-8 w-8 items-center justify-center rounded-full border border-teal/20 bg-teal/10 text-xs font-semibold text-teal"
              >
                N
              </div>
            </div>
          </header>

          <WorkspaceNavigation mobile />

          <div className="mx-auto max-w-[1240px] px-5 pb-12 pt-9 sm:px-8 sm:pt-12 lg:px-10 lg:pt-14">
            <Outlet />
            <footer className="mt-10 flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-5 text-[10px] tracking-wide text-slate-600">
              <span>
                NEXUSCORE 2.0 <span className="mx-1.5 text-slate-700">·</span> Reliability before complexity
              </span>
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
