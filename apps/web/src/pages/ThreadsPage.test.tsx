import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ThreadsPage from './ThreadsPage'
import type { ThreadDetail, ThreadSummary } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const directThread: ThreadSummary = {
  id: 't1',
  name: 'Budget review',
  kind: 'direct',
  created_by: 'local-owner',
  created_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:05:00+00:00',
  members: [
    {
      id: 'local-owner',
      display_name: 'Hilal',
      email: null,
      role: 'owner',
      joined_at: '2026-12-01T09:00:00+00:00',
    },
    {
      id: 'person-2',
      display_name: 'Jane Doe',
      email: 'jane@example.com',
      role: 'member',
      joined_at: '2026-12-02T09:00:00+00:00',
    },
  ],
  message_count: 1,
  unread_count: 1,
  is_member: true,
  last_message: {
    id: 1,
    author_id: 'person-2',
    author_name: 'Jane Doe',
    body: 'It is approved.',
    created_at: '2026-12-14T10:05:00+00:00',
  },
}

const directDetail: ThreadDetail = {
  ...directThread,
  unread_count: 1,
  messages: [
    {
      id: 1,
      author_id: 'person-2',
      author_name: 'Jane Doe',
      body: 'It is approved.',
      created_at: '2026-12-14T10:05:00+00:00',
    },
  ],
}

function installFetch(options: {
  threads?: ThreadSummary[]
  detail?: ThreadDetail
  readOnly?: boolean
  createBody?: { current: unknown }
}) {
  const requests: { url: string; method: string; body?: unknown }[] = []
  const threads = options.threads ?? [directThread]
  const detail = options.detail ?? directDetail

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url.endsWith('/api/threads?kind=direct') && method === 'GET') {
      return jsonResponse(threads)
    }
    if (url.endsWith('/api/threads?kind=shared') && method === 'GET') {
      return jsonResponse(threads)
    }
    if (url.endsWith('/api/threads/t1') && method === 'GET') {
      return jsonResponse(detail)
    }
    if (url.endsWith('/api/threads/t2') && method === 'GET') {
      return jsonResponse({ ...threads[0], messages: [] })
    }
    if (url.endsWith('/api/threads/t1/read') && method === 'POST') {
      return jsonResponse({}, 204)
    }
    if (url.endsWith('/api/threads/t1/messages') && method === 'POST') {
      return jsonResponse(
        {
          id: 2,
          author_id: 'local-owner',
          author_name: 'Hilal',
          body: body.body,
          created_at: '2026-12-14T10:06:00+00:00',
        },
        201,
      )
    }
    if (url.endsWith('/api/threads') && method === 'POST') {
      if (options.createBody) options.createBody.current = body
      const created: ThreadSummary = {
        ...directThread,
        id: 't2',
        name: body.name,
        message_count: 0,
        unread_count: 0,
        last_message: null,
      }
      threads.push(created)
      return jsonResponse(created, 201)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })

  vi.stubGlobal('fetch', fetchMock)
  return { requests, threads, detail }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Messages and Team Chat', () => {
  it('shows stored messages, members and clears the unread count on open', async () => {
    const { requests } = installFetch({})
    render(<ThreadsPage kind="direct" />)

    expect(await screen.findByText('Budget review')).toBeInTheDocument()
    expect(await screen.findByText('It is approved.')).toBeInTheDocument()
    expect(screen.getByText('Hilal · Jane Doe')).toBeInTheDocument()

    await waitFor(() =>
      expect(requests.some((item) => item.url.endsWith('/api/threads/t1/read'))).toBe(
        true,
      ),
    )
    expect(screen.queryByLabelText('1 unread')).not.toBeInTheDocument()
  })

  it('sends a message to the selected thread', async () => {
    const { requests } = installFetch({})
    render(<ThreadsPage kind="direct" />)
    await screen.findByText('It is approved.')

    fireEvent.change(screen.getByLabelText('Message'), {
      target: { value: 'The budget is approved.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => {
      const post = requests.find(
        (item) => item.method === 'POST' && item.url.endsWith('/t1/messages'),
      )
      expect(post?.body).toEqual({ body: 'The budget is approved.' })
    })
    expect(screen.getByLabelText('Message')).toHaveValue('')
  })

  it('starts a direct thread with one invited account', async () => {
    const createBody = { current: null as unknown }
    installFetch({ createBody, threads: [] })
    render(<ThreadsPage kind="direct" />)

    await screen.findByText(/No direct messages yet/i)
    fireEvent.change(screen.getByLabelText('Thread name'), {
      target: { value: 'Supplier call' },
    })
    fireEvent.change(screen.getByLabelText('Invite one account by email'), {
      target: { value: 'jane.doe@example.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Start direct message' }))

    await waitFor(() =>
      expect(screen.getByText('Supplier call is ready.')).toBeInTheDocument(),
    )
    expect(createBody.current).toEqual({
      name: 'Supplier call',
      kind: 'direct',
      member_emails: ['jane.doe@example.com'],
    })
  })

  it('shows a shared thread read-only to a non-member', async () => {
    const readOnlyThread: ThreadDetail = {
      ...directDetail,
      kind: 'shared',
      is_member: false,
      unread_count: 0,
    }
    installFetch({
      threads: [{ ...readOnlyThread, last_message: readOnlyThread.messages[0] }],
      detail: readOnlyThread,
      readOnly: true,
    })
    render(<ThreadsPage kind="shared" />)

    expect(await screen.findByText('It is approved.')).toBeInTheDocument()
    expect(screen.getByText(/Read only\. You are not a member/i)).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
  })
})
