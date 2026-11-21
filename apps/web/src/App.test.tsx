import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { appRoutes } from './App'

function renderWithRouter(initialEntry = '/') {
  const router = createMemoryRouter(appRoutes, { initialEntries: [initialEntry] })
  render(<RouterProvider router={router} />)
  return router
}

describe('NexusCore navigation', () => {
  it('shows the command dashboard and labels planned capabilities honestly', () => {
    renderWithRouter()

    expect(screen.getByRole('heading', { name: /hilal/i })).toBeInTheDocument()
    expect(screen.getByText('No model provider connected')).toBeInTheDocument()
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
  ])('navigates to %s and marks it as the active section', (label, heading) => {
    renderWithRouter()
    const navigation = screen.getByRole('navigation', { name: 'Primary navigation' })
    const link = within(navigation).getByRole('link', { name: label })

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
