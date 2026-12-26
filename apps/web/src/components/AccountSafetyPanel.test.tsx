import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AccountSafetyPanel from './AccountSafetyPanel'
import { AuthContext } from '../lib/auth'
import type { AuthSession } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const hostedSession: AuthSession = {
  auth_required: true,
  local: false,
  setup_required: false,
  user: {
    id: 'user-1',
    email: 'owner@example.com',
    display_name: 'Owner',
    picture: '',
    personality: '',
    local: false,
    is_admin: true,
    tour_status: 'done',
    tour_step: 10,
    timezone: 'America/Toronto',
    role: 'both',
    role_prompted: true,
  },
}

function renderPanel(session: AuthSession = hostedSession) {
  return render(
    <AuthContext.Provider
      value={{
        session,
        signOut: async () => {},
        updateName: async () => {},
        updatePersonality: async () => {},
        updateTimezone: async () => {},
        updateRole: async () => {},
        dismissRolePrompt: async () => {},
      }}
    >
      <AccountSafetyPanel />
    </AuthContext.Provider>,
  )
}

function installFetch(hasCode = false) {
  const calls: { path: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ path, method, body })
    if (path === '/api/auth/recovery-code' && method === 'GET') {
      return Promise.resolve(jsonResponse({ has_code: hasCode }))
    }
    if (path === '/api/auth/recovery-code' && method === 'POST') {
      return Promise.resolve(
        jsonResponse({
          code: 'NEXUS-ABCD-EFGH-JKLM',
          message: 'Save this code somewhere safe. It is shown once.',
        }),
      )
    }
    if (path === '/api/backup/export' && method === 'GET') {
      return Promise.resolve(
        jsonResponse({
          format: 'nexuscore-account-backup',
          version: 1,
          account_id: 'user-1',
          exported_at: '2026-12-26T10:00:00+00:00',
          data: {
            conversations: [],
            messages: [],
            memories: [],
            reminders: [],
            pastes: [],
            personal_notes: [],
            goals: [],
          },
        }),
      )
    }
    if (path === '/api/backup/restore' && method === 'POST') {
      return Promise.resolve(
        jsonResponse({
          account_id: 'user-1',
          restored_at: '2026-12-26T10:01:00+00:00',
          replaced_existing: true,
          counts: {
            conversations: 1,
            messages: 2,
            memories: 1,
            reminders: 1,
            pastes: 1,
            personal_notes: 1,
            goals: 1,
          },
          message: 'Restored: 1 conversation, 2 messages, 1 memory, 1 reminder, 1 paste, 1 note, 1 goal. The previous copy in the backup tables was replaced.',
        }),
      )
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return { calls, fetchMock }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('account safety panel', () => {
  it('creates a recovery code and shows it once with the saved state', async () => {
    const { calls } = installFetch(false)
    renderPanel()

    expect(
      await screen.findByRole('button', { name: 'Create recovery code' }),
    ).toBeInTheDocument()
    expect(screen.getByText('No code yet')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Create recovery code' }))

    expect(await screen.findByTestId('recovery-code')).toHaveTextContent(
      'NEXUS-ABCD-EFGH-JKLM',
    )
    expect(
      screen.getByText('Save this code somewhere safe. It is shown once.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Code saved')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Create a new recovery code' }),
    ).toBeInTheDocument()
    expect(calls.some((call) => call.path === '/api/auth/recovery-code' && call.method === 'POST')).toBe(true)
  })

  it('shows honest recovery states for the local workspace', async () => {
    const localSession: AuthSession = {
      ...hostedSession,
      auth_required: false,
      local: true,
      user: { ...hostedSession.user!, local: true, email: null },
    }
    renderPanel(localSession)

    expect(
      screen.getByText(/local workspace has no password to recover/i),
    ).toBeInTheDocument()
    expect(screen.getByText('Hosted only')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Create recovery code' }),
    ).not.toBeInTheDocument()
    // Backup still works locally.
    expect(screen.getByRole('button', { name: 'Download backup' })).toBeInTheDocument()
  })

  it('exports a real JSON backup file and reports it honestly', async () => {
    installFetch(false)
    const createObjectURL = vi.fn(() => 'blob:backup')
    const revokeObjectURL = vi.fn()
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: createObjectURL,
    })
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      value: revokeObjectURL,
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    renderPanel()

    fireEvent.click(await screen.findByRole('button', { name: 'Download backup' }))

    expect(
      await screen.findByText(/Backup downloaded as nexus-backup-\d{4}-\d{2}-\d{2}\.json/),
    ).toBeInTheDocument()
    expect(createObjectURL).toHaveBeenCalledTimes(1)
    const blob = (createObjectURL.mock.calls[0] as unknown as [Blob])[0]
    expect(blob.type).toBe('application/json')
    const savedText = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(reader.error)
      reader.readAsText(blob)
    })
    const saved = JSON.parse(savedText) as Record<string, unknown>
    expect(saved.format).toBe('nexuscore-account-backup')
    expect(click).toHaveBeenCalledTimes(1)
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:backup')
  })

  it('restores a chosen backup file after confirmation and sends the parsed JSON', async () => {
    const { calls } = installFetch(false)
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderPanel()
    await screen.findByRole('button', { name: 'Download backup' })

    const backup = {
      format: 'nexuscore-account-backup',
      version: 1,
      account_id: 'user-1',
      exported_at: '2026-12-26T10:00:00+00:00',
      data: {
        conversations: [],
        messages: [],
        memories: [],
        reminders: [],
        pastes: [],
        personal_notes: [],
        goals: [],
      },
    }
    const file = new File([JSON.stringify(backup)], 'nexus-backup.json', {
      type: 'application/json',
    })
    Object.defineProperty(file, 'text', {
      value: async () => JSON.stringify(backup),
    })
    const input = screen.getByLabelText('Restore from a backup file') as HTMLInputElement
    fireEvent.change(input, { target: { files: [file] } })

    expect(
      await screen.findByText(/Restored: 1 conversation, 2 messages/),
    ).toBeInTheDocument()
    const restore = calls.find(
      (call) => call.path === '/api/backup/restore' && call.method === 'POST',
    )
    expect(restore?.body).toEqual(backup)
  })

  it('does not restore when confirmation is cancelled', async () => {
    const { calls } = installFetch(false)
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderPanel()
    await screen.findByRole('button', { name: 'Download backup' })

    const file = new File(['{}'], 'backup.json', { type: 'application/json' })
    Object.defineProperty(file, 'text', {
      value: async () => JSON.stringify({ format: 'nexuscore-account-backup' }),
    })
    const input = screen.getByLabelText('Restore from a backup file') as HTMLInputElement
    fireEvent.change(input, { target: { files: [file] } })

    expect(
      await screen.findByText('Restore cancelled. Nothing was changed.'),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(calls.some((call) => call.path === '/api/backup/restore')).toBe(false),
    )
  })
})
