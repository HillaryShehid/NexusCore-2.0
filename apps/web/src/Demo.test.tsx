import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { appRoutes } from './App'
import { leaveDemoMode } from './lib/api'
import { setStorageScope } from './lib/storage'
import { resetModelStatus } from './lib/useModelStatus'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi.fn(() => Promise.reject(new Error('Demo mode must not call fetch.')))
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup()
  leaveDemoMode()
  setStorageScope(null)
  resetModelStatus()
  localStorage.clear()
  vi.unstubAllGlobals()
})

function renderAt(entry: string) {
  const router = createMemoryRouter(appRoutes, { initialEntries: [entry] })
  const view = render(<RouterProvider router={router} />)
  return { router, ...view }
}

describe('public /demo route', () => {
  it('renders the full shell, a quiet demo pill and bundled data without sign-in or network calls', async () => {
    localStorage.setItem('nexuscore.auth_token', 'real-session-token')
    localStorage.setItem('nexuscore.reminder_voice', 'on')

    renderAt('/demo')

    const demoLabel = await screen.findByText('Demo — sample data')
    expect(demoLabel).toHaveClass('demo-pill-long')
    expect(demoLabel.closest('.demo-pill')).toHaveAttribute('title', 'Demo — sample data')
    expect(demoLabel.closest('.demo-pill')?.querySelector('.demo-pill-short')).toHaveTextContent(
      'Demo',
    )
    expect(screen.queryByRole('heading', { name: 'Sign in to NexusCore' })).not.toBeInTheDocument()
    expect(
      await screen.findByRole('heading', { name: /,\s*Maya Chen\.$/ }),
    ).toBeInTheDocument()

    const rail = screen.getByRole('navigation', { name: 'Primary navigation' })
    expect(within(rail).getByRole('link', { name: 'Chat' })).toHaveAttribute('href', '/demo')
    expect(within(rail).getByRole('link', { name: 'Overview' })).toHaveAttribute(
      'href',
      '/demo/overview',
    )
    expect(within(rail).getByRole('link', { name: 'NexusRoute' })).toHaveAttribute(
      'href',
      '/demo/router',
    )
    expect(await screen.findByText('Key pool ready · 5')).toBeInTheDocument()

    const mobileNav = screen.getByRole('navigation', { name: 'Mobile navigation' })
    expect(within(mobileNav).getAllByRole('link')).toHaveLength(5)
    expect(within(mobileNav).getByRole('link', { name: 'Chat' })).toHaveAttribute(
      'href',
      '/demo',
    )
    expect(within(mobileNav).getByRole('link', { name: 'Overview' })).toHaveAttribute(
      'href',
      '/demo/overview',
    )
    expect(within(mobileNav).getByRole('link', { name: 'Calls' })).toHaveAttribute(
      'href',
      '/demo/calls',
    )
    const moreButton = within(mobileNav).getByRole('button', { name: 'More pages' })
    moreButton.focus()
    fireEvent.click(moreButton)
    const moreSheet = screen.getByRole('dialog', { name: 'All pages' })
    const closeSheet = within(moreSheet).getByRole('button', { name: 'Close more pages' })
    await waitFor(() => expect(closeSheet).toHaveFocus())
    expect(document.body).toHaveClass('nx-modal-open')
    expect(within(moreSheet).getByRole('link', { name: 'Help' })).toHaveAttribute(
      'href',
      '/demo/help',
    )
    expect(within(moreSheet).getByRole('link', { name: 'NexusRoute' })).toHaveAttribute(
      'href',
      '/demo/router',
    )
    fireEvent.click(closeSheet)
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'All pages' })).not.toBeInTheDocument(),
    )
    expect(moreButton).toHaveFocus()
    expect(document.body).not.toHaveClass('nx-modal-open')

    fireEvent.click(within(rail).getByRole('link', { name: 'Overview' }))
    expect(await screen.findByText('23 recorded in total')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /,\s*Maya Chen\.$/ })).toBeInTheDocument()

    // Links inside shared pages point under /demo too, so copy or a new tab
    // cannot leave the demo for a real route.
    await waitFor(() => {
      const internal = screen
        .getAllByRole('link')
        .map((link) => link.getAttribute('href'))
        .filter((href): href is string => href?.startsWith('/') === true)
      expect(internal.length).toBeGreaterThan(10)
      for (const href of internal) {
        expect(href).toMatch(/^\/demo(\/|$)/)
      }
    })
    expect(fetchMock).not.toHaveBeenCalled()

    // The signed-in token and real preferences are untouched.
    expect(localStorage.getItem('nexuscore.auth_token')).toBe('real-session-token')
    expect(localStorage.getItem('nexuscore.reminder_voice')).toBe('on')
    expect(localStorage.getItem('nexuscore.demo.nexuscore.auth_token')).toBeNull()
  })

  it('renders the bento overview with bundled money, builds and website counts', async () => {
    renderAt('/demo/overview')

    expect(await screen.findByText('Money in')).toBeInTheDocument()
    expect(await screen.findByText('$9,550')).toBeInTheDocument()
    expect(screen.getByText('Calls today')).toBeInTheDocument()
    expect(screen.getByText('Follow-ups due')).toBeInTheDocument()
    expect(screen.getByText('Models ready')).toBeInTheDocument()
    expect(screen.getByText('Latest activity')).toBeInTheDocument()
    expect(screen.getByText('Website builds')).toBeInTheDocument()
    expect((await screen.findAllByText('Willow & Stone Coffee')).length).toBeGreaterThan(0)
    expect(screen.getByText(/4 up · 1 down · 1 unchecked/)).toBeInTheDocument()
    expect(screen.getByText('Every page is live')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByTestId('overview-jobs-status')).toHaveTextContent(
        /1 running without the tab open/,
      ),
    )
    expect(screen.getByTestId('overview-jobs-status')).toHaveTextContent(/3 total/)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('jumps between pages from the command palette under /demo without a network call', async () => {
    const { router } = renderAt('/demo')

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const dialog = await screen.findByRole('dialog', { name: 'Command palette' })
    const input = within(dialog).getByRole('combobox', {
      name: /search pages, actions or ask nexus/i,
    })
    fireEvent.change(input, { target: { value: 'help' } })
    fireEvent.click(await within(dialog).findByRole('option', { name: /^Help/ }))

    expect(await screen.findByRole('heading', { name: 'Help' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/demo/help')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('serves /demo/ and deep links under /demo', async () => {
    const trailing = renderAt('/demo/')
    expect(await screen.findByText('Demo — sample data')).toBeInTheDocument()
    expect(
      await screen.findByRole('heading', { name: /,\s*Maya Chen\.$/ }),
    ).toBeInTheDocument()
    trailing.unmount()
    cleanup()

    const deep = renderAt('/demo/business')
    expect(await screen.findByText('Demo — sample data')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Business' })).toBeInTheDocument()
    expect(await screen.findAllByText('Willow & Stone Coffee')).not.toHaveLength(0)
    expect(deep.router.state.location.pathname).toBe('/demo/business')
    expect(screen.getAllByRole('link', { name: 'Calls' })[0]).toHaveAttribute('href', '/demo/calls')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it.each([
    ['/demo', /Willow & Stone Coffee is waiting on the wholesale quote/],
    ['/demo/overview', '23 recorded in total'],
    ['/demo/router', 'gsk_••••••••4f7a'],
    ['/demo/calls', '+1 503-555-0187'],
    ['/demo/messages', 'Yes — one line is enough.'],
    ['/demo/email', 'Your wholesale quote for 12 oz bags'],
    ['/demo/team-chat', 'Preview link is live — feedback by Friday please.'],
    ['/demo/team', 'jordan@example.com'],
    ['/demo/leaderboard', '592'],
    ['/demo/builder', 'Plan behind this build'],
    ['/demo/research', 'How should a small studio price wholesale coffee packaging?'],
    ['/demo/websites', /A warm landing page for Willow & Stone Coffee/],
    ['/demo/client-addons', 'SMS not connected yet'],
    ['/demo/business', 'Wholesale ordering page'],
    ['/demo/payments', 'Atelier Nord — brand kit'],
    ['/demo/partners', 'Approved the homepage refresh scope.'],
    ['/demo/personal', 'Ship the wholesale portal'],
    ['/demo/conversations/conv-1', /Start with your cost per bag/],
    ['/demo/settings', 'Owner view'],
    ['/demo/help', /Local SQLite · connected/],
  ])('renders bundled sample data at %s without a network call', async (path, expected) => {
    renderAt(path)

    expect((await screen.findAllByText(expected)).length).toBeGreaterThan(0)
    expect(screen.getByText('Demo — sample data')).toBeInTheDocument()
    expect(screen.queryAllByRole('alert')).toHaveLength(0)
    expect(screen.queryByText(/Demo mode does not include/)).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('searches sample records in Finder and opens a conversation under /demo', async () => {
    localStorage.setItem('nexuscore.auth_token', 'real-session-token')
    const { router } = renderAt('/demo/finder')
    expect(await screen.findByText('Demo — sample data')).toBeInTheDocument()

    fireEvent.change(await screen.findByLabelText('Search'), { target: { value: 'wholesale' } })
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))

    expect(await screen.findByText('Results for “wholesale”')).toBeInTheDocument()
    expect(screen.getByText('Willow & Stone wholesale notes')).toBeInTheDocument()
    fireEvent.click(
      screen.getByRole('link', { name: /Wholesale pricing for the roastery/ }),
    )

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Wholesale pricing for the roastery' }),
    ).toBeInTheDocument()
    expect(await screen.findByText(/Start with your cost per bag/)).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/demo/conversations/conv-1')
    expect(screen.getByText('Demo — sample data')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
    expect(localStorage.getItem('nexuscore.auth_token')).toBe('real-session-token')
  })

  it('sends an email only as a local sample change and keeps the real token', async () => {
    localStorage.setItem('nexuscore.auth_token', 'real-session-token')
    renderAt('/demo/email')

    fireEvent.click(
      await screen.findByRole('button', { name: /Your wholesale quote for 12 oz bags/ }),
    )
    expect(await screen.findByRole('heading', { name: 'Edit draft' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Send for real' }))

    expect(
      await screen.findByText('Sent. The email is now in your list as sent.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Sent email' })).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
    expect(localStorage.getItem('nexuscore.auth_token')).toBe('real-session-token')
  })

  it('updates the sample display name and keeps the greeting in the demo', async () => {
    const { router } = renderAt('/demo/settings')
    expect(await screen.findByText('Owner view')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Display name'), {
      target: { value: 'Maya Lin' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
    expect(await screen.findByText('Name saved.')).toBeInTheDocument()

    fireEvent.click(screen.getAllByRole('link', { name: 'NexusCore home' })[0])
    expect(
      await screen.findByRole('heading', { name: /,\s*Maya Lin\.$/ }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/demo')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('keeps voice, push and install prompts off, and answers Nexus in memory', async () => {
    localStorage.setItem('nexuscore.auth_token', 'real-session-token')
    renderAt('/demo')
    expect(await screen.findByText('Demo — sample data')).toBeInTheDocument()

    const installPrompt = new Event('beforeinstallprompt', { cancelable: true })
    window.dispatchEvent(installPrompt)
    expect(installPrompt.defaultPrevented).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    const panel = screen.getByLabelText('Nexus conversation')
    expect(
      await within(panel).findByText(/Willow & Stone Coffee is waiting on the wholesale quote/),
    ).toBeInTheDocument()
    expect(
      within(panel).getByText('Voice input and spoken replies are off in demo mode.'),
    ).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: 'Start voice input' })).toBeDisabled()

    fireEvent.change(within(panel).getByLabelText('Message Nexus'), {
      target: { value: 'What should I tell Willow & Stone?' },
    })
    fireEvent.click(within(panel).getByRole('button', { name: 'Send' }))
    expect(
      await within(panel).findByText(/Willow & Stone Coffee is waiting on your wholesale quote/),
    ).toBeInTheDocument()

    fireEvent.click(within(panel).getByRole('button', { name: 'Reminders (4)' }))
    const remindersView = panel
    expect(await within(remindersView).findByText(/Demo mode keeps alerts quiet/)).toBeInTheDocument()
    expect(
      within(remindersView).queryByRole('button', { name: 'Enable browser notifications' }),
    ).not.toBeInTheDocument()
    expect(
      within(remindersView).queryByRole('button', { name: 'Turn on' }),
    ).not.toBeInTheDocument()
    expect(
      within(remindersView).queryByText(/Add Nexus to your home screen/),
    ).not.toBeInTheDocument()

    expect(
      within(remindersView).getByText('Follow up with Willow & Stone about the wholesale quote'),
    ).toBeInTheDocument()
    fireEvent.click(
      within(remindersView).getByRole('button', {
        name: 'Cancel reminder: Follow up with Willow & Stone about the wholesale quote',
      }),
    )
    await waitFor(() =>
      expect(
        within(remindersView).queryByText(
          'Follow up with Willow & Stone about the wholesale quote',
        ),
      ).not.toBeInTheDocument(),
    )

    expect(fetchMock).not.toHaveBeenCalled()
    expect(localStorage.getItem('nexuscore.auth_token')).toBe('real-session-token')
    expect(localStorage.getItem('nexuscore.demo.nexuscore.conversation_id')).toBeTruthy()
    expect(localStorage.getItem('nexuscore.conversation_id')).toBeNull()
  })

  it('leaves / on the real landing page after a demo visit', async () => {
    localStorage.setItem('nexuscore.auth_token', 'real-session-token')
    renderAt('/demo')
    expect(await screen.findByText('Demo — sample data')).toBeInTheDocument()
    cleanup()

    const loginFetch = vi.fn((input: RequestInfo | URL) => {
      if (String(input) === '/api/auth/session') {
        return Promise.resolve(
          jsonResponse({
            auth_required: true,
            local: false,
            setup_required: false,
            user: null,
          }),
        )
      }
      return Promise.reject(new Error(`Unexpected request ${String(input)}`))
    })
    vi.stubGlobal('fetch', loginFetch)

    renderAt('/')

    expect(
      await screen.findByRole('heading', { name: /your work,\s*in one place/i }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Demo — sample data')).not.toBeInTheDocument()
    expect(screen.queryByText('Willow & Stone Coffee')).not.toBeInTheDocument()
    expect(loginFetch).toHaveBeenCalledWith(
      '/api/auth/session',
      expect.objectContaining({ credentials: 'include' }),
    )

    fireEvent.click(screen.getByRole('link', { name: 'Sign in' }))
    expect(
      await screen.findByRole('heading', { name: 'Sign in to NexusCore' }),
    ).toBeInTheDocument()
  })
})
