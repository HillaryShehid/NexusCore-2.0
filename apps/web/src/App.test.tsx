import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { appRoutes } from './App'
import { readAuthToken } from './lib/api'
import { livePages } from './pages/destinations'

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
  mode: 'fast',
  last_provider: null,
  total_keys: 0,
  active_keys: 0,
  total_requests: 0,
  total_tokens: 0,
  keys: [],
  providers: [],
}

const callSummary = {
  calls_today: 2,
  follow_ups_due: 1,
  interested: 1,
  no_answer: 1,
  total_calls: 4,
  total_businesses: 2,
}

const recentCalls = [
  {
    id: 1,
    business_id: 'b1',
    business_name: 'Maple Roofing',
    caller: 'Hilal',
    outcome: 'interested',
    notes: null,
    follow_up: '2026-12-20',
    created_at: '2026-12-14T10:00:00+00:00',
  },
]

const weeklyBoard = {
  period: 'weekly',
  window_label: 'Last 7 days',
  window_start: '2026-12-08',
  window_end: '2026-12-14',
  totals: { chat_messages: 1, team_messages: 2, chats: 1, reminders: 1, total: 5, accounts: 1 },
  rows: [
    {
      user_id: 'local-owner',
      display_name: 'Hilal',
      chat_messages: 1,
      team_messages: 2,
      chats: 1,
      reminders: 1,
      total: 5,
    },
  ],
}

const conversations = [
  {
    id: 'conv-1',
    title: 'First chat',
    created_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:05:00+00:00',
    message_count: 2,
  },
]

const reminders = [
  {
    id: 1,
    conversation_id: 'conv-1',
    text: 'Call Sam',
    due_at: '2026-12-14T12:00:00+00:00',
    timezone: 'UTC',
    created_at: '2026-12-14T10:00:00+00:00',
  },
]

const memories = [
  {
    id: 1,
    fact: 'The launch is on Friday.',
    created_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
  },
]

const health = {
  status: 'ok',
  database: { backend: 'local', connected: true },
  accounts: 2,
}

const localSession = {
  auth_required: false,
  local: true,
  setup_required: false,
  user: {
    id: 'local-owner',
    email: null,
    display_name: 'Hilal',
    local: true,
    is_admin: true,
  },
}

// The shell reads the real model status; these tests keep it offline and honest.
beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/auth/session') {
        return Promise.resolve(jsonResponse(localSession))
      }
      if (path === '/api/status') {
        return Promise.resolve(jsonResponse(modelStatus))
      }
      if (path === '/api/router/stats') {
        return Promise.resolve(jsonResponse(emptyRouter))
      }
      if (path === '/api/admin/accounts') {
        return Promise.resolve(jsonResponse([]))
      }
      if (path.startsWith('/api/calls/summary')) {
        return Promise.resolve(jsonResponse(callSummary))
      }
      if (path === '/api/calls') {
        return Promise.resolve(jsonResponse(recentCalls))
      }
      if (path.startsWith('/api/leaderboard')) {
        return Promise.resolve(jsonResponse(weeklyBoard))
      }
      if (path === '/api/conversations') {
        return Promise.resolve(jsonResponse(conversations))
      }
      if (path === '/api/reminders') {
        return Promise.resolve(jsonResponse(reminders))
      }
      if (path === '/api/memories') {
        return Promise.resolve(jsonResponse(memories))
      }
      if (path === '/api/health') {
        return Promise.resolve(jsonResponse(health))
      }
      if (path.startsWith('/api/threads')) {
        return Promise.resolve(jsonResponse([]))
      }
      if (path === '/api/email') {
        return Promise.resolve(jsonResponse([]))
      }
      if (path === '/api/email/settings') {
        return Promise.resolve(
          jsonResponse({
            configured: false,
            provider: 'resend',
            from_email: '',
            from_name: '',
            masked_key: '',
            updated_at: null,
            host: '',
            port: 465,
            username: '',
            tls: true,
            password_set: false,
            masked_password: '',
          }),
        )
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    }),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function renderWithRouter(initialEntry = '/') {
  const router = createMemoryRouter(appRoutes, { initialEntries: [initialEntry] })
  render(<RouterProvider router={router} />)
  await screen.findByRole('navigation', { name: 'Primary navigation' })
  return router
}

