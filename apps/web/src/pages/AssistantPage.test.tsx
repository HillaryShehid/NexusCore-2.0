import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthContext, type AuthContextValue } from '../lib/auth'
import AssistantPage from './AssistantPage'

const mocks = vi.hoisted(() => ({
  getAssistantModels: vi.fn(),
  listAssistantConversations: vi.fn(),
  getAssistantConversation: vi.fn(),
  sendAssistantMessage: vi.fn(),
  getAssistantSettings: vi.fn(),
  saveAssistantSettings: vi.fn(),
  listAssistantKeys: vi.fn(),
  createAssistantKey: vi.fn(),
  revokeAssistantKey: vi.fn(),
  getAssistantKeyUsage: vi.fn(),
}))

vi.mock('../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/api')>()
  return { ...actual, ...mocks }
})

const slotInfo = {
  active: 'nexusroute',
  slot: 'nexusroute',
  label: 'NexusRoute',
  indicator: 'Thinking with NexusRoute',
  local_model_path: '',
  local_available: false,
  local_model_installed: false,
  slots: [
    { value: 'nexusroute', label: 'NexusRoute', ready: true },
    { value: 'local', label: 'local model', ready: false },
  ],
  allow_member_keys: false,
}

const settings = { ...slotInfo, allow_member_keys: false }

const conversation = {
  id: 'c1',
  title: 'Build a site for Maple Bean',
  created_at: '2026-12-24T10:00:00.000Z',
  updated_at: '2026-12-24T10:01:00.000Z',
  messages: [
    {
      id: 1,
      role: 'user' as const,
      content: 'Build a site for Maple Bean.',
      created_at: '2026-12-24T10:00:00.000Z',
    },
    {
      id: 2,
      role: 'assistant' as const,
      content: 'The build is running and the first draft will be ready soon.',
      created_at: '2026-12-24T10:01:00.000Z',
      tool_lines: [
        {
          tool: 'start_site_build',
          ok: true,
          status: 'ok',
          scope: 'sites',
          line: 'Started a site build for Maple Bean.',
        },
      ],
    },
  ],
}

function renderPage() {
  return render(
    <MemoryRouter>
      <AssistantPage />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.getAssistantModels.mockResolvedValue(slotInfo)
  mocks.listAssistantConversations.mockResolvedValue({
    items: [
      {
        id: 'c1',
        title: 'Build a site for Maple Bean',
        message_count: 2,
        last_line: 'The build is running.',
        created_at: conversation.created_at,
        updated_at: conversation.updated_at,
      },
    ],
    count: 1,
  })
  mocks.getAssistantConversation.mockResolvedValue(conversation)
  mocks.getAssistantSettings.mockResolvedValue(settings)
  mocks.listAssistantKeys.mockResolvedValue({
    items: [
      {
        id: 'k1',
        user_id: 'u1',
        account_label: 'Hilal',
        name: 'Old booking app',
        prefix: 'nxk_live_1234abcd',
        masked_key: 'nxk_live_1234abcd…',
        scopes: ['chat', 'jobs'],
        requests_per_minute: 30,
        requests_per_day: 500,
        created_at: '2026-12-20T10:00:00.000Z',
        last_used_at: '2026-12-22T10:00:00.000Z',
        revoked_at: '2026-12-23T10:00:00.000Z',
        revoked: true,
        active: false,
        usage: { total: 3, last_minute: 0, last_day: 0 },
      },
    ],
    count: 1,
    all: true,
    allow_member_keys: false,
  })
})

afterEach(() => {
  cleanup()
  localStorage.clear()
})

