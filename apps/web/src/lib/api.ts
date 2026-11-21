export type ChatRole = 'user' | 'assistant'
export type ChatSource = 'mock' | 'model'

export type ChatMessage = {
  id: number
  role: ChatRole
  content: string
  source: string | null
  created_at: string
}

export type Conversation = {
  id: string
  title: string
  created_at: string
  updated_at: string
  messages: ChatMessage[]
}

export type ChatReply = {
  conversation_id: string
  reply: string
  source: ChatSource
  created_at: string
}

export type Memory = {
  id: number
  fact: string
  created_at: string
  updated_at: string
}

// Same-origin by design: the Vite dev server proxies /api to the FastAPI backend.

export class ApiError extends Error {}

async function readDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    const detail = (body as { detail?: unknown })?.detail
    if (typeof detail === 'string') {
      return detail
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: string }
      return first.msg ?? 'The request was rejected.'
    }
  } catch {
    // The error body was not JSON; fall through to the status message.
  }
  return `The backend returned ${response.status} ${response.statusText}.`.trim()
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, init)
  } catch {
    throw new ApiError('Cannot reach the NexusCore backend. Is it running on port 8000?')
  }

  if (!response.ok) {
    throw new ApiError(await readDetail(response))
  }

  // 204 No Content (for example deleting a memory) has no body to parse.
  if (response.status === 204) {
    return undefined as T
  }

  return (await response.json()) as T
}

export function sendChat(message: string, conversationId?: string | null): Promise<ChatReply> {
  return request<ChatReply>('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, conversation_id: conversationId ?? null }),
  })
}

export function getConversation(conversationId: string): Promise<Conversation> {
  return request<Conversation>(`/api/conversations/${encodeURIComponent(conversationId)}`)
}

export function listMemories(): Promise<Memory[]> {
  return request<Memory[]>('/api/memories')
}

export function deleteMemory(memoryId: number): Promise<void> {
  return request<void>(`/api/memories/${memoryId}`, { method: 'DELETE' })
}