describe('NexusCore navigation', () => {
  it('shows the bento overview with stored numbers and no placeholder claims', async () => {
    await renderWithRouter('/overview')

    expect(await screen.findByRole('heading', { name: /hilal/i })).toBeInTheDocument()
    expect(await screen.findByText('No model connected')).toBeInTheDocument()
    expect(screen.getByText(/every number below is counted from records/i)).toBeInTheDocument()
    expect(await screen.findByText('Maple Roofing')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByText('Calls today').closest('article')).toHaveTextContent('2'),
    )
    expect(await screen.findByText('4 recorded in total')).toBeInTheDocument()
    expect(screen.getByText('Money in')).toBeInTheDocument()
    expect(screen.getByText('Follow-ups due')).toBeInTheDocument()
    expect(screen.getByText('Models ready')).toBeInTheDocument()
    expect(screen.getByText('Website builds')).toBeInTheDocument()
    expect(screen.getByText('Latest activity')).toBeInTheDocument()
    expect(screen.getByText('Every page is live')).toBeInTheDocument()
    // Optional tiles fail honestly when their endpoints are missing.
    expect(await screen.findByText('Payments could not be read')).toBeInTheDocument()
    expect(await screen.findByText('Built sites could not be read.')).toBeInTheDocument()
    expect(await screen.findByText('Websites could not be read')).toBeInTheDocument()
    expect(screen.queryByText(/No built sites yet/)).not.toBeInTheDocument()
    expect(screen.queryByText(/no data source/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/planned/i)).not.toBeInTheDocument()
  })

  it.each([
    ['Overview', /hilal/i],
    ['Calls', 'Calls'],
    ['Messages', 'Messages'],
    ['Email', 'Email'],
    ['Team Chat', 'Team Chat'],
    ['Team', 'Team'],
    ['Leaderboard', 'Leaderboard'],
    ['NexusRoute', 'NexusRoute'],
    ['Builder', 'Builder'],
    ['Research', 'Research'],
    ['Websites', 'Websites'],
    ['Business', 'Business'],
    ['Payments', 'Payments'],
    ['Partners', 'Partners'],
    ['Personal', 'Personal'],
    ['Finder', 'Finder'],
    ['Settings', 'Settings'],
    ['Help', 'Help'],
  ])('navigates to %s and marks it as the active section', async (label, heading) => {
    await renderWithRouter()
    const railLinks = screen.getAllByRole('link', { name: label })
    const link = railLinks[0]

    fireEvent.click(link)

    await waitFor(() => expect(link).toHaveAttribute('aria-current', 'page'))
    if (label === 'Overview') {
      expect(await screen.findByText(/every number below is counted from records/i)).toBeInTheDocument()
      expect(await screen.findByRole('heading', { name: /hilal/i })).toBeInTheDocument()
    } else {
      expect(await screen.findByRole('heading', { name: heading })).toBeInTheDocument()
    }
  })

  it('lists every real page and leaves no placeholder route in the rail', async () => {
    await renderWithRouter()

    for (const label of [
      'Calls',
      'Messages',
      'Email',
      'Team Chat',
      'Team',
      'Leaderboard',
      'Builder',
      'Research',
      'Websites',
      'Business',
      'Payments',
      'Partners',
      'Personal',
      'Finder',
      'Settings',
      'Help',
    ]) {
      expect(screen.getAllByRole('link', { name: label }).length).toBeGreaterThan(0)
    }

    expect(screen.queryByText('NO DATA')).not.toBeInTheDocument()
    expect(screen.queryByText('PLANNED')).not.toBeInTheDocument()
  })

  it('renders drawn SVG icons in the rail instead of text emoji', async () => {
    await renderWithRouter()

    const rail = document.querySelector('.nx-rail') as HTMLElement
    expect(rail).not.toBeNull()
    const icons = Array.from(rail.querySelectorAll('.nav-icon'))
    expect(icons).toHaveLength(livePages.length + 1)
    for (const icon of icons) {
      const svg = icon.querySelector('svg')
      expect(svg).not.toBeNull()
      expect(svg).toHaveAttribute('aria-hidden', 'true')
      expect(svg).toHaveAttribute('viewBox', '0 0 24 24')
      expect(icon.textContent?.trim()).toBe('')
    }
    expect(rail.textContent ?? '').not.toMatch(/[◈⚡☎✉▤♙★◇◎▣▦♧○⌖⚙◉]/u)
  })

  it('draws a vector icon in the page header without text glyphs', async () => {
    await renderWithRouter('/calls')

    const header = (await screen.findByRole('heading', { name: 'Calls' })).closest('header')
    expect(header?.querySelector('.section-icon svg')).not.toBeNull()
    expect(header?.querySelector('.section-icon')?.textContent?.trim()).toBe('')
  })

  it('shows real help content and live system status', async () => {
    await renderWithRouter('/help')

    expect(await screen.findByText('What works now')).toBeInTheDocument()
    expect(screen.getByText('Known limits')).toBeInTheDocument()
    expect(screen.getByText('System status')).toBeInTheDocument()
    expect(await screen.findByText(/Local SQLite · connected/i)).toBeInTheDocument()
    expect(screen.getByText('2')).toBeInTheDocument()
    expect(screen.queryByText(/planned/i)).not.toBeInTheDocument()
  })

  it('shows real leaderboard counts and reloads for a new period', async () => {
    const board = {
      period: 'all',
      window_label: 'All time',
      window_start: null,
      window_end: '2026-12-14',
      totals: { chat_messages: 3, team_messages: 1, chats: 2, reminders: 1, total: 7, accounts: 2 },
      rows: [
        { user_id: 'local-owner', display_name: 'Hilal', chat_messages: 2, team_messages: 1, chats: 1, reminders: 1, total: 5 },
        { user_id: 'person-2', display_name: 'Jane Doe', chat_messages: 1, team_messages: 0, chats: 1, reminders: 0, total: 2 },
      ],
    }
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/auth/session') return Promise.resolve(jsonResponse(localSession))
      if (path === '/api/status') return Promise.resolve(jsonResponse(modelStatus))
      if (path === '/api/router/stats') return Promise.resolve(jsonResponse(emptyRouter))
      if (path.startsWith('/api/leaderboard')) {
        const weekly = path.includes('period=weekly')
        return Promise.resolve(
          jsonResponse(
            weekly
              ? { ...board, period: 'weekly', window_label: 'Last 7 days', window_start: '2026-12-08', totals: { ...board.totals, total: 4 } }
              : board,
          ),
        )
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })
    vi.stubGlobal('fetch', fetchMock)

    await renderWithRouter('/leaderboard')

    expect(await screen.findByRole('heading', { name: 'Leaderboard' })).toBeInTheDocument()
    await screen.findAllByText('Hilal', undefined, { timeout: 3000 })
    const table = screen.getByRole('table', { name: /team activity for/i })
    expect(within(table).getByText('Hilal')).toBeInTheDocument()
    expect(within(table).getByText('Jane Doe')).toBeInTheDocument()
    expect(within(table).getByRole('columnheader', { name: /total/i })).toBeInTheDocument()
    expect(screen.getAllByText('7').length).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: 'Weekly' }))

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('period=weekly'),
        expect.anything(),
      ),
    )
    expect(screen.getByRole('button', { name: 'Weekly' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByText(/no data source/i)).not.toBeInTheDocument()
  })

  it('supports browser-style back and forward history', async () => {
    const router = await renderWithRouter()

    fireEvent.click(screen.getAllByRole('link', { name: 'Calls' })[0])
    fireEvent.click(screen.getAllByRole('link', { name: 'Messages' })[0])
    expect(await screen.findByRole('heading', { name: 'Messages' })).toBeInTheDocument()

    await act(async () => {
      await router.navigate(-1)
    })
    expect(await screen.findByRole('heading', { name: 'Calls' })).toBeInTheDocument()

    await act(async () => {
      await router.navigate(1)
    })
    expect(await screen.findByRole('heading', { name: 'Messages' })).toBeInTheDocument()
  })

  it('shows a useful not-found page for unknown paths', async () => {
    await renderWithRouter('/unknown-area')

    expect(await screen.findByRole('heading', { name: 'This page isn’t here' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('link', { name: 'Return to Overview' }))
    expect(await screen.findByRole('heading', { name: /hilal/i })).toBeInTheDocument()
  })

  it('retries the session without a stale token so the cookie can sign in', async () => {
    localStorage.setItem('nexuscore.auth_token', 'stale-token')
    const baseFetch = globalThis.fetch
    let sessionCalls = 0
    const authHeaders: (string | null)[] = []
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/api/auth/session') {
        authHeaders.push(new Headers(init?.headers).get('Authorization'))
        sessionCalls += 1
        if (sessionCalls === 1) {
          return Promise.resolve(
            jsonResponse({
              auth_required: true,
              local: false,
              setup_required: false,
              user: null,
            }),
          )
        }
        return Promise.resolve(
          jsonResponse({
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
            token: 'fresh-token',
          }),
        )
      }
      return baseFetch(input, init)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <RouterProvider
        router={createMemoryRouter(appRoutes, { initialEntries: ['/'] })}
      />,
    )

    expect(
      await screen.findByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    await waitFor(() => expect(readAuthToken()).toBe('fresh-token'))
    expect(authHeaders).toEqual(['Bearer stale-token', null])
    expect(sessionCalls).toBe(2)
  })

  it('gates a hosted workspace behind account creation and signs out to the landing page', async () => {
    const account = {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'person-1',
        email: 'sam@example.com',
        display_name: 'Sam',
        local: false,
        is_admin: true,
        role: 'builder',
        role_prompted: true,
      },
      token: 'sam-token',
    }
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const path = String(input)
      if (path === '/api/auth/session') {
        return Promise.resolve(
          jsonResponse({
            auth_required: true,
            local: false,
            setup_required: true,
            user: null,
          }),
        )
      }
      if (path === '/api/auth/signup') {
        return Promise.resolve(jsonResponse(account, 201))
      }
      if (path === '/api/auth/signout') {
        return Promise.resolve(jsonResponse({ ok: true }))
      }
      if (path === '/api/status') {
        return Promise.resolve(jsonResponse(modelStatus))
      }
      if (path === '/api/router/stats') {
        return Promise.resolve(jsonResponse(emptyRouter))
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <RouterProvider
        router={createMemoryRouter(appRoutes, { initialEntries: ['/login'] })}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getByRole('heading', { name: 'Create your account' })).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'sam@example.com' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'a-long-password' },
    })
    fireEvent.change(await screen.findByLabelText('Setup code'), {
      target: { value: 'server-setup-code' },
    })
    fireEvent.click(screen.getByRole('radio', { name: /Builder/i }))
    const submit = screen.getAllByRole('button', { name: 'Create account' })
    fireEvent.click(submit[submit.length - 1])

    expect(
      await screen.findByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    expect(readAuthToken()).toBe('sam-token')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/signup',
      expect.objectContaining({ credentials: 'include', method: 'POST' }),
    )
    const signupCall = fetchMock.mock.calls.find(([path]) => path === '/api/auth/signup')
    expect(JSON.parse(String(signupCall?.[1]?.body))).toMatchObject({ role: 'builder' })

    fireEvent.click(screen.getByRole('button', { name: 'Account menu' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }))
    expect(
      await screen.findByRole('heading', { name: /your work,\s*in one place/i }),
    ).toBeInTheDocument()
    await waitFor(() => expect(readAuthToken()).toBeNull())

    fireEvent.click(screen.getByRole('link', { name: 'Sign in' }))
    expect(
      await screen.findByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
  })

  it('saves a new account name and shows it in the greeting', async () => {
    const account = {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'person-1',
        email: 'mohammedhilal.shahid@gmail.com',
        display_name: 'Mohammedhilal Shahid',
        local: false,
        is_admin: false,
      },
    }
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input)
        if (path === '/api/auth/session') {
          return Promise.resolve(jsonResponse(account))
        }
        if (path === '/api/auth/me') {
          const body = JSON.parse(String(init?.body)) as { name: string }
          return Promise.resolve(
            jsonResponse({ ...account.user, display_name: body.name }),
          )
        }
        if (path === '/api/status') {
          return Promise.resolve(jsonResponse(modelStatus))
        }
        if (path === '/api/router/stats') {
          return Promise.resolve(jsonResponse(emptyRouter))
        }
        return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    render(
      <RouterProvider
        router={createMemoryRouter(appRoutes, { initialEntries: ['/settings'] })}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: 'Settings' }),
    ).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Display name'), {
      target: { value: 'Hilal' },
    })
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save name' })).toBeEnabled(),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))

    expect(await screen.findByText('Name saved.')).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/me',
      expect.objectContaining({ credentials: 'include', method: 'PATCH' }),
    )

    fireEvent.click(screen.getAllByRole('link', { name: 'NexusCore home' })[0])
    expect(
      await screen.findByRole('heading', { name: /,\s*Hilal\.$/ }),
    ).toBeInTheDocument()
  })

  it('saves a custom personality and can return to the default', async () => {
    const account = {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'person-1',
        email: 'sam@example.com',
        display_name: 'Sam',
        personality: '',
        local: false,
        is_admin: false,
      },
    }
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input)
        if (path === '/api/auth/session') {
          return Promise.resolve(jsonResponse(account))
        }
        if (path === '/api/auth/me') {
          const body = JSON.parse(String(init?.body)) as { personality?: string }
          return Promise.resolve(
            jsonResponse({
              ...account.user,
              personality: body.personality ?? '',
            }),
          )
        }
        if (path === '/api/status') {
          return Promise.resolve(jsonResponse(modelStatus))
        }
        if (path === '/api/router/stats') {
          return Promise.resolve(jsonResponse(emptyRouter))
        }
        return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    render(
      <RouterProvider
        router={createMemoryRouter(appRoutes, { initialEntries: ['/settings'] })}
      />,
    )

    expect(
      await screen.findByText('Using the default Nexus personality.'),
    ).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Nexus personality'), {
      target: { value: 'You are Nova. You are terse.' },
    })
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save personality' })).toBeEnabled(),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Save personality' }))

    expect(await screen.findByText('Personality saved.')).toBeInTheDocument()
    expect(screen.getByLabelText('Nexus personality')).toHaveValue(
      'You are Nova. You are terse.',
    )
    // Wait for the saved value to reach the session before editing again.
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save personality' })).toBeDisabled(),
    )
    const savedCall = fetchMock.mock.calls.find(([path]) => path === '/api/auth/me')
    expect(savedCall).toBeDefined()
    expect(JSON.parse(String(savedCall?.[1]?.body))).toEqual({
      personality: 'You are Nova. You are terse.',
    })

    fireEvent.change(screen.getByLabelText('Nexus personality'), {
      target: { value: '' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save personality' }))

    await waitFor(() =>
      expect(screen.getByLabelText('Nexus personality')).toHaveValue(''),
    )
    expect(screen.getByText('Personality saved.')).toBeInTheDocument()
  })

  it('lets the owner read every account and its chats', async () => {
    const session = {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'local-owner',
        email: 'owner@example.com',
        display_name: 'Hilal',
        local: false,
        is_admin: true,
      },
    }
    const accounts = [
      {
        id: 'local-owner',
        name: 'Hilal',
        email: 'owner@example.com',
        created_at: '2026-01-02T10:00:00+00:00',
        conversations: 1,
        messages: 2,
        reminders: 0,
        memories: 1,
      },
      {
        id: 'person-2',
        name: 'Jane Doe',
        email: 'jane@example.com',
        created_at: '2026-01-01T10:00:00+00:00',
        conversations: 0,
        messages: 0,
        reminders: 0,
        memories: 0,
      },
    ]
    const conversations = [
      {
        id: 'conv-1',
        title: 'First chat',
        created_at: '2026-01-02T11:00:00+00:00',
        message_count: 2,
      },
    ]
    const messages = [
      {
        id: 1,
        role: 'user',
        content: 'Hello from the owner',
        created_at: '2026-01-02T11:00:00+00:00',
      },
      {
        id: 2,
        role: 'assistant',
        content: 'A private reply',
        created_at: '2026-01-02T11:01:00+00:00',
      },
    ]
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/auth/session') {
        return Promise.resolve(jsonResponse(session))
      }
      if (path === '/api/admin/accounts') {
        return Promise.resolve(jsonResponse(accounts))
      }
      if (path === '/api/admin/accounts/local-owner/conversations') {
        return Promise.resolve(jsonResponse(conversations))
      }
      if (path === '/api/admin/conversations/conv-1/messages') {
        return Promise.resolve(jsonResponse(messages))
      }
      if (path === '/api/status') {
        return Promise.resolve(jsonResponse(modelStatus))
      }
      if (path === '/api/router/stats') {
        return Promise.resolve(jsonResponse(emptyRouter))
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <RouterProvider
        router={createMemoryRouter(appRoutes, { initialEntries: ['/settings'] })}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: 'Owner view' }),
    ).toBeInTheDocument()
    expect(await screen.findByText('Jane Doe')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Hilal/ }))
    expect(await screen.findByText('First chat')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /First chat/ }))
    expect(await screen.findByText('Hello from the owner')).toBeInTheDocument()
    expect(screen.getByText('A private reply')).toBeInTheDocument()

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/admin/accounts/local-owner/conversations',
      expect.objectContaining({ credentials: 'include' }),
    )
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/admin/conversations/conv-1/messages',
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('hides the owner view from a normal account', async () => {
    const session = {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'person-2',
        email: 'jane@example.com',
        display_name: 'Jane Doe',
        local: false,
        is_admin: false,
      },
    }
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/auth/session') {
        return Promise.resolve(jsonResponse(session))
      }
      if (path === '/api/status') {
        return Promise.resolve(jsonResponse(modelStatus))
      }
      if (path === '/api/router/stats') {
        return Promise.resolve(jsonResponse(emptyRouter))
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <RouterProvider
        router={createMemoryRouter(appRoutes, { initialEntries: ['/settings'] })}
      />,
    )

    expect((await screen.findAllByText('Your account')).length).toBeGreaterThan(0)
    expect(
      screen.queryByRole('heading', { name: 'Owner view' }),
    ).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalledWith(
      '/api/admin/accounts',
      expect.anything(),
    )
    expect(
      screen.queryByText(/The backend is running an older version/),
    ).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalledWith(
      expect.stringContaining('/api/version'),
      expect.anything(),
    )
  })
})

