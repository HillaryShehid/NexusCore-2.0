import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import EmailPage from './EmailPage'
import type { EmailAccountSettings, EmailItem } from '../lib/api'

type RequestRecord = { url: string; method: string; body?: unknown }
type State = {
  emails: EmailItem[]
  settings: EmailAccountSettings
  requests: RequestRecord[]
  sendError: string | null
  testError: string | null
  tick: number
}

const UNCONFIGURED: EmailAccountSettings = {
  configured: false,
  provider: 'resend',
  from_email: '',
  from_name: '',
  masked_key: '',
  updated_at: null,
  host: '',
  port: 465,
  username: '',
  tls: true,
  password_set: false,
  masked_password: '',
}

const CONFIGURED: EmailAccountSettings = {
  ...UNCONFIGURED,
  configured: true,
  from_email: 'owner@example.com',
  from_name: 'Hilal',
  masked_key: 're_t…6789',
  updated_at: '2026-12-15T09:00:00+00:00',
}

const SMTP_CONFIGURED: EmailAccountSettings = {
  ...UNCONFIGURED,
  configured: true,
  provider: 'smtp',
  from_email: 'owner@gmail.com',
  from_name: 'Hilal',
  updated_at: '2026-12-15T09:30:00+00:00',
  host: 'smtp.gmail.com',
  port: 465,
  username: 'owner@gmail.com',
  tls: true,
  password_set: true,
  masked_password: '••••••••',
}

function draftItem(overrides: Partial<EmailItem> = {}): EmailItem {
  return {
    id: 'email-1',
    instruction: 'follow up with the client about the invoice',
    to: 'client@example.com',
    subject: 'Invoice follow-up',
    body: 'Hi Sam,\n\nI wanted to follow up about the invoice.\n\nBest,\nHilal',
    status: 'draft',
    revision: 1,
    error: null,
    provider_message_id: null,
    created_at: '2026-12-15T10:00:00+00:00',
    updated_at: '2026-12-15T10:00:00+00:00',
    sent_at: null,
    ...overrides,
  }
}

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function nextTimestamp(state: State): string {
  state.tick += 1
  return new Date(Date.UTC(2026, 11, 15, 10, state.tick)).toISOString()
}

