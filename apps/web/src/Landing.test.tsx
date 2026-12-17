import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { appRoutes } from './App'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const loggedOutSession = {
  auth_required: true,
  local: false,
  setup_required: false,
  user: null,
}

const signedInSession = {
  auth_required: true,
  local: false,
  setup_required: false,
  user: {
    id: 'person-1',
    email: 'sam@example.com',
    display_name: 'Sam',
    local: false,
    is_admin: true,
  },
}

const modelStatus = {
  model_connected: false,
  source: 'none',
  gateway_configured: false,
  active_keys: 0,
  total_keys: 0,
  last_provider: null,
}

const emptyRouter = {
  mode: 'fast',
  last_provider: null,
  total_keys: 0,
  active_keys: 0,
  total_requests: 0,
  total_tokens: 0,
  keys: [],
  providers: [],
}

function installFetch(session: unknown = loggedOutSession) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const path = String(input)
    if (path === '/api/auth/session') {
      return Promise.resolve(jsonResponse(session))
    }
    if (path === '/api/auth/signin') {
      return Promise.resolve(jsonResponse(signedInSession))
    }
    if (path === '/api/status') {
      return Promise.resolve(jsonResponse(modelStatus))
    }
    if (path === '/api/router/stats') {
      return Promise.resolve(jsonResponse(emptyRouter))
    }
    if (path === '/api/health') {
      return Promise.resolve(
        jsonResponse({ status: 'ok', database: { backend: 'local', connected: true }, accounts: 1 }),
      )
    }
    if (
      path === '/api/conversations' ||
      path === '/api/reminders' ||
      path === '/api/memories' ||
      path.startsWith('/api/threads') ||
      path === '/api/email'
    ) {
      return Promise.resolve(jsonResponse([]))
    }
    if (path === '/api/auth/me') {
      return Promise.resolve(jsonResponse(signedInSession.user))
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function renderAt(entry: string) {
  const router = createMemoryRouter(appRoutes, { initialEntries: [entry] })
  const view = render(<RouterProvider router={router} />)
  return { router, ...view }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('public landing, login and protected routes', () => {
  it('renders the marketing landing page at / for a logged-out visitor', async () => {
    const fetchMock = installFetch(loggedOutSession)
    renderAt('/')

    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: /your work,\s*in one place/i,
      }),
    ).toBeInTheDocument()
    expect(screen.getByText('Intelligent Command Environment')).toBeInTheDocument()

    const demo = screen.getByRole('link', { name: 'Try the demo' })
    expect(demo).toHaveAttribute('href', '/demo')
    const signIn = screen.getByRole('link', { name: 'Sign in' })
    expect(signIn).toHaveAttribute('href', '/login')

    const facts = screen.getByRole('list', { name: 'How NexusCore runs' })
    expect(within(facts).getByText('Everything runs in the browser')).toBeInTheDocument()
    expect(within(facts).getByText('NexusRoute picks the model')).toBeInTheDocument()
    expect(within(facts).getByText('No install')).toBeInTheDocument()

    expect(
      screen.getByRole('heading', { level: 2, name: 'Talk to Nexus. Keep the thread.' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 2, name: 'NexusRoute picks the model.' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: 'Calls, follow-ups and money, together.',
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 2, name: 'From a prompt to a live page.' }),
    ).toBeInTheDocument()

    expect(document.querySelector('.nx-landing')).not.toBeNull()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    const skip = screen.getByRole('link', { name: 'Skip to content' })
    expect(skip).toHaveAttribute('href', '#main')
    const main = screen.getByRole('main')
    expect(main).toHaveAttribute('id', 'main')
    const focusable = document.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    )
    expect(focusable[0]).toBe(skip)
    expect(screen.queryByRole('navigation', { name: 'Primary navigation' })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Sign in to NexusCore' }),
    ).not.toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/session',
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('shows a neutral boot, not the sign-in screen, while / checks the session', async () => {
    let resolveSession: ((value: Response) => void) | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            resolveSession = resolve
          }),
      ),
    )
    renderAt('/')

    expect(screen.getByRole('status')).toHaveTextContent('NexusCore')
    expect(
      screen.queryByRole('heading', { name: 'Sign in to NexusCore' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('Your Nexus.')).not.toBeInTheDocument()

    await act(async () => {
      resolveSession?.(jsonResponse(loggedOutSession))
    })
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: /your work,\s*in one place/i,
      }),
    ).toBeInTheDocument()
  })

  it('keeps the landing page available when the session check fails', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new Error('offline'))))
    renderAt('/')

    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: /your work,\s*in one place/i,
      }),
    ).toBeInTheDocument()
    expect(screen.queryByText(/cannot check your session/i)).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Sign in' })).toHaveAttribute(
      'href',
      '/login',
    )
  })

  it('renders the sign-in screen at /login for a logged-out visitor', async () => {
    installFetch(loggedOutSession)
    renderAt('/login')

    expect(
      await screen.findByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create account' })).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: /your work,\s*in one place/i }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Try the demo' })).not.toBeInTheDocument()
  })

  it('keeps a signed-in visitor on the chat home at /', async () => {
    installFetch(signedInSession)
    renderAt('/')

    expect(
      await screen.findByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    expect(await screen.findByLabelText('Message Nexus')).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: /your work,\s*in one place/i }),
    ).not.toBeInTheDocument()
    const skip = screen.getByRole('link', { name: 'Skip to content' })
    expect(skip).toHaveAttribute('href', '#main')
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main')
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    const focusable = document.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    )
    expect(focusable[0]).toBe(skip)
  })

  it('sends a signed-in visitor away from /login to the chat home', async () => {
    installFetch(signedInSession)
    const { router } = renderAt('/login')

    expect(await screen.findByLabelText('Message Nexus')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/')
  })

  it('redirects a logged-out deep link to /login and returns there after signing in', async () => {
    installFetch(loggedOutSession)
    const { router } = renderAt('/help')

    expect(
      await screen.findByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    expect(router.state.location.state).toEqual({ from: '/help' })

    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'sam@example.com' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'a-long-password' },
    })
    const buttons = screen.getAllByRole('button', { name: 'Sign in' })
    fireEvent.click(buttons[buttons.length - 1])

    expect(await screen.findByRole('heading', { name: 'Help' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/help')
  })
})
