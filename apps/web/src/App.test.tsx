import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { appRoutes } from './App'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

// The shell reads the real model status; these tests keep it offline and honest.
beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/status') {
        return Promise.resolve(
          jsonResponse({
            model_connected: false,
            source: 'none',
            gateway_configured: false,
            active_keys: 0,
            total_keys: 0,
            last_provider: null,
          }),
        )
      }
      if (path === '/api/router/stats') {
        return Promise.resolve(
          jsonResponse({
            mode: 'fast',
            last_provider: null,
            total_keys: 0,
            active_keys: 0,
            total_requests: 0,
            total_tokens: 0,
            keys: [],
            providers: [],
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

function renderWithRouter(initialEntry = '/') {
  const router = createMemoryRouter(appRoutes, { initialEntries: [initialEntry] })
  render(<RouterProvider router={router} />)
  return router
}

describe('NexusCore navigation', () => {
  it('shows the command dashboard and labels planned capabilities honestly', async () => {
    renderWithRouter()

    expect(screen.getByRole('heading', { name: /hilal/i })).toBeInTheDocument()
    expect(await screen.findByText('No model connected')).toBeInTheDocument()
    expect(screen.getByText('Capabilities shown are planned, not yet available')).toBeInTheDocument()
    expect(screen.getByText(/every figure below is blank rather than invented/i)).toBeInTheDocument()
    const capabilities = screen.getByRole('region', { name: 'A dependable core, first' })
    expect(within(capabilities).getAllByText('Planned')).toHaveLength(4)
    expect(
      within(capabilities).getByRole('link', { name: /Personal workspace/ }),
    ).toBeInTheDocument()
  })

  it.each([
    ['Overview', /hilal/i],
    ['Business', 'Business workspace'],
    ['Builder', 'Builder'],
    ['Research', 'Research desk'],
    ['Personal', 'Personal workspace'],
    ['Router', 'Router & key pool'],
    ['Calls', 'Calls'],
    ['Finder Queue', 'Finder queue'],
    ['Leaderboard', 'Leaderboard'],
    ['Settings', 'Settings'],
  ])('navigates to %s and marks it as the active section', (label, heading) => {
    renderWithRouter()
    const navigation = screen.getByRole('navigation', { name: 'Primary navigation' })
    // Primary tabs live in the workspace nav; module pages live in the rails below.
    const link =
      within(navigation).queryByRole('link', { name: label }) ??
      screen.getByRole('link', { name: label })

    fireEvent.click(link)

    expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument()
    expect(link).toHaveAttribute('aria-current', 'page')
  })

  it.each([
    ['Business workspace', 'Business workspace'],
    ['Website builder', 'Builder'],
    ['Research desk', 'Research desk'],
  ])('opens the %s overview card and returns to Overview from the logo', (card, heading) => {
    renderWithRouter()

    fireEvent.click(screen.getByRole('link', { name: new RegExp(card) }))
    expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument()

    fireEvent.click(screen.getAllByRole('link', { name: 'NexusCore overview' })[0])
    expect(screen.getByRole('heading', { name: /hilal/i })).toBeInTheDocument()
  })

  it('renders each direct section route with a clear planned-feature status', () => {
    const cases = [
      ['/business', 'Business workspace', 'Business records and pipeline workflows are not implemented.'],
      ['/builder', 'Builder', 'Website generation, previews, testing, and deployment are not implemented.'],
      ['/research', 'Research desk', 'Research tools and external information sources are not connected.'],
      ['/personal', 'Personal workspace', 'Accounts, private storage, conversations, and personal memory are not implemented.'],
    ]

    for (const [path, heading, status] of cases) {
      const { unmount } = render(<RouterProvider router={createMemoryRouter(appRoutes, { initialEntries: [path] })} />)

      expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument()
      expect(screen.getByText('UI implemented · workflows planned')).toBeInTheDocument()
      expect(screen.getByText('Implemented:').parentElement).toHaveTextContent(
        'Responsive route, navigation, and workspace page',
      )
      expect(screen.getByText(status)).toBeInTheDocument()

      unmount()
    }
  })

  it('changes the leaderboard period without inventing scores', async () => {
    renderWithRouter('/leaderboard')

    expect(screen.getByRole('heading', { name: 'Leaderboard' })).toBeInTheDocument()
    expect(screen.getAllByText('All time · no data source')).toHaveLength(3)

    fireEvent.click(screen.getByRole('button', { name: 'Weekly' }))

    expect(screen.getAllByText('Weekly · no data source')).toHaveLength(3)
    expect(screen.getByRole('button', { name: 'Weekly' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/No activity has been\s+recorded yet, so no one is ranked/i)).toBeInTheDocument()
  })

  it('supports browser-style back and forward history', async () => {
    const router = renderWithRouter()
    const navigation = screen.getByRole('navigation', { name: 'Primary navigation' })

    fireEvent.click(within(navigation).getByRole('link', { name: 'Business' }))
    fireEvent.click(within(navigation).getByRole('link', { name: 'Research' }))
    expect(screen.getByRole('heading', { name: 'Research desk' })).toBeInTheDocument()

    await act(async () => {
      await router.navigate(-1)
    })
    expect(screen.getByRole('heading', { name: 'Business workspace' })).toBeInTheDocument()

    await act(async () => {
      await router.navigate(1)
    })
    expect(screen.getByRole('heading', { name: 'Research desk' })).toBeInTheDocument()
  })

  it('shows a useful not-found page for unknown paths', () => {
    renderWithRouter('/unknown-area')

    expect(screen.getByRole('heading', { name: 'This page isn’t here' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('link', { name: 'Return to Overview' }))
    expect(screen.getByRole('heading', { name: /hilal/i })).toBeInTheDocument()
  })
})