describe('AssistantPage', () => {
  it('shows the slot indicator, saved talk and plain tool lines', async () => {
    renderPage()
    expect(await screen.findByText('Thinking with NexusRoute')).toBeTruthy()
    expect((await screen.findAllByText('Build a site for Maple Bean')).length).toBeGreaterThan(0)
    expect(await screen.findByText('What Nexus did')).toBeTruthy()
    expect(screen.getByText('Started a site build for Maple Bean.')).toBeTruthy()
    expect(
      screen.getByText('The build is running and the first draft will be ready soon.'),
    ).toBeTruthy()
    expect(screen.getByText('Build a site for Maple Bean.')).toBeTruthy()
  })

  it('masks keys in the owner section and shows usage counts', async () => {
    renderPage()
    expect(await screen.findByText('API keys for other apps')).toBeTruthy()
    expect(await screen.findByText('nxk_live_1234abcd…')).toBeTruthy()
    expect(screen.queryByText('nxk_live_1234abcd')).toBeNull()
    expect(screen.getByText('Revoked')).toBeTruthy()
    expect(screen.getByText(/Used 3 times/)).toBeTruthy()
    expect(screen.getByText(/30\/min/)).toBeTruthy()
  })

  it('shows a new key secret once and not in the list', async () => {
    let keys: Array<Record<string, unknown>> = []
    mocks.listAssistantKeys.mockImplementation(async () => ({
      items: keys,
      count: keys.length,
      all: true,
      allow_member_keys: false,
    }))
    mocks.createAssistantKey.mockImplementation(async () => {
      const created = {
        id: 'k2',
        user_id: 'u1',
        name: 'Booking site',
        prefix: 'nxk_live_9999',
        masked_key: 'nxk_live_9999…',
        scopes: ['chat', 'read'],
        requests_per_minute: 30,
        requests_per_day: 500,
        created_at: '2026-12-24T10:00:00.000Z',
        last_used_at: null,
        revoked_at: null,
        revoked: false,
        active: true,
        usage: { total: 0, last_minute: 0, last_day: 0 },
        secret: 'nxk_live_9999_shown_once_secret',
      }
      keys = [created]
      return created
    })
    renderPage()
    await screen.findByText('API keys for other apps')
    fireEvent.change(screen.getByLabelText('Key name'), {
      target: { value: 'Booking site' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Create key/ }))
    expect(await screen.findByText('nxk_live_9999_shown_once_secret')).toBeTruthy()
    await waitFor(() => expect(screen.getByText('nxk_live_9999…')).toBeTruthy())
    expect(screen.queryByText(/shown_once_secret/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'I saved it' }))
    await waitFor(() =>
      expect(screen.queryByText('nxk_live_9999_shown_once_secret')).toBeNull(),
    )
    expect(screen.queryByText(/shown_once_secret/)).toBeNull()
    expect(screen.getByText('nxk_live_9999…')).toBeTruthy()
  })

  it('hides the whole page cleanly when the assistant route is missing', async () => {
    const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
    mocks.getAssistantModels.mockRejectedValue(
      new actual.ApiError('The backend returned 404 Not Found.'),
    )
    mocks.listAssistantConversations.mockRejectedValue(
      new actual.ApiError('The backend returned 404 Not Found.'),
    )
    const { container } = renderPage()
    await waitFor(() => expect(container.firstChild).toBeNull())
    expect(screen.queryByText('Nexus assistant')).toBeNull()
  })

  it('hides the API keys section for members', async () => {
    const authValue = {
      session: { user: { id: 'u2', display_name: 'Sam', is_admin: false, local: false } },
      signOut: vi.fn(),
      updateName: vi.fn(),
      updatePersonality: vi.fn(),
      updateTimezone: vi.fn(),
      updateRole: vi.fn(),
      dismissRolePrompt: vi.fn(),
    } as unknown as AuthContextValue
    render(
      <MemoryRouter>
        <AuthContext.Provider value={authValue}>
          <AssistantPage />
        </AuthContext.Provider>
      </MemoryRouter>,
    )
    expect(await screen.findByText('Thinking with NexusRoute')).toBeTruthy()
    expect(screen.queryByText('API keys for other apps')).toBeNull()
    expect(mocks.listAssistantKeys).not.toHaveBeenCalled()
  })

  it('sends a message and shows the new answer with what Nexus did', async () => {
    mocks.sendAssistantMessage.mockResolvedValue({
      conversation_id: 'c1',
      reply: 'Saved an email draft for Sam.',
      message: {
        id: 9,
        role: 'assistant',
        content: 'Saved an email draft for Sam.',
        created_at: '2026-12-24T10:05:00.000Z',
        tool_lines: [
          {
            tool: 'send_email',
            ok: true,
            status: 'waiting_owner',
            scope: 'email',
            line: 'Saved an email draft for Sam. It waits for your OK.',
          },
        ],
      },
      tool_lines: [],
      tools_used: ['send_email'],
      slot: 'nexusroute',
      slot_label: 'NexusRoute',
      source: 'model',
      created_at: '2026-12-24T10:05:00.000Z',
    })
    renderPage()
    const input = await screen.findByLabelText('Message Nexus')
    fireEvent.change(input, { target: { value: 'Draft an email to Sam' } })
    fireEvent.click(screen.getByRole('button', { name: /Send/ }))
    expect(await screen.findByText('Saved an email draft for Sam.')).toBeTruthy()
    expect(
      screen.getByText('Saved an email draft for Sam. It waits for your OK.'),
    ).toBeTruthy()
    expect(mocks.sendAssistantMessage).toHaveBeenCalledWith('Draft an email to Sam', 'c1')
  })
})
