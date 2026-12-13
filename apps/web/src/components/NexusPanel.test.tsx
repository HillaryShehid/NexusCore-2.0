import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readStored, writeStored } from '../lib/storage'
import NexusPanel, { CONVERSATION_STORAGE_KEY } from './NexusPanel'

type Call = { path: string; init?: RequestInit }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

function noContent(): Response {
  return {
    ok: true,
    status: 204,
    statusText: 'No Content',
    json: async () => {
      throw new Error('204 responses have no body')
    },
  } as unknown as Response
}

type Routes = {
  chat?: unknown
  conversation?: unknown
  memories?: unknown
  greeting?: unknown
}

// The panel talks to several endpoints, so stub by path instead of by call order.
function stubApi(routes: Routes): Call[] {
  const calls: Call[] = []
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    calls.push({ path, init })
    if (path === '/api/chat') return Promise.resolve(jsonResponse(routes.chat))
    if (path === '/api/memories') return Promise.resolve(jsonResponse(routes.memories ?? []))
    if (path === '/api/greeting') {
      return Promise.resolve(
        routes.greeting
          ? jsonResponse(routes.greeting)
          : jsonResponse({ detail: 'No greeting available.' }, 404),
      )
    }
    if (path.startsWith('/api/memories/')) return Promise.resolve(noContent())
    if (path.startsWith('/api/conversations/')) {
      return Promise.resolve(jsonResponse(routes.conversation))
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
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
    const calls = stubApi({
      chat: {
        conversation_id: 'conversation-1',
        reply: 'Placeholder reply from Nexus.',
        source: 'mock',
        created_at: '2026-11-20T12:00:00Z',
      },
    })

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

    const chatCall = calls.find((call) => call.path === '/api/chat')
    expect(chatCall).toBeDefined()
    expect(JSON.parse(String(chatCall?.init?.body))).toEqual({
      message: 'Hello Nexus',
      conversation_id: null,
      image: null,
    })
  })

  it('attaches an image and sends it through the router', async () => {
    const calls = stubApi({
      chat: {
        conversation_id: 'conversation-image',
        reply: 'I can see a roof.',
        source: 'model',
        created_at: '2026-11-20T12:00:00Z',
      },
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    const file = new File([new Uint8Array([137, 80, 78, 71])], 'shot.png', {
      type: 'image/png',
    })
    fireEvent.change(screen.getByLabelText('Image file'), { target: { files: [file] } })

    expect(await screen.findByAltText('Attached preview')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'What is in this shot?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('I can see a roof.')).toBeInTheDocument()
    const chatCall = calls.find((call) => call.path === '/api/chat')
    const body = JSON.parse(String(chatCall?.init?.body))
    expect(body.message).toBe('What is in this shot?')
    expect(body.image).toMatch(/^data:image\/png;base64,/)
    await waitFor(() =>
      expect(screen.queryByAltText('Attached preview')).not.toBeInTheDocument(),
    )
  })

  it('keeps the attachment when the send fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const path = String(input)
        if (path === '/api/chat') {
          return Promise.resolve(jsonResponse({ detail: 'No vision key in the pool.' }, 502))
        }
        if (path === '/api/memories' || path === '/api/greeting') {
          return Promise.resolve(jsonResponse([]))
        }
        return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
      }),
    )

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    const file = new File([new Uint8Array([137, 80, 78, 71])], 'shot.png', {
      type: 'image/png',
    })
    fireEvent.change(screen.getByLabelText('Image file'), { target: { files: [file] } })
    expect(await screen.findByAltText('Attached preview')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'What is this?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('No vision key in the pool.')
    expect(screen.getByAltText('Attached preview')).toBeInTheDocument()
    expect(screen.getByLabelText('Message Nexus')).toHaveValue('What is this?')
  })

  it('waits out a keyless limit, keeps the conversation and sends after it', async () => {
    let chatCalls = 0
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      void init
      const path = String(input)
      if (path === '/api/chat') {
        chatCalls += 1
        if (chatCalls === 1) {
          return Promise.resolve(
            jsonResponse(
              {
                detail: {
                  message: 'Keyless limit reached.',
                  retry_after: 2,
                  conversation_id: 'conversation-wait',
                },
              },
              429,
            ),
          )
        }
        return Promise.resolve(
          jsonResponse({
            conversation_id: 'conversation-wait',
            reply: 'Back again.',
            source: 'model',
            created_at: '2026-11-20T12:00:05Z',
          }),
        )
      }
      if (path === '/api/memories') return Promise.resolve(jsonResponse([]))
      if (path === '/api/greeting') {
        return Promise.resolve(jsonResponse({ detail: 'No greeting.' }, 404))
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'Hello again' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Keyless limit reached. Retry in 2 seconds.',
    )
    expect(readStored(CONVERSATION_STORAGE_KEY)).toBe('conversation-wait')
    expect(screen.getByLabelText('Message Nexus')).toHaveValue('Hello again')
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()

    await waitFor(
      () => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled(),
      { timeout: 4000 },
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Back again.')).toBeInTheDocument()
    const chatCallsMade = fetchMock.mock.calls.filter(
      (call) => String(call[0]) === '/api/chat',
    )
    const retryBody = JSON.parse(String(chatCallsMade.at(-1)?.[1]?.body))
    expect(retryBody.conversation_id).toBe('conversation-wait')
  })

  it('refuses a file that is not an image', async () => {
    stubApi({})
    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    fireEvent.change(screen.getByLabelText('Image file'), {
      target: { files: [new File(['notes'], 'notes.txt', { type: 'text/plain' })] },
    })

    expect(await screen.findByText('Choose an image file.')).toBeInTheDocument()
    expect(screen.queryByAltText('Attached preview')).not.toBeInTheDocument()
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
    stubApi({
      conversation: {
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
      },
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    expect(await screen.findByText('Earlier answer')).toBeInTheDocument()
    expect(screen.getByText('Model connected')).toBeInTheDocument()
  })

  it('lists what Nexus remembers and lets a fact be forgotten', async () => {
    const calls = stubApi({
      memories: [
        { id: 7, fact: 'Hilal runs True North Web.', created_at: '2026-11-20T10:00:00Z', updated_at: '2026-11-20T10:00:00Z' },
        { id: 8, fact: 'Prefers replies shorter than four lines.', created_at: '2026-11-20T10:01:00Z', updated_at: '2026-11-20T10:01:00Z' },
      ],
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    // The count proves the list was loaded on open; the facts live in the memory view.
    const memoryTab = await screen.findByRole('button', { name: 'Remembers (2)' })
    fireEvent.click(memoryTab)

    expect(await screen.findByText('Hilal runs True North Web.')).toBeInTheDocument()
    expect(screen.getByText('Prefers replies shorter than four lines.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Forget Hilal runs True North Web.' }))

    await waitFor(() =>
      expect(screen.queryByText('Hilal runs True North Web.')).not.toBeInTheDocument(),
    )
    expect(calls.some((call) => call.path === '/api/memories/7' && call.init?.method === 'DELETE')).toBe(true)
  })

  it('shows a stored image as a label instead of raw marker text', async () => {
    writeStored(CONVERSATION_STORAGE_KEY, 'with-image')
    stubApi({
      conversation: {
        id: 'with-image',
        title: 'Image question',
        created_at: '2026-11-20T10:00:00Z',
        updated_at: '2026-11-20T10:00:05Z',
        messages: [
          {
            id: 1,
            role: 'user',
            content: 'What is this?\n\n[image attached]',
            source: null,
            created_at: '2026-11-20T10:00:00Z',
          },
          {
            id: 2,
            role: 'assistant',
            content: 'A roof.',
            source: 'model',
            created_at: '2026-11-20T10:00:05Z',
          },
        ],
      },
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    expect(await screen.findByText('Image attached')).toBeInTheDocument()
    expect(screen.getByText('What is this?')).toBeInTheDocument()
    expect(screen.queryByText(/\[image attached\]/)).not.toBeInTheDocument()
  })

  it('opens with the greeting Nexus composed on its own', async () => {
    stubApi({ greeting: { text: 'Evening, Hilal. We left off on pricing.', reason: 'conversation' } })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    expect(await screen.findByText('Evening, Hilal. We left off on pricing.')).toBeInTheDocument()
    expect(screen.getByText('Nexus spoke first')).toBeInTheDocument()
  })

  it('explains an empty memory list instead of showing a blank panel', async () => {
    stubApi({ memories: [] })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remembers (0)' }))

    expect(await screen.findByText(/Nothing remembered yet/)).toBeInTheDocument()
  })
})
