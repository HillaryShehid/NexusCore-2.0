import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import FinderPage from './FinderPage'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function installFetch(result: unknown) {
  const requests: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      requests.push(url)
      if (url.startsWith('/api/finder?q=')) return jsonResponse(result)
      return jsonResponse({ detail: 'Not found' }, 404)
    }),
  )
  return requests
}

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderPage() {
  return render(
    <MemoryRouter>
      <FinderPage />
    </MemoryRouter>,
  )
}

describe('Finder page', () => {
  it('shows the empty state before a search runs', () => {
    installFetch({ query: '', groups: [] })
    renderPage()

    expect(screen.getByText('Nothing searched yet')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Search' })).toBeDisabled()
  })

  it('groups results by type and links each item to its page', async () => {
    const requests = installFetch({
      query: 'roof',
      groups: [
        {
          type: 'conversation',
          label: 'Conversations',
          items: [
            {
              id: 'conv-1',
              title: 'Roof plan',
              detail: 'The client approved the quote.',
              path: '/conversations/conv-1',
            },
          ],
        },
        {
          type: 'note',
          label: 'Personal notes',
          items: [
            {
              id: 'note-1',
              title: 'Roof colours',
              detail: 'Charcoal and slate.',
              path: '/personal#note-note-1',
            },
          ],
        },
      ],
    })
    renderPage()

    fireEvent.change(screen.getByLabelText('Search'), {
      target: { value: 'roof' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))

    expect(await screen.findByText('Results for “roof”')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Conversations' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Personal notes' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Roof plan/i })).toHaveAttribute(
      'href',
      '/conversations/conv-1',
    )
    expect(screen.getByRole('link', { name: /Roof colours/i })).toHaveAttribute(
      'href',
      '/personal#note-note-1',
    )
    expect(requests).toContain('/api/finder?q=roof')
  })

  it('shows a no-results state for a real search with no matches', async () => {
    installFetch({ query: 'nothing', groups: [] })
    renderPage()

    fireEvent.change(screen.getByLabelText('Search'), {
      target: { value: 'nothing' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))

    expect(await screen.findByText('No matches')).toBeInTheDocument()
    expect(screen.getByText(/Nothing in your saved records/)).toBeInTheDocument()
  })
})
