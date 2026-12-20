import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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

const modelStatus = {
  model_connected: false,
  source: 'none',
  gateway_configured: false,
  active_keys: 0,
  total_keys: 0,
  last_provider: null,
}

const emptyRouter = {
  mode: 'task',
  last_provider: null,
  total_keys: 0,
  active_keys: 0,
  total_requests: 0,
  total_tokens: 0,
  keys: [],
  providers: [],
}

const linkAll = {
  steps: [
    {
      id: 'openrouter',
      name: 'OpenRouter',
      method: 'oauth',
      status: 'needs_key',
      key_url: 'https://openrouter.ai/keys',
      description: 'Sign in with OpenRouter consent.',
      message: 'Sign in with OpenRouter consent.',
      masked_key: null,
      connected_keys: 0,
      last_error: null,
    },
  ],
  counts: { linked: 0, needs_key: 1, skipped: 0, error: 0 },
  total: 1,
  oauth: {
    openrouter: {
      ready: true,
      callback_path: '/api/router/link-all/oauth/openrouter/callback',
      callback_url: 'https://nexus-backend.example/api/router/link-all/oauth/openrouter/callback',
      note: 'OpenRouter OAuth PKCE needs no client id or secret.',
    },
  },
}

function baseFetch(
  session: { user: Record<string, unknown> | null; setup_required?: boolean },
  onMe?: (body: Record<string, unknown>) => Record<string, unknown>,
) {
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url === '/api/auth/session') {
      return jsonResponse({
        auth_required: true,
        local: false,
        setup_required: session.setup_required ?? false,
        user: session.user,
      })
    }
    if (url === '/api/auth/signup' && method === 'POST') {
      return jsonResponse(
        {
          auth_required: true,
          local: false,
          setup_required: false,
          user: {
            id: 'new-person',
            email: body.email,
            display_name: 'New Person',
            local: false,
            is_admin: true,
            role: body.role,
            role_prompted: true,
            tour_status: 'done',
            tour_step: 8,
          },
          token: 'new-token',
        },
        201,
      )
    }
    if (url === '/api/auth/me' && method === 'PATCH') {
      const current = session.user ?? {}
      const next = onMe ? onMe(body) : { ...current, ...body }
      session.user = next
      return jsonResponse(next)
    }
    if (url === '/api/status') return jsonResponse(modelStatus)
    if (url === '/api/router/stats') return jsonResponse(emptyRouter)
    if (url === '/api/router/link-all') return jsonResponse(linkAll)
    if (url === '/api/conversations') return jsonResponse([])
    if (url === '/api/reminders') return jsonResponse([])
    if (url === '/api/memories') return jsonResponse([])
    if (url === '/api/health') {
      return jsonResponse({ status: 'ok', database: { backend: 'local', connected: true }, accounts: 1 })
    }
    if (url.startsWith('/api/threads')) return jsonResponse([])
    if (url === '/api/email') return jsonResponse([])
    if (url.startsWith('/api/calls/summary')) {
      return jsonResponse({
        calls_today: 0,
        follow_ups_due: 0,
        interested: 0,
        no_answer: 0,
        total_calls: 0,
        total_businesses: 0,
      })
    }
    if (url === '/api/calls') return jsonResponse([])
    if (url.startsWith('/api/leaderboard')) {
      return jsonResponse({
        period: 'weekly',
        window_label: 'Last 7 days',
        window_start: '2026-12-08',
        window_end: '2026-12-14',
        totals: { chat_messages: 0, team_messages: 0, chats: 0, reminders: 0, total: 0, accounts: 1 },
        rows: [],
      })
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { fetchMock, requests }
}

function renderAt(path: string) {
  const router = createMemoryRouter(appRoutes, { initialEntries: [path] })
  return render(<RouterProvider router={router} />)
}

afterEach(() => {
  vi.unstubAllGlobals()
  window.sessionStorage.clear()
  window.history.replaceState({}, '', '/')
})

describe('Signup role question', () => {
  it('asks for a role on signup and refuses to submit without one', async () => {
    const { fetchMock } = baseFetch({ user: null, setup_required: true })
    renderAt('/login')

    fireEvent.click(await screen.findByRole('button', { name: 'Create account' }))
    expect(screen.getByText('What role are you?')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Builder/i })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Caller/i })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Both/i })).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'new@example.com' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'a-long-password' },
    })
    fireEvent.change(await screen.findByLabelText('Setup code'), {
      target: { value: 'server-setup-code' },
    })
    const submit = screen.getAllByRole('button', { name: 'Create account' })
    fireEvent.click(submit[submit.length - 1])

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Choose Builder, Caller, or Both.',
    )
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/auth/signup')).toBe(false)

    fireEvent.click(screen.getByRole('radio', { name: /Caller/i }))
    fireEvent.click(submit[submit.length - 1])

    expect(
      await screen.findByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    const signupCall = fetchMock.mock.calls.find(([url]) => url === '/api/auth/signup')
    expect(JSON.parse(String(signupCall?.[1]?.body))).toMatchObject({ role: 'caller' })
  })
})

