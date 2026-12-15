import { lazy, Suspense } from 'react'
import { useRoutes, type RouteObject } from 'react-router-dom'
import { AppLayout, workspaceRoutes } from './Workspace'
import { AuthGate } from './lib/auth'
import { DEMO_PATH, isDemoMode, leaveDemoMode } from './lib/api'
import { resetModelStatus } from './lib/useModelStatus'

// The public demo and its sample data stay in their own chunk, so the login
// screen never downloads them.
const DemoShell = lazy(() => import('./DemoShell'))

function RealWorkspace() {
  if (isDemoMode()) {
    leaveDemoMode()
    resetModelStatus()
  }
  return (
    <AuthGate>
      <AppLayout />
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
