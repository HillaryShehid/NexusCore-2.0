import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readStored, writeStored } from '../lib/storage'
import NexusPanel, { CONVERSATION_STORAGE_KEY } from './NexusPanel'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

beforeEach(() => {
  writeStored(CONVERSATION_STORAGE_KEY, null)
})

afterEach(() => {
  vi.unstubAllGlobals()
  writeStored(CONVERSATION_STORAGE_KEY, null)
})

describe('Nexus panel', () => {
  it('sends a message and shows the reply with its mode', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        conversation_id: 'conversation-1',
        reply: 'Placeholder reply from Nexus.',
        source: 'mock',
        created_at: '2026-11-20T12:00:00Z',
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    render(<NexusPanel />)

    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    expect(screen.getByRole('region', { name: 'Nexus conversation' })).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'Hello Nexus' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Placeholder reply from Nexus.')).toBeInTheDocument()
    expect(screen.getByText('Mock mode')).toBeInTheDocument()
    expect(readStored(CONVERSATION_STORAGE_KEY)).toBe('conversation-1')

    const [path, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(path).toBe('/api/chat')
    expect(JSON.parse(String(init.body))).toEqual({
      message: 'Hello Nexus',
      conversation_id: null,
    })
  })

  it('shows a clear error when the backend is unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('network down')))

    render(<NexusPanel />)

    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'Are you there?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Cannot reach the NexusCore backend',
    )
  })

  it('restores a stored conversation on mount', async () => {
    writeStored(CONVERSATION_STORAGE_KEY, 'stored-conversation')
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse({
          id: 'stored-conversation',
          title: 'Earlier chat',
          created_at: '2026-11-20T10:00:00Z',
          updated_at: '2026-11-20T10:05:00Z',
          messages: [
            {
              id: 1,
              role: 'user',
              content: 'Earlier question',
              source: null,
              created_at: '2026-11-20T10:00:00Z',
            },
            {
              id: 2,
              role: 'assistant',
              content: 'Earlier answer',
              source: 'model',
              created_at: '2026-11-20T10:00:05Z',
            },
          ],
        }),
      ),
    )

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    expect(await screen.findByText('Earlier answer')).toBeInTheDocument()
    expect(screen.getByText('Model connected')).toBeInTheDocument()
  })
})