describe('Existing account role prompt', () => {
  it('lets an existing account choose a role once', async () => {
    const session = {
      user: {
        id: 'old-person',
        email: 'old@example.com',
        display_name: 'Old Person',
        local: false,
        is_admin: false,
        role: '',
        role_prompted: false,
        tour_status: 'done',
        tour_step: 8,
      },
    }
    const { requests } = baseFetch(session, (body) => ({
      ...session.user,
      role: String(body.role ?? ''),
      role_prompted: true,
    }))
    renderAt('/settings')

    const dialog = await screen.findByRole('dialog', { name: 'What role are you?' })
    fireEvent.click(within(dialog).getByRole('button', { name: /^Caller/ }))

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'What role are you?' })).not.toBeInTheDocument(),
    )
    const patch = requests.find((item) => item.url === '/api/auth/me' && item.method === 'PATCH')
    expect(patch?.body).toEqual({ role: 'caller' })
    expect(await screen.findByText('Current role: Caller.')).toBeInTheDocument()
  })

  it('lets an existing account skip the prompt and does not ask again', async () => {
    const session = {
      user: {
        id: 'old-person',
        email: 'old@example.com',
        display_name: 'Old Person',
        local: false,
        is_admin: false,
        role: '',
        role_prompted: false,
        tour_status: 'done',
        tour_step: 8,
      },
    }
    const { requests } = baseFetch(session, (body) => ({
      ...session.user,
      role_prompted: Boolean(body.role_prompted),
    }))
    renderAt('/settings')

    const dialog = await screen.findByRole('dialog', { name: 'What role are you?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Skip for now' }))

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'What role are you?' })).not.toBeInTheDocument(),
    )
    const patch = requests.find((item) => item.url === '/api/auth/me' && item.method === 'PATCH')
    expect(patch?.body).toEqual({ role_prompted: true })
    expect(
      await screen.findByText('No role chosen yet. Pick one to set up your free starting models.'),
    ).toBeInTheDocument()
  })
})

describe('Link all OAuth return path', () => {
  it('sends a root callback with Link all params to the Router page', async () => {
    baseFetch({
      user: {
        id: 'person-1',
        email: 'sam@example.com',
        display_name: 'Sam',
        local: false,
        is_admin: false,
        role: 'builder',
        role_prompted: true,
        tour_status: 'done',
        tour_step: 8,
      },
    })
    window.history.replaceState({}, '', '/?link_all=openrouter&link_status=linked')
    renderAt('/?link_all=openrouter&link_status=linked')

    expect(
      await screen.findByRole('heading', { name: 'NexusRoute' }),
    ).toBeInTheDocument()
    const section = document.getElementById('router-link-all') as HTMLElement
    expect(section).not.toBeNull()
    expect(
      await within(section).findByRole('heading', { name: 'OpenRouter' }),
    ).toBeInTheDocument()
    expect(
      within(section).getByRole('button', { name: /Connect with OpenRouter/i }),
    ).toBeInTheDocument()
    window.history.replaceState({}, '', '/')
  })
})

describe('Settings role and Link all OAuth info', () => {
  it('shows the current role, saves a new role and explains the OAuth setup', async () => {
    const session = {
      user: {
        id: 'person-1',
        email: 'sam@example.com',
        display_name: 'Sam',
        local: false,
        is_admin: false,
        role: 'builder',
        role_prompted: true,
        tour_status: 'done',
        tour_step: 8,
      },
    }
    const { requests } = baseFetch(session, (body) => ({
      ...session.user,
      role: String(body.role ?? session.user.role),
      role_prompted: true,
    }))
    renderAt('/settings')

    expect(await screen.findByText('Current role: Builder.')).toBeInTheDocument()
    const group = screen.getByRole('group', { name: 'Account role' })
    fireEvent.click(within(group).getByRole('button', { name: /Caller/i }))
    await waitFor(() =>
      expect(within(group).getByRole('button', { name: /Caller/i })).toHaveAttribute(
        'aria-pressed',
        'true',
      ),
    )
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save role' })).toBeEnabled(),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Save role' }))

    expect(
      await screen.findByText('Role saved. NexusRoute starting setup updated.'),
    ).toBeInTheDocument()
    const patch = requests.find((item) => item.url === '/api/auth/me' && item.method === 'PATCH')
    expect(patch?.body).toEqual({ role: 'caller' })
    expect(within(group).getByRole('button', { name: /Caller/i })).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    expect(await screen.findByRole('heading', { name: 'Link all OAuth' })).toBeInTheDocument()
    expect(await screen.findByText('Ready. Built in, no setup needed.')).toBeInTheDocument()
    expect(
      screen.getByText('https://nexus-backend.example/api/router/link-all/oauth/openrouter/callback'),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/No Google OAuth client id or secret is needed/i),
    ).toBeInTheDocument()
    expect(screen.getByText(/NEXUS_PUBLIC_BACKEND_URL/)).toBeInTheDocument()
  })
})
