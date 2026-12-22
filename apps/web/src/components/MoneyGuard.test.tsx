import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { writeStored } from '../lib/storage'
import NexusPanel, { CONVERSATION_STORAGE_KEY } from './NexusPanel'

type Call = { path: string; body?: Record<string, unknown> }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const question =
  'This job may cost about $1.20, and your limit is $1.00. Run it anyway?'

const cost = {
  kind: 'paid_model_call',
  label: 'Chat model call',
  outcome: 'over',
  free: false,
  estimate_cents: 120,
  actual_cents: null,
  cost_cents: 120,
  line: 'This job may cost about $1.20',
  question,
  job_id: null,
  monthly_limit_cents: 500,
  job_limit_cents: 100,
  remaining_cents: 500,
  service: 'openai/gpt-4o-mini',
}

function mockChatApi(): Call[] {
  const calls: Call[] = []
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path === '/api/chat') {
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>
      calls.push({ path, body })
      if (body.approve_cost !== true) {
        return Promise.resolve(
          jsonResponse({ detail: { code: 'cost_guard', message: question, cost } }, 409),
        )
      }
      return Promise.resolve(
        jsonResponse({
          conversation_id: 'cost-thread',
          reply: 'Paid answer.',
          source: 'model',
          created_at: '2026-12-22T12:00:00Z',
          user_message_id: 10,
          assistant_message_id: 11,
          routing: {
            task: 'quick_chat',
            provider: 'openai',
            provider_name: 'OpenAI',
            model: 'gpt-4o-mini',
            cost_line: 'This job may cost about $0.04',
          },
          cost: {
            ...cost,
            outcome: 'approved',
            line: 'This job may cost about $0.04',
            actual_cents: 4,
            cost_cents: 4,
            job_id: 7,
          },
        }),
      )
    }
    if (path === '/api/memories') return Promise.resolve(jsonResponse([]))
    if (path === '/api/memory/settings') {
      return Promise.resolve(
        jsonResponse({ personal_enabled: true, global_enabled: true, enabled: true }),
      )
    }
    if (path === '/api/greeting') {
      return Promise.resolve(jsonResponse({ detail: 'No greeting.' }, 404))
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
}

afterEach(() => {
  vi.unstubAllGlobals()
  writeStored(CONVERSATION_STORAGE_KEY, null)
})

describe('money guard chat question', () => {
  it('stops a paid job, shows Run anyway and Cancel, then runs once with cost line', async () => {
    const calls = mockChatApi()
    render(<NexusPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'Nexus assistant' }))
    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'Hello there' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    const prompt = await screen.findByTestId('cost-guard-prompt')
    expect(prompt).toHaveTextContent(question)
    expect(screen.getByRole('button', { name: 'Run anyway' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument()
    expect(screen.getByLabelText('Message Nexus')).toHaveValue('Hello there')
    expect(screen.queryByText('Paid answer.')).not.toBeInTheDocument()
    expect(calls).toHaveLength(1)
    expect(calls[0].body?.approve_cost).toBeUndefined()

    fireEvent.click(screen.getByRole('button', { name: 'Run anyway' }))

    expect(await screen.findByText('Paid answer.')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByTestId('cost-guard-prompt')).not.toBeInTheDocument(),
    )
    expect(calls).toHaveLength(2)
    expect(calls[1].body?.approve_cost).toBe(true)
    expect(screen.getByTestId('nair-cost')).toHaveTextContent(
      'This job may cost about $0.04',
    )

    // The next job is asked again; approval was for one job only.
    fireEvent.change(screen.getByLabelText('Message Nexus'), {
      target: { value: 'One more thing' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByTestId('cost-guard-prompt')).toHaveTextContent(question)
    expect(calls).toHaveLength(3)
    expect(calls[2].body?.approve_cost).toBeUndefined()

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByTestId('cost-guard-prompt')).not.toBeInTheDocument(),
    )
    expect(screen.getByLabelText('Message Nexus')).toHaveValue('One more thing')
    expect(calls).toHaveLength(3)
  })
})
