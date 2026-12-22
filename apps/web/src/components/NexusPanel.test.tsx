import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readStored, writeStored } from '../lib/storage'
import NexusPanel, {
  CONVERSATION_STORAGE_KEY,
  REMINDER_VOICE_STORAGE_KEY,
} from './NexusPanel'

type Call = { path: string; init?: RequestInit }

class FakeUtterance {
  text: string
  onend: (() => void) | null = null
  onerror: (() => void) | null = null

  constructor(text: string) {
    this.text = text
  }
}

class FakeRecognition {
  static last: FakeRecognition | null = null

  continuous = false
  interimResults = false
  lang = ''
  onresult: ((event: unknown) => void) | null = null
  onerror: ((event: { error?: string }) => void) | null = null
  onend: (() => void) | null = null
  start = vi.fn()
  stop = vi.fn(() => this.onend?.())
  abort = vi.fn(() => this.onend?.())

  constructor() {
    FakeRecognition.last = this
  }

  say(text: string) {
    this.onresult?.({ resultIndex: 0, results: [[{ transcript: text, isFinal: true }]] })
  }
}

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
  reminders?: unknown
  memorySettings?: unknown
}

// The panel talks to several endpoints, so stub by path instead of by call order.
function stubApi(routes: Routes): Call[] {
  const calls: Call[] = []
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    calls.push({ path, init })
    if (path === '/api/chat') return Promise.resolve(jsonResponse(routes.chat))
    if (path === '/api/memory/settings') {
      if (init?.method === 'PUT') {
        const enabled = JSON.parse(String(init.body)).enabled === true
        return Promise.resolve(
          jsonResponse({
            personal_enabled: enabled,
            global_enabled: true,
            enabled,
          }),
        )
      }
      return Promise.resolve(
        jsonResponse(
          routes.memorySettings ?? {
            personal_enabled: true,
            global_enabled: true,
            enabled: true,
          },
        ),
      )
    }
    if (path === '/api/memories') {
      if (init?.method === 'DELETE') return Promise.resolve(noContent())
      return Promise.resolve(jsonResponse(routes.memories ?? []))
    }
    if (path === '/api/reminders') {
      return Promise.resolve(jsonResponse(routes.reminders ?? []))
    }
    if (path.startsWith('/api/reminders/')) return Promise.resolve(noContent())
    if (path === '/api/greeting') {
      return Promise.resolve(
        routes.greeting
          ? jsonResponse(routes.greeting)
          : jsonResponse({ detail: 'No greeting available.' }, 404),
      )
    }
    if (path.startsWith('/api/memories/')) return Promise.resolve(noContent())
    if (path.endsWith('/read')) return Promise.resolve(noContent())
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
  writeStored(REMINDER_VOICE_STORAGE_KEY, null)
})

