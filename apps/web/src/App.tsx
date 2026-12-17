import { lazy, Suspense, type ReactNode } from 'react'
import {
  Navigate,
  useLocation,
  useRoutes,
  type RouteObject,
} from 'react-router-dom'
import { AppLayout, workspaceRoutes } from './Workspace'
import { AuthGate, AuthPage } from './lib/auth'
import { DEMO_PATH, isDemoMode, leaveDemoMode } from './lib/api'
import { resetModelStatus } from './lib/useModelStatus'

// Public routes and the live 3D hero stay off the signed-in app path: the
// landing chunk only loads for a logged-out visitor at /, and the three.js
// scene is a second lazy chunk inside it.
const LandingPage = lazy(() => import('./pages/LandingPage'))
const DemoShell = lazy(() => import('./DemoShell'))

function LandingBoot() {
  return (
    <div className="nx-landing-boot" role="status">
      <span aria-hidden="true" className="nx-landing-boot-mark" />
      <span className="nx-landing-boot-text">NexusCore</span>
    </div>
  )
}

function safeReturnPath(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from
  if (
    typeof from === 'string' &&
    from.startsWith('/') &&
    !from.startsWith('//') &&
    !from.startsWith('/login')
  ) {
    return from
  }
  return '/'
}

/** Signed-in visitors never stay on /login; deep links return to their page. */
function LoginRedirect() {
  const location = useLocation()
  return <Navigate replace to={safeReturnPath(location.state)} />
}

function RealWorkspace() {
  const location = useLocation()

  if (isDemoMode()) {
    leaveDemoMode()
    resetModelStatus()
  }

  const isHome = location.pathname === '/'
  const isLogin = location.pathname === '/login'
  // OAuth callbacks land on the root so static hosts serve index.html. Send
  // the Link all result to the Router page with the same query params.
  if (isHome && new URLSearchParams(location.search).has('link_all')) {
    return <Navigate replace to={`/router${location.search}`} />
  }
  const returnPath = `${location.pathname}${location.search}${location.hash}`
  const landing = (
    <Suspense fallback={<LandingBoot />}>
      <LandingPage />
    </Suspense>
  )

  let unauthenticated: ReactNode
  if (isHome) {
    unauthenticated = landing
  } else if (isLogin) {
    unauthenticated = null
  } else {
    unauthenticated = (
      <Navigate replace state={{ from: returnPath }} to="/login" />
    )
  }

  return (
    <AuthGate
      errorFallback={isHome ? landing : undefined}
      loadingFallback={isHome ? <LandingBoot /> : undefined}
      unauthenticated={
        isLogin
          ? ({ setupRequired, onAuthenticated }) => (
              <AuthPage
                onAuthenticated={onAuthenticated}
                setupRequired={setupRequired}
              />
            )
          : () => unauthenticated
      }
    >
      {isLogin ? <LoginRedirect /> : <AppLayout />}
    </AuthGate>
  )
}

function DemoLoading() {
  return (
    <div className="demo-boot" role="status">
      Loading the demo workspace…
    </div>
  )
}

export const appRoutes: RouteObject[] = [
  {
    element: <RealWorkspace />,
    children: workspaceRoutes,
  },
  {
    path: DEMO_PATH.replace(/^\//, ''),
    element: (
      <Suspense fallback={<DemoLoading />}>
        <DemoShell />
      </Suspense>
    ),
    children: workspaceRoutes,
  },
]

export default function App() {
  return useRoutes(appRoutes)
}