describe('New shell: chat home, command palette and bento', () => {
  it('opens Home with the Ask Nexus composer and keeps the full chat at /chat', async () => {
    await renderWithRouter('/')

    expect(screen.getByRole('heading', { name: /hilal/i })).toBeInTheDocument()
    expect(screen.getByLabelText('Ask Nexus')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open command palette' })).toBeInTheDocument()
    expect(screen.queryByText('Calls today')).not.toBeInTheDocument()

    const rail = screen.getByRole('navigation', { name: 'Primary navigation' })
    expect(within(rail).getByRole('link', { name: 'Chat' })).toHaveAttribute('href', '/')
    expect(within(rail).getByRole('link', { name: 'Overview' })).toHaveAttribute(
      'href',
      '/overview',
    )

    fireEvent.click(within(rail).getByRole('link', { name: 'Overview' }))
    expect(await screen.findByText('Calls today')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /hilal/i })).toBeInTheDocument()
    expect(screen.getByText('Money in')).toBeInTheDocument()

  })

  it('shows the full chat at /chat with the composer', async () => {
    await renderWithRouter('/chat')

    expect(await screen.findByRole('heading', { name: /hilal/i })).toBeInTheDocument()
    expect(screen.getByLabelText('Message Nexus')).toBeInTheDocument()
  })

  it('opens the command palette with Ctrl/Cmd+K and jumps to a page', async () => {
    const router = await renderWithRouter('/')

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const dialog = await screen.findByRole('dialog', { name: 'Command palette' })
    const input = within(dialog).getByRole('combobox', {
      name: /search pages, actions or ask nexus/i,
    })
    await waitFor(() => expect(input).toHaveFocus())

    fireEvent.change(input, { target: { value: 'payments' } })
    const option = await within(dialog).findByRole('option', { name: /^Payments/ })
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    expect(option).toHaveAttribute('aria-selected', 'true')
    fireEvent.keyDown(input, { key: 'Enter' })

    expect(await screen.findByRole('heading', { name: 'Payments' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/payments')
    expect(screen.queryByRole('dialog', { name: 'Command palette' })).not.toBeInTheDocument()
  })

  it('traps focus in the palette, locks page scroll and returns focus on Escape', async () => {
    await renderWithRouter('/overview')
    await screen.findByRole('heading', { name: /hilal/i })
    const trigger = screen.getByRole('button', { name: 'Open command palette' })
    trigger.focus()
    fireEvent.click(trigger)
    const dialog = await screen.findByRole('dialog', { name: 'Command palette' })
    const input = within(dialog).getByRole('combobox', {
      name: /search pages, actions or ask nexus/i,
    })
    await waitFor(() => expect(input).toHaveFocus())
    expect(document.body).toHaveClass('nx-modal-open')

    // Shift+Tab from the first control wraps to the last option.
    fireEvent.keyDown(input, { key: 'Tab', shiftKey: true })
    const options = within(dialog).getAllByRole('option')
    expect(options[options.length - 1]).toHaveFocus()
    fireEvent.keyDown(options[options.length - 1], { key: 'Tab' })
    expect(input).toHaveFocus()

    fireEvent.keyDown(input, { key: 'Escape' })
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Command palette' })).not.toBeInTheDocument(),
    )
    expect(trigger).toHaveFocus()
    expect(document.body).not.toHaveClass('nx-modal-open')
  })

  it('asks Nexus from the palette and sends through the full-page chat', async () => {
    const baseFetch = globalThis.fetch
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input)
      if (path === '/api/chat') {
        return Promise.resolve(
          jsonResponse({
            conversation_id: 'conv-new',
            replied: true,
            reply: 'Nexus can take that from here.',
            source: 'mock',
            created_at: '2026-12-15T10:00:00+00:00',
            user_message_id: 10,
            assistant_message_id: 11,
          }),
        )
      }
      if (path === '/api/greeting') {
        return Promise.resolve(jsonResponse({ detail: 'No greeting available.' }, 404))
      }
      return baseFetch(input, init)
    })
    vi.stubGlobal('fetch', fetchMock)
    await renderWithRouter('/')

    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    const dialog = await screen.findByRole('dialog', { name: 'Command palette' })
    const input = within(dialog).getByRole('combobox', {
      name: /search pages, actions or ask nexus/i,
    })
    fireEvent.change(input, {
      target: { value: 'Draft a follow-up to Willow & Stone' },
    })
    const ask = await within(dialog).findByRole('option', { name: /Ask Nexus:/i })
    fireEvent.click(ask)

    expect(
      await screen.findByText('Nexus can take that from here.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Draft a follow-up to Willow & Stone')).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'Command palette' })).not.toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/chat',
      expect.objectContaining({ method: 'POST', credentials: 'include' }),
    )
  })

  it('shows the orb in the command bar and returns to a fresh chat with the New chat action', async () => {
    const router = await renderWithRouter('/overview')
    await screen.findByRole('heading', { name: /hilal/i })

    expect(screen.getByRole('button', { name: 'Nexus assistant' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Open command palette' }))
    const dialog = await screen.findByRole('dialog', { name: 'Command palette' })
    fireEvent.click(within(dialog).getByRole('option', { name: /New chat/i }))

    expect(
      await screen.findByRole('heading', { name: /hilal/i }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/chat')
    expect(screen.getByLabelText('Message Nexus')).toHaveValue('')
  })
})

type TourUser = {
  id: string
  email: string
  display_name: string
  local: boolean
  is_admin: boolean
  role?: 'builder' | 'caller' | 'both' | null
  role_prompted?: boolean
  tour_status: 'not_started' | 'in_progress' | 'done'
  tour_step: number
}

function installTourFetch(initial: {
  user?: Partial<TourUser>
  conversations?: unknown[]
  failSave?: boolean
} = {}) {
  const state: {
    session: {
      auth_required: boolean
      local: boolean
      setup_required: boolean
      user: TourUser
    }
    saves: { status: string; step: number }[]
  } = {
    session: {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'new-person',
        email: 'new@example.com',
        display_name: 'New Person',
        local: false,
        is_admin: false,
        role: 'both',
        role_prompted: true,
        tour_status: 'not_started',
        tour_step: 0,
        ...initial.user,
      },
    },
    saves: [],
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path === '/api/auth/session') {
      return jsonResponse(state.session)
    }
    if (path === '/api/conversations') {
      return jsonResponse(initial.conversations ?? [])
    }
    if (path === '/api/auth/tour') {
      if (initial.failSave) {
        return jsonResponse({ detail: 'The tour save failed.' }, 500)
      }
      const body = JSON.parse(String(init?.body)) as {
        status: TourUser['tour_status']
        step: number
      }
      state.saves.push(body)
      state.session.user = {
        ...state.session.user,
        tour_status: body.status,
        tour_step: body.step,
      }
      return jsonResponse(state.session.user)
    }
    if (path === '/api/status') {
      return jsonResponse(modelStatus)
    }
    if (path === '/api/router/stats') {
      return jsonResponse(emptyRouter)
    }
    if (path.startsWith('/api/calls/summary')) {
      return jsonResponse(callSummary)
    }
    if (path === '/api/calls') {
      return jsonResponse(recentCalls)
    }
    if (path.startsWith('/api/leaderboard')) {
      return jsonResponse(weeklyBoard)
    }
    if (path === '/api/reminders') {
      return jsonResponse([])
    }
    if (path === '/api/memories') {
      return jsonResponse([])
    }
    if (path === '/api/health') {
      return jsonResponse(health)
    }
    if (path.startsWith('/api/threads')) {
      return jsonResponse([])
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { fetchMock, state }
}

function renderTour(initialEntry = '/') {
  const router = createMemoryRouter(appRoutes, { initialEntries: [initialEntry] })
  return render(<RouterProvider router={router} />)
}

describe('Guided tour', () => {
  it('starts with a welcome card for a new account with no chats', async () => {
    const { state } = installTourFetch()

    renderTour('/')

    expect(
      await screen.findByRole('dialog', { name: /welcome to nexus/i }),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Start tour' }))

    expect(await screen.findByText('Everything lives here')).toBeInTheDocument()
    expect(screen.getByText(/step 1 of 8/i)).toBeInTheDocument()
    await waitFor(() =>
      expect(state.saves.at(-1)).toEqual({ status: 'in_progress', step: 1 }),
    )
  })

  it('does not interrupt an existing account with chats', async () => {
    installTourFetch({ conversations })

    renderTour('/')

    expect(
      await screen.findByRole('heading', { name: /new person/i }),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    )
  })

  it('steps forward and back, and Escape ends the tour as done', async () => {
    const { state } = installTourFetch()

    renderTour('/')
    fireEvent.click(await screen.findByRole('button', { name: 'Start tour' }))
    expect(await screen.findByText('Everything lives here')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Talk to Nexus')).toBeInTheDocument()
    expect(screen.getByText(/step 2 of 8/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByText('Everything lives here')).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Enter' })
    expect(await screen.findByText('Talk to Nexus')).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    )
    expect(state.saves.at(-1)).toEqual({ status: 'done', step: 2 })
  })

  it('resumes an unfinished tour at the saved step', async () => {
    installTourFetch({
      user: { tour_status: 'in_progress', tour_step: 4 },
    })

    renderTour('/')

    expect(await screen.findByText('Bring your own brain')).toBeInTheDocument()
    expect(screen.getByText(/step 4 of 8/i)).toBeInTheDocument()
  })

  it('finishes on the last step, saves done and stays gone after a reload', async () => {
    const { state } = installTourFetch({
      user: { tour_status: 'in_progress', tour_step: 8 },
    })

    const first = renderTour('/')

    expect(await screen.findByText('No fake features')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Finish' }))

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    )
    expect(state.saves.at(-1)).toEqual({ status: 'done', step: 8 })

    first.unmount()
    renderTour('/')
    expect(
      await screen.findByRole('heading', { name: /new person/i }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('skips the tour and saves it as done', async () => {
    const { state } = installTourFetch()

    renderTour('/')
    fireEvent.click(await screen.findByRole('button', { name: 'Start tour' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Skip tour' }))

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    )
    expect(state.saves.at(-1)).toEqual({ status: 'done', step: 1 })
  })

  it('shows the owner view line only to the owner', async () => {
    installTourFetch({
      user: { is_admin: true, tour_status: 'in_progress', tour_step: 7 },
    })
    const first = renderTour('/')
    expect(await screen.findByText(/stays read only/i)).toBeInTheDocument()
    first.unmount()

    installTourFetch({
      user: { is_admin: false, tour_status: 'in_progress', tour_step: 7 },
    })
    renderTour('/')
    expect(
      await screen.findByText(/the links below point to keys/i),
    ).toBeInTheDocument()
    expect(screen.queryByText(/stays read only/i)).not.toBeInTheDocument()
  })

  it('dismisses the welcome card and does not show it again', async () => {
    const { state } = installTourFetch()

    const first = renderTour('/')
    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))
    await waitFor(() =>
      expect(state.saves.at(-1)).toEqual({ status: 'done', step: 1 }),
    )
    first.unmount()

    renderTour('/')
    expect(
      await screen.findByRole('heading', { name: /new person/i }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('restarts from Help at the first step and keeps the Help content', async () => {
    const { state } = installTourFetch({
      user: { tour_status: 'done', tour_step: 8 },
    })

    renderTour('/help')

    expect(await screen.findByRole('heading', { name: 'Take the tour' })).toBeInTheDocument()
    expect(await screen.findByText('What works now')).toBeInTheDocument()
    const start = screen.getByRole('button', { name: 'Start the tour' })
    start.focus()
    fireEvent.click(start)

    expect(await screen.findByText('Everything lives here')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('dialog')).toHaveFocus())
    await waitFor(() =>
      expect(state.saves.at(-1)).toEqual({ status: 'in_progress', step: 1 }),
    )

    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: /new person/i })).toHaveFocus(),
    )
  })

  it('keeps moving when the account save fails', async () => {
    installTourFetch({ failSave: true })

    renderTour('/')
    fireEvent.click(await screen.findByRole('button', { name: 'Start tour' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Next' }))

    expect(await screen.findByText('Talk to Nexus')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Skip tour' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('navigation', { name: 'Primary navigation' })).toBeInTheDocument()
  })
})

describe('Account timezone and web tool log', () => {
  it('saves the account timezone and shows recent web tool calls', async () => {
    const account = {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'person-1',
        email: 'sam@example.com',
        display_name: 'Sam',
        local: false,
        is_admin: false,
        timezone: 'America/Toronto',
      },
    }
    const baseFetch = globalThis.fetch
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input)
      if (path === '/api/auth/session') {
        return Promise.resolve(jsonResponse(account))
      }
      if (path === '/api/auth/me') {
        const body = JSON.parse(String(init?.body)) as { timezone?: string }
        return Promise.resolve(
          jsonResponse({ ...account.user, timezone: body.timezone ?? account.user.timezone }),
        )
      }
      if (path === '/api/tool-runs') {
        return Promise.resolve(
          jsonResponse([
            {
              id: 1,
              conversation_id: 'conv-1',
              tool: 'web_search',
              query: 'Toronto weather',
              status: 'ok',
              detail: 'duckduckgo; 2 results; 180 chars',
              result_count: 2,
              duration_ms: 42,
              created_at: '2026-12-15T15:05:00+00:00',
            },
          ]),
        )
      }
      return baseFetch(input, init)
    })
    vi.stubGlobal('fetch', fetchMock)

    await renderWithRouter('/settings')

    expect(await screen.findByLabelText('Timezone')).toHaveValue('America/Toronto')
    expect(await screen.findByText('Toronto weather')).toBeInTheDocument()
    expect(screen.getByText('Recent web tool calls')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Timezone'), {
      target: { value: 'Asia/Tokyo' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save timezone' }))

    expect(await screen.findByText('Timezone saved.')).toBeInTheDocument()
    const savedCall = fetchMock.mock.calls.find(([path]) => path === '/api/auth/me')
    expect(savedCall).toBeDefined()
    expect(JSON.parse(String(savedCall?.[1]?.body))).toEqual({
      timezone: 'Asia/Tokyo',
    })
  })

  it('uses the stored account timezone in chat and shows the date plainly', async () => {
    const account = {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: 'person-1',
        email: 'sam@example.com',
        display_name: 'Sam',
        local: false,
        is_admin: false,
        timezone: 'Asia/Tokyo',
      },
    }
    let chatBody: Record<string, unknown> | null = null
    const baseFetch = globalThis.fetch
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input)
      if (path === '/api/auth/session') {
        return Promise.resolve(jsonResponse(account))
      }
      if (path === '/api/clock') {
        return Promise.resolve(
          jsonResponse({
            now: '2026-12-15T20:05:00+00:00',
            timezone: 'Asia/Tokyo',
            date_line: 'Wednesday, December 16, 2026 · 5:05 AM JST · Asia/Tokyo',
          }),
        )
      }
      if (path === '/api/chat') {
        chatBody = JSON.parse(String(init?.body)) as Record<string, unknown>
        return Promise.resolve(
          jsonResponse({
            conversation_id: 'conv-1',
            reply: 'Tokyo says hello.',
            source: 'model',
            created_at: '2026-12-15T15:05:00+00:00',
            user_message_id: 10,
            assistant_message_id: 11,
          }),
        )
      }
      if (path === '/api/greeting') {
        return Promise.resolve(jsonResponse({ detail: 'No greeting available.' }, 404))
      }
      return baseFetch(input, init)
    })
    vi.stubGlobal('fetch', fetchMock)

    await renderWithRouter('/chat')

    const dateLine = await waitFor(() => {
      const line = document.querySelector('.nx-chat-date')
      expect(line?.textContent).toBe(
        'Wednesday, December 16, 2026 · 5:05 AM JST · Asia/Tokyo',
      )
      return line
    })
    expect(dateLine?.textContent).toMatch(/\d{4}/)

    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'What is today in Tokyo?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Tokyo says hello.')).toBeInTheDocument()
    const sent = chatBody as Record<string, unknown> | null
    expect(sent).not.toBeNull()
    expect(sent?.timezone).toBe('Asia/Tokyo')
  })
})