describe('Nexus panel', () => {
  it('shows the Nexus orb on the chat home', () => {
    stubApi({})
    render(<NexusPanel variant="page" />)
    expect(screen.getByTestId('nexus-orb')).toBeInTheDocument()
  })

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
    const body = JSON.parse(String(chatCall?.init?.body))
    expect(body).toMatchObject({
      message: 'Hello Nexus',
      conversation_id: null,
      image: null,
    })
    // The browser sends its zone so "6pm" is the user's 6pm, not the server's.
    expect(typeof body.timezone).toBe('string')
    expect(body.timezone.length).toBeGreaterThan(0)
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

  it('says clearly when the browser cannot do speech', () => {
    stubApi({})
    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    expect(screen.getByText('Voice is not supported in this browser. Use Chrome or Edge.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start voice input' })).toBeDisabled()
  })

  it('sends a push-to-talk message and speaks the reply', async () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    const speak = vi.fn()
    const cancel = vi.fn()
    vi.stubGlobal('speechSynthesis', { speak, cancel })
    stubApi({
      chat: {
        conversation_id: 'voice-conversation',
        reply: 'The router says hello.',
        source: 'model',
        created_at: '2026-11-20T12:00:00Z',
      },
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start voice input' }))

    expect(FakeRecognition.last?.start).toHaveBeenCalled()
    act(() => FakeRecognition.last?.say('What is on the router page?'))
    fireEvent.click(screen.getByRole('button', { name: 'Stop voice input' }))

    expect(await screen.findByText('The router says hello.')).toBeInTheDocument()
    expect(screen.getByText('What is on the router page?')).toBeInTheDocument()
    expect(speak).toHaveBeenCalledTimes(1)
    expect(speak.mock.calls[0]?.[0]?.text).toBe('The router says hello.')

    fireEvent.click(screen.getByRole('button', { name: 'Stop voice' }))
    expect(cancel).toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Stop voice' })).not.toBeInTheDocument()
  })

  it('stays silent and shows the countdown when a voice message hits the limit', async () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    const speak = vi.fn()
    vi.stubGlobal('speechSynthesis', { speak, cancel: vi.fn() })
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const path = String(input)
        if (path === '/api/chat') {
          return Promise.resolve(
            jsonResponse(
              {
                detail: {
                  message: 'Keyless limit reached.',
                  retry_after: 2,
                  conversation_id: 'voice-limited',
                },
              },
              429,
            ),
          )
        }
        if (path === '/api/memories') return Promise.resolve(jsonResponse([]))
        if (path === '/api/greeting') {
          return Promise.resolve(jsonResponse({ detail: 'No greeting.' }, 404))
        }
        return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
      }),
    )

    const { unmount } = render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start voice input' }))
    act(() => FakeRecognition.last?.say('Are you awake?'))
    fireEvent.click(screen.getByRole('button', { name: 'Stop voice input' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Keyless limit reached. Retry in 2 seconds.',
    )
    expect(speak).not.toHaveBeenCalled()
    unmount()
  })

  it('discards an unfinished recording when the panel is closed', () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    vi.stubGlobal('speechSynthesis', { speak: vi.fn(), cancel: vi.fn() })
    const calls = stubApi({})

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start voice input' }))
    act(() => FakeRecognition.last?.say('private words said before close'))
    fireEvent.click(screen.getByRole('button', { name: 'Close Nexus panel' }))

    expect(FakeRecognition.last?.abort).toHaveBeenCalled()
    expect(calls.some((call) => call.path === '/api/chat')).toBe(false)
  })

  it('stops the mic when the rail closes the panel', () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    vi.stubGlobal('speechSynthesis', { speak: vi.fn(), cancel: vi.fn() })
    const calls = stubApi({})

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start voice input' }))
    act(() => FakeRecognition.last?.say('do not send this either'))
    act(() => window.dispatchEvent(new Event('nexus:toggle')))

    expect(FakeRecognition.last?.abort).toHaveBeenCalled()
    expect(calls.some((call) => call.path === '/api/chat')).toBe(false)
  })

  it('stops the mic when the Remembers view is opened', () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    vi.stubGlobal('speechSynthesis', { speak: vi.fn(), cancel: vi.fn() })
    const calls = stubApi({ memories: [] })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start voice input' }))
    act(() => FakeRecognition.last?.say('do not save this'))
    fireEvent.click(screen.getByRole('button', { name: 'Remembers (0)' }))

    expect(FakeRecognition.last?.abort).toHaveBeenCalled()
    expect(calls.some((call) => call.path === '/api/chat')).toBe(false)
  })

  it('reports a blocked microphone instead of failing silently', () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    stubApi({})

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start voice input' }))
    act(() => FakeRecognition.last?.onerror?.({ error: 'not-allowed' }))

    expect(screen.getByRole('status')).toHaveTextContent('Microphone permission was blocked.')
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
      'Cannot reach the Nexus backend',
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

  it('turns personal memory off and clears all memories after one ask', async () => {
    const calls = stubApi({
      memories: [
        {
          id: 7,
          fact: 'My bakery is in Toronto.',
          created_at: '2026-12-20T10:00:00Z',
          updated_at: '2026-12-20T10:00:00Z',
        },
      ],
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Remembers (1)' }))

    const toggle = await screen.findByRole('switch', { name: 'Remember facts for me' })
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(toggle)
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'false'))
    expect(
      calls.some(
        (call) =>
          call.path === '/api/memory/settings' &&
          call.init?.method === 'PUT' &&
          call.init.body === '{"enabled":false}',
      ),
    ).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))
    expect(screen.getByText('Clear all your memories? This cannot be undone.')).toBeInTheDocument()
    expect(calls.some((call) => call.path === '/api/memories' && call.init?.method === 'DELETE')).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Yes, clear all' }))
    await waitFor(() => expect(screen.queryByText('My bakery is in Toronto.')).not.toBeInTheDocument())
    expect(calls.some((call) => call.path === '/api/memories' && call.init?.method === 'DELETE')).toBe(true)
  })

  it('explains an empty memory list instead of showing a blank panel', async () => {
    stubApi({ memories: [] })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remembers (0)' }))

    expect(await screen.findByText(/Nothing remembered yet/)).toBeInTheDocument()
  })

  it('shows a reminder confirmation from chat and its status', async () => {
    const reminder = {
      id: 4,
      conversation_id: 'conversation-reminder',
      text: 'take the chicken out',
      due_at: '2026-12-13T22:42:00+00:00',
      timezone: 'America/Edmonton',
      created_at: '2026-12-13T18:00:00+00:00',
    }
    const calls = stubApi({
      chat: {
        conversation_id: 'conversation-reminder',
        reply: 'Reminder saved for today at 3:42 PM: take the chicken out',
        source: 'reminder',
        created_at: '2026-12-13T18:00:00+00:00',
        user_message_id: 1,
        assistant_message_id: 2,
        reminder,
      },
      reminders: [reminder],
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'remind me in 10 minutes to take the chicken out' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(
      await screen.findByText('Reminder saved for today at 3:42 PM: take the chicken out'),
    ).toBeInTheDocument()
    expect(screen.getByText('Reminder')).toBeInTheDocument()
    expect(calls.some((call) => call.path === '/api/reminders')).toBe(true)
  })

  it('says a reminder reached you late after the page was away', async () => {
    writeStored(CONVERSATION_STORAGE_KEY, 'late-return')
    const due = new Date(Date.now() - 60_000).toISOString()
    stubApi({
      conversation: {
        id: 'late-return',
        title: 'Late reminder',
        created_at: due,
        updated_at: due,
        messages: [
          {
            id: 1,
            role: 'assistant',
            content: 'Reminder: check the oven',
            source: 'reminder',
            unread: true,
            reminder_due_at: due,
            created_at: due,
          },
        ],
      },
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))

    expect(await screen.findByText(/This reminder reached you late/)).toBeInTheDocument()
    expect(screen.getByText('Reminder: check the oven')).toBeInTheDocument()
  })

  it('lists saved reminders and cancels one', async () => {
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    vi.stubGlobal('speechSynthesis', { speak: vi.fn(), cancel: vi.fn() })
    const calls = stubApi({
      reminders: [
        {
          id: 9,
          conversation_id: 'conversation-reminder',
          text: 'call Sam back',
          due_at: '2026-12-13T23:00:00+00:00',
          timezone: 'America/Edmonton',
          created_at: '2026-12-13T18:00:00+00:00',
        },
      ],
    })

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Reminders (1)' }))

    expect(await screen.findByText('call Sam back')).toBeInTheDocument()
    const voice = screen.getByRole('checkbox', { name: 'Speak reminders aloud' })
    expect(voice).not.toBeChecked()
    fireEvent.click(voice)
    expect(voice).toBeChecked()
    expect(readStored(REMINDER_VOICE_STORAGE_KEY)).toBe('on')

    fireEvent.click(screen.getByRole('button', { name: 'Cancel reminder: call Sam back' }))
    await waitFor(() =>
      expect(screen.queryByText('call Sam back')).not.toBeInTheDocument(),
    )
    expect(
      calls.some(
        (call) => call.path === '/api/reminders/9' && call.init?.method === 'DELETE',
      ),
    ).toBe(true)
  })

  it('says plainly when the browser cannot ring the phone', async () => {
    stubApi({})

    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Reminders (0)' }))

    expect(
      await screen.findByText(/This browser cannot ring your phone/),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Turn on' })).not.toBeInTheDocument()
  })
})