function installFetch(initial: Partial<State> = {}) {
  const state: State = {
    emails: initial.emails ?? [],
    settings: initial.settings ?? UNCONFIGURED,
    requests: [],
    sendError: initial.sendError ?? null,
    testError: initial.testError ?? null,
    tick: initial.tick ?? 0,
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    state.requests.push({ url, method, body })

    if (url === '/api/email' && method === 'GET') {
      return jsonResponse(state.emails)
    }
    if (url === '/api/email/settings' && method === 'GET') {
      return jsonResponse(state.settings)
    }
    if (url === '/api/email/settings' && method === 'PUT') {
      const old = state.settings
      if (body.provider === 'smtp') {
        const password =
          typeof body.password === 'string' && body.password.trim()
            ? body.password.trim()
            : ''
        const sameLogin =
          old.provider === 'smtp' &&
          old.password_set &&
          old.host === String(body.host ?? '').trim().toLowerCase() &&
          old.username === String(body.username ?? '').trim()
        const hasPassword = Boolean(password || sameLogin)
        state.settings = {
          ...UNCONFIGURED,
          configured: hasPassword,
          provider: 'smtp',
          from_email: body.from_email,
          from_name: body.from_name,
          updated_at: nextTimestamp(state),
          host: String(body.host ?? '').trim().toLowerCase(),
          port: Number(body.port),
          username: String(body.username ?? '').trim(),
          tls: body.tls !== false,
          password_set: hasPassword,
          masked_password: hasPassword ? '••••••••' : '',
        }
        return jsonResponse(state.settings)
      }
      const key = typeof body.api_key === 'string' && body.api_key.trim() ? body.api_key.trim() : ''
      const keepResend = old.provider === 'resend' && old.configured
      state.settings = {
        ...UNCONFIGURED,
        configured: Boolean(key || keepResend),
        provider: 'resend',
        from_email: body.from_email,
        from_name: body.from_name,
        masked_key: key
          ? `${key.slice(0, 4)}…${key.slice(-4)}`
          : old.provider === 'resend'
            ? old.masked_key
            : '',
        updated_at: nextTimestamp(state),
      }
      return jsonResponse(state.settings)
    }
    if (url === '/api/email/settings' && method === 'DELETE') {
      state.settings = UNCONFIGURED
      return jsonResponse({}, 204)
    }
    if (url === '/api/email/settings/test' && method === 'POST') {
      if (state.testError) {
        return jsonResponse({ detail: state.testError }, 502)
      }
      return jsonResponse({
        ok: true,
        message: `Connected to ${body.host} on port ${body.port} and signed in as ${body.username}. No email was sent.`,
      })
    }
    if (url === '/api/email/drafts' && method === 'POST') {
      const created: EmailItem = draftItem({
        id: `email-${state.emails.length + 1}`,
        instruction: body.instruction,
        created_at: nextTimestamp(state),
        updated_at: nextTimestamp(state),
      })
      state.emails = [created, ...state.emails]
      return jsonResponse(created, 201)
    }
    const emailMatch = url.match(/^\/api\/email\/([^/]+)(?:\/(revise|send))?$/)
    if (emailMatch) {
      const id = decodeURIComponent(emailMatch[1])
      const action = emailMatch[2]
      const item = state.emails.find((email) => email.id === id)
      if (!item) return jsonResponse({ detail: 'That email is not in this account.' }, 404)

      if (!action && method === 'PATCH') {
        const updated: EmailItem = {
          ...item,
          to: body.to ?? item.to,
          subject: body.subject ?? item.subject,
          body: body.body ?? item.body,
          status: item.status === 'failed' ? 'draft' : item.status,
          error: item.status === 'failed' ? null : item.error,
          revision: item.revision + 1,
          updated_at: nextTimestamp(state),
        }
        state.emails = state.emails.map((email) => (email.id === id ? updated : email))
        return jsonResponse(updated)
      }
      if (action === 'revise' && method === 'POST') {
        const regenerated = Boolean(body.regenerate)
        const updated: EmailItem = {
          ...item,
          subject: regenerated ? 'Checking in on the invoice' : item.subject,
          body: regenerated
            ? 'Hi Sam,\n\nThis is a fresh draft about the invoice.\n\nBest,\nHilal'
            : 'Hi Sam,\n\nA shorter follow-up about the invoice.\n\nBest,\nHilal',
          status: 'draft',
          error: null,
          revision: item.revision + 1,
          updated_at: nextTimestamp(state),
        }
        state.emails = state.emails.map((email) => (email.id === id ? updated : email))
        return jsonResponse(updated)
      }
      if (action === 'send' && method === 'POST') {
        if (!state.settings.configured) {
          return jsonResponse(
            {
              detail:
                'No sending account is set up. Add Resend or SMTP details in Email settings before sending.',
            },
            409,
          )
        }
        if (!body.approved) {
          return jsonResponse(
            { detail: 'The draft is not approved. Click “Send for real” to approve and send the current version.' },
            409,
          )
        }
        if (body.revision !== item.revision) {
          return jsonResponse(
            { detail: 'The draft changed. Review the latest version before sending.' },
            409,
          )
        }
        if (state.sendError) {
          const failed: EmailItem = {
            ...item,
            status: 'failed',
            error: state.sendError,
            updated_at: nextTimestamp(state),
          }
          state.emails = state.emails.map((email) => (email.id === id ? failed : email))
          return jsonResponse({ detail: state.sendError }, 502)
        }
        const sentAt = nextTimestamp(state)
        const sent: EmailItem = {
          ...item,
          status: 'sent',
          error: null,
          sent_at: sentAt,
          updated_at: sentAt,
          provider_message_id: 'msg_test_123',
        }
        state.emails = state.emails.map((email) => (email.id === id ? sent : email))
        return jsonResponse(sent)
      }
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })

  vi.stubGlobal('fetch', fetchMock)
  return state
}

