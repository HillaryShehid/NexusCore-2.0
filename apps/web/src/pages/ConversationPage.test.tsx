import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConversationPage from './ConversationPage'
import { resetConversationCache, type Conversation } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const conversation: Conversation = {
  id: 'conv-1',
  title: 'Roof plan',
  created_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:05:00+00:00',
  messages: [
    {
      id: 1,
      role: 'user',
      content: 'The client approved the quote.',
      source: null,
      created_at: '2026-12-14T10:00:00+00:00',
    },
    {
      id: 2,
      role: 'assistant',
      content: 'Good. I saved the next step.',
      source: 'model',
      created_at: '2026-12-14T10:05:00+00:00',
    },
  ],
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/conversations/conv-1']}>
      <Routes>
        <Route path="/conversations/:conversationId" element={<ConversationPage />} />
      </Routes>
    </MemoryRouter>,
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  resetConversationCache()
})

describe('Conversation detail page', () => {
  it('fetches the whole conversation, including messages, in one request', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input) === '/api/conversations/conv-1') {
        return jsonResponse(conversation)
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    renderPage()

    expect(await screen.findByText('Roof plan')).toBeInTheDocument()
    expect(screen.getByText('The client approved the quote.')).toBeInTheDocument()
    expect(screen.getByText('Good. I saved the next step.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to Finder' })).toHaveAttribute(
      'href',
      '/finder',
    )
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/conversations/conv-1')
  })

  it('opens a just-viewed conversation from cache without another request', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(conversation))
    vi.stubGlobal('fetch', fetchMock)

    const first = renderPage()
    expect(await screen.findByText('The client approved the quote.')).toBeInTheDocument()
    first.unmount()

    renderPage()
    expect(await screen.findByText('The client approved the quote.')).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('shows an honest missing state when the conversation is not available', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Conversation not found.' }, 404)),
    )

    renderPage()

    expect(await screen.findByText('Conversation not found.')).toBeInTheDocument()
    expect(screen.getByText(/not in this account/)).toBeInTheDocument()
  })
})
