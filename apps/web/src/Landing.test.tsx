import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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
    // The original HoloCore orb sits inside the hero beside the copy and CTA,
    // and it can be dragged. The wireframe cage scene is gone.
    const orb = screen.getByRole('group', { name: /Nexus core orb/i })
    expect(orb).toHaveClass('nx-landing-orb')
    expect(orb.querySelector('[data-testid="landing-orb-core"]')).not.toBeNull()
    expect(document.querySelector('.nx-landing-hero-canvas')).toBeNull()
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

  it('renders the landing page at once while the session check is still pending', async () => {
    let resolveSession: ((value: Response) => void) | undefined
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveSession = resolve
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    renderAt('/')

    // The static bundle paints the real landing page without waiting for the
    // backend. No boot screen and no sign-in screen block it.
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: /your work,\s*in one place/i,
      }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Try the demo' })).toHaveAttribute(
      'href',
      '/demo',
    )
    expect(screen.queryByText('Checking your session…')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Sign in to NexusCore' }),
    ).not.toBeInTheDocument()

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/auth/session',
        expect.objectContaining({ credentials: 'include' }),
      ),
    )

    await act(async () => {
      resolveSession?.(jsonResponse(loggedOutSession))
    })
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: /your work,\s*in one place/i,
      }),
    ).toBeInTheDocument()
  })

  it('keeps the landing page available and shows a waking note with Retry when the session check fails', async () => {
    const fetchMock = vi.fn(() => Promise.reject(new Error('offline')))
    vi.stubGlobal('fetch', fetchMock)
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

    // One automatic retry happens before the inline waking note appears.
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    const note = await screen.findByRole('status')
    expect(note).toHaveTextContent(/waking up/i)
    // The note sits in the hero slot under the buttons, not over the orb.
    expect(note).toHaveClass('nx-wake-note-inline')
    expect(note.parentElement).toHaveAttribute('id', 'nx-wake-slot')
    const retry = screen.getByRole('button', { name: 'Retry' })

    fireEvent.click(retry)
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4))
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('renders the sign-in page at once while the session check is still pending', async () => {
    let resolveSession: ((value: Response) => void) | undefined
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveSession = resolve
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    renderAt('/login')

    expect(
      screen.getByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Continue with Google/i })).toBeInTheDocument()
    expect(screen.queryByText('Checking your session…')).not.toBeInTheDocument()

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
    await act(async () => {
      resolveSession?.(jsonResponse(loggedOutSession))
    })
    expect(
      await screen.findByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
  })

  it('shows a light skeleton, not a full sign-in screen, on a protected deep link while checking', async () => {
    let resolveSession: ((value: Response) => void) | undefined
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveSession = resolve
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const { router } = renderAt('/help')

    const skeleton = screen.getByRole('status')
    expect(skeleton).toHaveTextContent('Checking your session…')
    expect(skeleton).toHaveClass('auth-boot')
    expect(screen.queryByText('Your Nexus.')).not.toBeInTheDocument()

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
    await act(async () => {
      resolveSession?.(jsonResponse(loggedOutSession))
    })
    expect(
      await screen.findByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    expect(router.state.location.state).toEqual({ from: '/help' })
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

  it('keeps a signed-in visitor on the home overview at /', async () => {
    installFetch(signedInSession)
    renderAt('/')

    expect(
      await screen.findByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: /your work,\s*in one place/i }),
    ).not.toBeInTheDocument()
    const skip = screen.getByRole('link', { name: 'Skip to content' })
    expect(skip).toHaveAttribute('href', '#main')
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main')
    expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    const focusable = document.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    )
    expect(focusable[0]).toBe(skip)
  })

  it('shows the full chat composer at /chat for a signed-in visitor', async () => {
    installFetch(signedInSession)
    const { router } = renderAt('/chat')

    expect(await screen.findByLabelText('Message Nexus')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/chat')
  })

  it('sends a signed-in visitor away from /login to the home overview', async () => {
    installFetch(signedInSession)
    const { router } = renderAt('/login')

    expect(
      await screen.findByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/')
  })

  it('recovers a hosted password with a recovery code from the sign-in page', async () => {
    const requests: { url: string; method: string; body?: unknown }[] = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      requests.push({ url, method, body })
      if (url === '/api/auth/session') return jsonResponse(loggedOutSession)
      if (url === '/api/auth/recover' && method === 'POST') {
        return jsonResponse({ ok: true })
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)
    renderAt('/login')

    fireEvent.click(
      await screen.findByRole('button', { name: 'Use a recovery code' }),
    )
    expect(
      await screen.findByRole('heading', { name: 'Set a new password' }),
    ).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'sam@example.com' },
    })
    fireEvent.change(screen.getByLabelText('Recovery code'), {
      target: { value: 'NEXUS-ABCD-EFGH-JKLM' },
    })
    fireEvent.change(screen.getByLabelText('New password'), {
      target: { value: 'a-new-password' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Set new password' }))

    expect(
      await screen.findByText('Password changed. Sign in with your new password.'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
    const recover = requests.find((item) => item.url === '/api/auth/recover')
    expect(recover?.method).toBe('POST')
    expect(recover?.body).toEqual({
      email: 'sam@example.com',
      code: 'NEXUS-ABCD-EFGH-JKLM',
      new_password: 'a-new-password',
    })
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