async function selectEmail(subject: RegExp) {
  fireEvent.click(await screen.findByRole('button', { name: subject }))
  await screen.findByRole('heading', { name: /edit draft|failed email|sent email/i })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Email page', () => {
  it('creates a draft from a short instruction and opens it for editing', async () => {
    const state = installFetch()
    render(<EmailPage />)

    expect(screen.getByRole('heading', { name: 'Email' })).toBeInTheDocument()
    await screen.findByText(/no emails yet/i)

    fireEvent.change(screen.getByLabelText(/what should nexus write/i), {
      target: { value: 'Follow up with the client about the invoice' },
    })
    fireEvent.click(screen.getByRole('button', { name: /write draft/i }))

    await screen.findByRole('heading', { name: 'Edit draft' })
    expect(screen.getByLabelText(/^to$/i)).toHaveValue('client@example.com')
    expect(screen.getByLabelText(/^subject$/i)).toHaveValue('Invoice follow-up')
    expect(screen.getByLabelText(/^body$/i)).toHaveValue(
      'Hi Sam,\n\nI wanted to follow up about the invoice.\n\nBest,\nHilal',
    )
    expect(screen.getByRole('button', { name: /invoice follow-up/i })).toBeInTheDocument()
    const post = state.requests.find(
      (request) => request.method === 'POST' && request.url === '/api/email/drafts',
    )
    expect(post?.body).toEqual({
      instruction: 'Follow up with the client about the invoice',
    })
    expect(
      state.requests.some((request) => request.url.endsWith('/send')),
    ).toBe(false)
  })

  it('saves edits, applies a plain-words change, and regenerates the draft', async () => {
    const state = installFetch({ emails: [draftItem()] })
    render(<EmailPage />)
    await screen.findByRole('button', { name: /invoice follow-up/i })
    await selectEmail(/invoice follow-up/i)

    fireEvent.change(screen.getByLabelText(/^to$/i), {
      target: { value: 'sam@client.example' },
    })
    fireEvent.change(screen.getByLabelText(/^subject$/i), {
      target: { value: 'Updated invoice note' },
    })
    fireEvent.change(screen.getByLabelText(/^body$/i), {
      target: { value: 'Owner edited body about the invoice.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }))

    await waitFor(() => expect(screen.getByText('Draft saved.')).toBeInTheDocument())
    const patch = state.requests.find((request) => request.method === 'PATCH')
    expect(patch?.body).toEqual({
      to: 'sam@client.example',
      subject: 'Updated invoice note',
      body: 'Owner edited body about the invoice.',
    })

    fireEvent.change(screen.getByLabelText(/tell nexus what to change/i), {
      target: { value: 'shorter' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Update draft' }))

    await waitFor(() =>
      expect(screen.getByLabelText(/^body$/i)).toHaveValue(
        'Hi Sam,\n\nA shorter follow-up about the invoice.\n\nBest,\nHilal',
      ),
    )
    const revise = state.requests.find(
      (request) => request.method === 'POST' && request.url.endsWith('/revise'),
    )
    expect(revise?.body).toEqual({ change: 'shorter', regenerate: false })
    expect(screen.getByLabelText(/^to$/i)).toHaveValue('sam@client.example')

    fireEvent.click(screen.getByRole('button', { name: 'Regenerate' }))

    await waitFor(() =>
      expect(screen.getByLabelText(/^subject$/i)).toHaveValue(
        'Checking in on the invoice',
      ),
    )
    expect(screen.getByLabelText(/^body$/i)).toHaveValue(
      'Hi Sam,\n\nThis is a fresh draft about the invoice.\n\nBest,\nHilal',
    )
    const regenerate = state.requests.filter(
      (request) => request.method === 'POST' && request.url.endsWith('/revise'),
    )[1]
    expect(regenerate?.body).toEqual({ change: null, regenerate: true })
    expect(state.emails[0].revision).toBe(4)
    expect(state.requests.some((request) => request.url.endsWith('/send'))).toBe(false)
  })

  it('blocks sending without a sending account, copies the draft, and links to settings', async () => {
    const state = installFetch({ emails: [draftItem()] })
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    render(<EmailPage />)
    await screen.findByRole('button', { name: /invoice follow-up/i })
    await waitFor(() =>
      expect(screen.getByLabelText(/resend api key/i)).toBeInTheDocument(),
    )
    await selectEmail(/invoice follow-up/i)

    const send = screen.getByRole('button', { name: 'Send for real' })
    expect(send).toBeDisabled()
    expect(document.getElementById('email-send-blocked')).toHaveTextContent(
      /no sending account is set up/i,
    )
    const link = screen.getByRole('link', { name: /open sending settings/i })
    expect(link).toHaveAttribute('href', '#email-settings')
    fireEvent.click(link)
    expect(screen.getByLabelText(/resend api key/i)).toHaveFocus()

    fireEvent.click(screen.getByRole('button', { name: 'Copy draft' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1))
    expect(writeText.mock.calls[0][0]).toBe(
      'To: client@example.com\nSubject: Invoice follow-up\n\nHi Sam,\n\nI wanted to follow up about the invoice.\n\nBest,\nHilal',
    )
    expect(screen.getByText('Draft copied.')).toBeInTheDocument()
    expect(state.requests.some((request) => request.url.endsWith('/send'))).toBe(false)
  })

  it('sends the current edited version only on the explicit Send click', async () => {
    const state = installFetch({ emails: [draftItem()], settings: CONFIGURED })
    render(<EmailPage />)
    await screen.findByRole('button', { name: /invoice follow-up/i })
    await selectEmail(/invoice follow-up/i)

    fireEvent.change(screen.getByLabelText(/^body$/i), {
      target: { value: 'Hi Sam,\n\nFinal approved body.\n\nBest,\nHilal' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send for real' }))

    await screen.findByRole('heading', { name: 'Sent email' })
    const patchIndex = state.requests.findIndex((request) => request.method === 'PATCH')
    const sendIndex = state.requests.findIndex(
      (request) => request.method === 'POST' && request.url.endsWith('/send'),
    )
    expect(patchIndex).toBeGreaterThanOrEqual(0)
    expect(sendIndex).toBeGreaterThan(patchIndex)
    expect(state.requests[sendIndex].body).toEqual({ approved: true, revision: 2 })
    expect(state.emails[0].status).toBe('sent')
    expect(state.emails[0].provider_message_id).toBe('msg_test_123')
    expect(screen.getByLabelText(/^body$/i)).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Send for real' })).not.toBeInTheDocument()
    expect(screen.getByText(/The email is now in your list as sent/i)).toBeInTheDocument()
    const list = screen
      .getByRole('heading', { name: 'Your emails' })
      .closest('article') as HTMLElement
    expect(list).toHaveTextContent('Sent')
    expect(list).toHaveTextContent('Invoice follow-up')
  })

  it('shows a failed send with its error and keeps the draft editable', async () => {
    const state = installFetch({
      emails: [draftItem()],
      settings: CONFIGURED,
      sendError: 'Resend rejected the email (403). Domain is not verified.',
    })
    render(<EmailPage />)
    await screen.findByRole('button', { name: /invoice follow-up/i })
    await selectEmail(/invoice follow-up/i)

    fireEvent.click(screen.getByRole('button', { name: 'Send for real' }))

    await screen.findByRole('heading', { name: 'Failed email' })
    expect(screen.getByText(/Last attempt failed:/i)).toBeInTheDocument()
    expect(screen.getAllByText(/Domain is not verified/i).length).toBeGreaterThan(0)
    expect(screen.getByLabelText(/^body$/i)).not.toBeDisabled()
    expect(screen.getByRole('button', { name: 'Send for real' })).toBeInTheDocument()
    expect(state.emails[0].status).toBe('failed')
  })

  it('saves the encrypted Resend account from the small settings panel', async () => {
    const state = installFetch()
    render(<EmailPage />)

    const keyField = await screen.findByLabelText(/resend api key/i)
    fireEvent.change(keyField, {
      target: { value: 're_test_secret_key_123456789' },
    })
    fireEvent.change(screen.getByLabelText(/^from email$/i), {
      target: { value: 'owner@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/^from name \(optional\)$/i), {
      target: { value: 'Hilal' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save sending account' }))

    await waitFor(() => expect(screen.getByText('Sending account saved.')).toBeInTheDocument())
    const put = state.requests.find(
      (request) => request.method === 'PUT' && request.url === '/api/email/settings',
    )
    expect(put?.body).toEqual({
      provider: 'resend',
      api_key: 're_test_secret_key_123456789',
      from_email: 'owner@example.com',
      from_name: 'Hilal',
    })
    expect(screen.getByText(/Saved key: re_t…6789/i)).toBeInTheDocument()
    expect(screen.getByLabelText(/resend api key/i)).toHaveValue('')
    expect(screen.queryByDisplayValue('re_test_secret_key_123456789')).not.toBeInTheDocument()
    expect(screen.getByText('Resend ready')).toBeInTheDocument()
  })

  it('switches to SMTP, saves the encrypted fields, and shows the Gmail helper line', async () => {
    const state = installFetch()
    render(<EmailPage />)
    await screen.findByLabelText(/resend api key/i)

    fireEvent.click(screen.getByRole('button', { name: 'SMTP' }))
    expect(screen.queryByLabelText(/resend api key/i)).not.toBeInTheDocument()
    const host = screen.getByLabelText(/^host$/i)
    const port = screen.getByLabelText(/^port$/i)
    const username = screen.getByLabelText(/^username$/i)
    const password = screen.getByLabelText(/^password$/i)
    const tls = screen.getByLabelText(/^use tls$/i)
    expect(port).toHaveValue(465)
    expect(tls).toBeChecked()
    expect(
      screen.getByText(
        /For Gmail use smtp\.gmail\.com, port 465, your full Gmail address as username, and a 16-character Google app password — not your normal password\./i,
      ),
    ).toBeInTheDocument()

    fireEvent.change(host, { target: { value: 'smtp.gmail.com' } })
    fireEvent.change(port, { target: { value: '587' } })
    fireEvent.change(username, { target: { value: 'owner@gmail.com' } })
    fireEvent.change(password, { target: { value: 'abcdefghijklmnop' } })
    fireEvent.click(tls)
    fireEvent.change(screen.getByLabelText(/^from email$/i), {
      target: { value: 'owner@gmail.com' },
    })
    fireEvent.change(screen.getByLabelText(/^from name \(optional\)$/i), {
      target: { value: 'Hilal' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save sending account' }))

    await waitFor(() => expect(screen.getByText('Sending account saved.')).toBeInTheDocument())
    const put = state.requests.find(
      (request) => request.method === 'PUT' && request.url === '/api/email/settings',
    )
    expect(put?.body).toEqual({
      provider: 'smtp',
      host: 'smtp.gmail.com',
      port: 587,
      username: 'owner@gmail.com',
      password: 'abcdefghijklmnop',
      tls: false,
      from_email: 'owner@gmail.com',
      from_name: 'Hilal',
    })
    expect(screen.getByText('SMTP ready')).toBeInTheDocument()
    expect(screen.getByLabelText(/^password$/i)).toHaveValue('')
    expect(screen.queryByDisplayValue('abcdefghijklmnop')).not.toBeInTheDocument()
    expect(screen.getByText(/Saved password: ••••••••/i)).toBeInTheDocument()
    expect(screen.getByText('SMTP account saved')).toBeInTheDocument()
  })

  it('shows a saved SMTP account with a hidden password and an enabled send button', async () => {
    installFetch({ emails: [draftItem()], settings: SMTP_CONFIGURED })
    render(<EmailPage />)
    await waitFor(() => expect(screen.getByText('SMTP ready')).toBeInTheDocument())
    expect(screen.getByLabelText(/^host$/i)).toHaveValue('smtp.gmail.com')
    expect(screen.getByLabelText(/^port$/i)).toHaveValue(465)
    expect(screen.getByLabelText(/^username$/i)).toHaveValue('owner@gmail.com')
    expect(screen.getByLabelText(/^password$/i)).toHaveValue('')
    expect(screen.getByLabelText(/^use tls$/i)).toBeChecked()
    expect(screen.getByText(/Saved password: ••••••••/i)).toBeInTheDocument()

    await selectEmail(/invoice follow-up/i)
    expect(screen.getByRole('button', { name: 'Send for real' })).toBeEnabled()
    expect(screen.getByText(/now through SMTP/i)).toBeInTheDocument()
  })

  it('tests the SMTP connection without sending and shows the plain result', async () => {
    const state = installFetch()
    render(<EmailPage />)
    await screen.findByLabelText(/resend api key/i)
    fireEvent.click(screen.getByRole('button', { name: 'SMTP' }))
    expect(screen.getByRole('button', { name: 'Test connection' })).toBeDisabled()

    fireEvent.change(screen.getByLabelText(/^host$/i), {
      target: { value: 'smtp.gmail.com' },
    })
    fireEvent.change(screen.getByLabelText(/^username$/i), {
      target: { value: 'owner@gmail.com' },
    })
    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: 'abcdefghijklmnop' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }))

    expect(await screen.findByText(/No email was sent/i)).toBeInTheDocument()
    const testRequest = state.requests.find(
      (request) => request.url === '/api/email/settings/test',
    )
    expect(testRequest?.method).toBe('POST')
    expect(testRequest?.body).toEqual({
      host: 'smtp.gmail.com',
      port: 465,
      username: 'owner@gmail.com',
      password: 'abcdefghijklmnop',
      tls: true,
    })
    expect(
      state.requests.some(
        (request) => request.method === 'PUT' || request.url.endsWith('/send'),
      ),
    ).toBe(false)
  })

  it('shows a plain message when the SMTP connection test fails', async () => {
    installFetch({
      testError:
        'The SMTP server rejected the username or password. For Gmail, use your full Gmail address and a 16-character app password, not your normal password.',
    })
    render(<EmailPage />)
    await screen.findByLabelText(/resend api key/i)
    fireEvent.click(screen.getByRole('button', { name: 'SMTP' }))
    fireEvent.change(screen.getByLabelText(/^host$/i), {
      target: { value: 'smtp.gmail.com' },
    })
    fireEvent.change(screen.getByLabelText(/^username$/i), {
      target: { value: 'owner@gmail.com' },
    })
    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: 'wrong-password' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/rejected the username or password/i)
    expect(alert).toHaveTextContent(/app password/i)
  })
})
