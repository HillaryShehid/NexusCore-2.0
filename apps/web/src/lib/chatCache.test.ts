import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  getConversation,
  listConversations,
  resetConversationCache,
  sendChat,
  type Conversation,
  type ConversationSummary,
} from './api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

afterEach(() => {
  vi.unstubAllGlobals()
  resetConversationCache()
})

describe('chat request cache', () => {
  it('reuses list and open-chat reads, then refreshes after a sent message', async () => {
    let list: ConversationSummary[] = [
      {
        id: 'conv-1',
        title: 'Roof plan',
        created_at: '2026-12-14T10:00:00+00:00',
        updated_at: '2026-12-14T10:05:00+00:00',
        message_count: 1,
      },
    ]
    let detail: Conversation = {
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
      ],
    }
    const calls: string[] = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input)
      calls.push(`${init?.method ?? 'GET'} ${path}`)
      if (path === '/api/conversations') return jsonResponse(list)
      if (path === '/api/conversations/conv-1') return jsonResponse(detail)
      if (path === '/api/chat') {
        detail = {
          ...detail,
          updated_at: '2026-12-14T10:06:00+00:00',
          messages: [
            ...detail.messages,
            {
              id: 2,
              role: 'user',
              content: 'New question',
              source: null,
              created_at: '2026-12-14T10:06:00+00:00',
            },
            {
              id: 3,
              role: 'assistant',
              content: 'New answer',
              source: 'mock',
              created_at: '2026-12-14T10:06:00+00:00',
            },
          ],
        }
        list = [{ ...list[0], message_count: 3, updated_at: detail.updated_at }]
        return jsonResponse({
          conversation_id: 'conv-1',
          reply: 'New answer',
          source: 'mock',
          created_at: '2026-12-14T10:06:00+00:00',
          user_message_id: 2,
          assistant_message_id: 3,
        })
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    expect((await listConversations())[0].message_count).toBe(1)
    expect((await getConversation('conv-1')).messages).toHaveLength(1)
    // Returning to the list or the chat within the short TTL uses cache.
    await listConversations()
    await getConversation('conv-1')
    expect(calls).toHaveLength(2)

    const reply = await sendChat('New question', 'conv-1')
    expect(reply.reply).toBe('New answer')
    // Sending itself does not refetch the whole conversation list.
    expect(calls).toEqual([
      'GET /api/conversations',
      'GET /api/conversations/conv-1',
      'POST /api/chat',
    ])

    const reopened = await getConversation('conv-1')
    expect(reopened.messages.map((message) => message.content)).toEqual([
      'The client approved the quote.',
      'New question',
      'New answer',
    ])
    const refreshedList = await listConversations()
    expect(refreshedList[0].message_count).toBe(3)
    expect(calls).toHaveLength(5)
  })
})
