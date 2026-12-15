import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RouterPage from './RouterPage'
import type { RouterKey, RouterStats } from '../lib/api'

type State = {
  mode: RouterStats['mode']
  last_provider: string | null
  keys: RouterKey[]
}

function key(overrides: Partial<RouterKey> = {}): RouterKey {
  return {
    id: 'key_1',
    label: 'Hilal — Groq 1',
    provider: 'groq',
    provider_name: 'Groq',
    masked_key: 'gsk_…3456',
    status: 'active',
    cooldown_remaining: 0,
    requests: 12,
    tokens: 2400,
    last_latency_ms: 180,
    last_error: null,
    read_only: false,
    ...overrides,
  }
}

function customKey(overrides: Partial<RouterKey> = {}): RouterKey {
  return key({
    id: 'custom_1',
    label: 'My gateway',
    provider: 'custom_1',
    provider_name: 'My gateway',
    masked_key: 'sk-l…6789',
    status: 'untested',
    custom: true,
    base_url: 'http://localhost:3001/v1',
    models: ['model-a', 'model-b'],
    selected_model: 'model-a',
    primary: true,
    verified: false,
    ...overrides,
  })
}

function statsPayload(state: State): RouterStats {
  return {
    mode: state.mode,
    last_provider: state.last_provider,
    total_keys: state.keys.length,
    active_keys: state.keys.filter((item) => item.status === 'active').length,
    total_requests: state.keys.reduce((total, item) => total + item.requests, 0),
    total_tokens: state.keys.reduce((total, item) => total + item.tokens, 0),
    keys: state.keys,
    custom_providers: state.keys.filter((item) => item.custom),
    providers: [
      { id: 'groq', name: 'Groq' },
      { id: 'cerebras', name: 'Cerebras' },
      { id: 'gemini', name: 'Google Gemini' },
      { id: 'mistral', name: 'Mistral' },
      { id: 'openrouter', name: 'OpenRouter' },
    ],
    keyless: [{ provider: 'pollinations', name: 'Pollinations (keyless)', model: 'openai' }],
    catalog: {
      synced_at: '2026-12-13T10:00:00+00:00',
      openrouter_free: 3,
      providers: 5,
    },
    grab: {
      started: true,
      finished: true,
      seconds: 300,
      captured: 1,
      captured_keys: [{ provider: 'groq', name: 'Groq', masked_key: 'gsk_…3456' }],
      errors: [],
      portals_opened: true,
    },
    usage_day: '2026-12-15',
    compression: {
      week_start: '2026-12-09',
      week_end: '2026-12-15',
      requests: 18,
      tokens_before: 12000,
      tokens_after: 7080,
      saved_tokens: 4920,
      saved_percent: 41,
      sentence: 'Saved 41% of tokens this week',
      modes: {
        strong: {
          requests: 12,
          tokens_before: 10000,
          tokens_after: 5800,
          saved_tokens: 4200,
          saved_percent: 42,
        },
        light: {
          requests: 6,
          tokens_before: 2000,
          tokens_after: 1280,
          saved_tokens: 720,
          saved_percent: 36,
        },
      },
    },
  }
}

function modelListsPayload() {
  return {
    keyless: {
      provider: 'pollinations',
      provider_name: 'Pollinations (keyless)',
      state: 'ready',
      models: [
        {
          id: 'openai',
          name: 'Pollinations text (keyless)',
          provider: 'pollinations',
          provider_name: 'Pollinations (keyless)',
          free: true,
          context_length: null,
          vision: false,
          note: 'Free, no account. One reply every 45 seconds per IP.',
        },
      ],
    },
    openrouter: {
      count: 3,
      synced_at: '2026-12-13T10:00:00+00:00',
      source: 'live',
      models: [
        {
          id: 'meta-llama/llama-3.3-70b-instruct:free',
          name: 'Llama 3.3 70B Instruct',
          provider: 'openrouter',
          provider_name: 'OpenRouter',
          free: true,
          context_length: 131072,
          vision: false,
          note: null,
        },
        {
          id: 'qwen/qwen3-coder:free',
          name: 'Qwen3 Coder',
          provider: 'openrouter',
          provider_name: 'OpenRouter',
          free: true,
          context_length: 262144,
          vision: false,
          note: null,
        },
        {
          id: 'qwen/qwen2.5-vl-72b-instruct:free',
          name: 'Qwen2.5 VL 72B',
          provider: 'openrouter',
          provider_name: 'OpenRouter',
          free: true,
          context_length: 32768,
          vision: true,
          note: null,
        },
      ],
    },
    grab: {
      state: 'finished',
      watching_for: [
        {
          provider: 'gemini',
          name: 'Google AI Studio',
          url: 'https://aistudio.google.com/apikey',
          automatic: true,
        },
        {
          provider: 'groq',
          name: 'Groq',
          url: 'https://console.groq.com/keys',
          automatic: true,
        },
        {
          provider: 'cerebras',
          name: 'Cerebras',
          url: 'https://cloud.cerebras.ai/',
          automatic: true,
        },
        {
          provider: 'mistral',
          name: 'Mistral',
          url: 'https://console.mistral.ai/api-keys',
          automatic: false,
        },
        {
          provider: 'openrouter',
          name: 'OpenRouter',
          url: 'https://openrouter.ai/keys',
          automatic: true,
        },
      ],
      last_result: {
        finished: true,
        seconds: 300,
        captured: 1,
        captured_keys: [
          { provider: 'groq', name: 'Groq', masked_key: 'gsk_…3456' },
        ],
        portals_opened: true,
        errors: [],
      },
    },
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

function installFetch(state: State) {
  const requests: { url: string; method: string; body?: unknown }[] = []

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url.endsWith('/api/router/stats')) {
      return jsonResponse(statsPayload(state))
    }
    if (url.endsWith('/api/router/models')) {
      return jsonResponse(modelListsPayload())
    }
    if (url.includes('/api/router/usage/') && url.endsWith('/reset') && method === 'POST') {
      const providerId = url.split('/').at(-2)
      const found = state.keys.find((item) => item.provider === providerId)
      if (found?.usage) {
        found.usage = {
          ...found.usage,
          requests: 0,
          requests_last_minute: 0,
          tokens_in: 0,
          tokens_out: 0,
          tokens_total: 0,
          limit_percent: 0,
          near_limit: false,
          limit_lines: found.usage.limit_lines.map((line) => ({ ...line, used: 0, percent: 0 })),
        }
        return jsonResponse(found.usage)
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    }
    if (url.endsWith('/api/router/custom-providers') && method === 'POST') {
      const created = customKey({
        id: 'custom_saved',
        label: body.name,
        provider: 'custom_saved',
        provider_name: body.name,
        base_url: body.base_url,
        models: body.models,
        primary: body.primary,
      })
      state.keys.push(created)
      return jsonResponse(created, 201)
    }
    if (url.includes('/api/router/custom-providers/') && url.endsWith('/test')) {
      return jsonResponse({
        reply: 'OK',
        provider: 'custom_1',
        provider_name: 'My gateway',
        key_label: 'My gateway',
        model: 'model-b',
        mode: state.mode,
        latency_ms: 12,
        tokens: 3,
      })
    }
    if (url.includes('/api/router/custom-providers/') && url.endsWith('/model')) {
      const id = url.split('/').at(-2)
      const found = state.keys.find((item) => item.id === id)
      if (found) {
        found.selected_model = body.model
      }
      return jsonResponse(found ?? { detail: 'Not found' }, found ? 200 : 404)
    }
    if (url.includes('/api/router/custom-providers/') && url.endsWith('/primary')) {
      const id = url.split('/').at(-2)
      const found = state.keys.find((item) => item.id === id)
      if (found) {
        found.primary = body.primary
      }
      return jsonResponse(found ?? { detail: 'Not found' }, found ? 200 : 404)
    }
    if (url.includes('/api/router/custom-providers/') && method === 'DELETE') {
      const id = url.split('/').pop()
      state.keys = state.keys.filter((item) => item.id !== id)
      return jsonResponse({}, 204)
    }
    if (url.endsWith('/api/router/keys') && method === 'POST') {
      const created = key({
        id: 'key_2',
        label: body.label,
        provider: body.provider,
        provider_name: 'Groq',
        masked_key: 'gsk_…9999',
        requests: 0,
        tokens: 0,
        last_latency_ms: 0,
      })
      state.keys.push(created)
      return jsonResponse(created, 201)
    }
    if (url.includes('/api/router/keys/') && method === 'DELETE') {
      const id = url.split('/').pop()
      state.keys = state.keys.filter((item) => item.id !== id)
      return jsonResponse({}, 204)
    }
    if (url.endsWith('/api/router/mode')) {
      state.mode = body.mode
      return jsonResponse({ mode: state.mode })
    }
    if (url.endsWith('/api/router/grab')) {
      return jsonResponse({ started: true, seconds: 300, message: 'Key grabber started.' })
    }
    if (url.endsWith('/api/router/test')) {
      state.last_provider = 'groq'
      return jsonResponse({
        reply: 'OK',
        provider: 'groq',
        provider_name: 'Groq',
        key_label: 'Hilal — Groq 1',
        model: 'llama-3.3-70b-versatile',
        mode: state.mode,
        latency_ms: 240,
        tokens: 9,
      })
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })

  vi.stubGlobal('fetch', fetchMock)
  return requests
}

function finderPanel(): HTMLElement {
  const panel = screen
    .getByRole('heading', { name: 'Free providers found' })
    .closest('article') as HTMLElement | null
  if (!panel) {
    throw new Error('Free providers panel not found')
  }
  return panel
}

function finderRow(name: string): HTMLElement {
  const row = within(finderPanel())
    .getAllByRole('listitem')
    .find((item) => within(item).queryByRole('heading', { name }))
  if (!row) {
    throw new Error(`No free provider row for ${name}`)
  }
  return row
}

let state: State

beforeEach(() => {
  state = {
    mode: 'task',
    last_provider: 'groq',
    keys: [
      key(),
      key({
        id: 'key_3',
        label: 'Talha — Gemini 1',
        provider: 'gemini',
        provider_name: 'Google Gemini',
        masked_key: 'AIza…9x2a',
        status: 'cooldown',
        cooldown_remaining: 42,
        requests: 3,
        tokens: 700,
        last_latency_ms: 620,
      }),
    ],
  }
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Router page', () => {
  it('shows the pool totals, masked keys and live status pills', async () => {
    installFetch(state)
    render(<RouterPage />)

    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    expect(screen.getByRole('heading', { name: 'NexusRoute' })).toBeInTheDocument()
    expect(screen.getByText('1 / 2')).toBeInTheDocument()
    expect(screen.getByText('15')).toBeInTheDocument()
    expect(screen.getByText('3,100')).toBeInTheDocument()
    expect(screen.getByText('Cooldown 42s')).toBeInTheDocument()
    expect(screen.getByText('Active')).toBeInTheDocument()
    expect(screen.getByText('AIza…9x2a')).toBeInTheDocument()
    // The full key never comes back from the API, and the page must not invent one.
    expect(screen.queryByDisplayValue(/gsk_…/)).not.toBeInTheDocument()
  })

  it('shows plain-word token savings and per-mode numbers', async () => {
    installFetch(state)
    render(<RouterPage />)

    expect(await screen.findByText('Saved 41% of tokens this week')).toBeInTheDocument()
    const panel = screen.getByText('Token compression').closest('article') as HTMLElement
    expect(
      within(panel).getByText(/12,000 → 7,080 estimated tokens across 18 requests/),
    ).toBeInTheDocument()
    expect(within(panel).getByText('Strong mode').parentElement?.textContent).toContain(
      '42% saved · 12 requests',
    )
    expect(within(panel).getByText('Light mode').parentElement?.textContent).toContain(
      '36% saved · 6 requests',
    )
    expect(
      within(panel).getByText(/System instructions and the newest user message are never changed/),
    ).toBeInTheDocument()
  })

  it('adds a key from the form and clears the password field', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    fireEvent.change(screen.getByLabelText(/owner \/ label/i), {
      target: { value: 'Zachariah — Groq 2' },
    })
    fireEvent.change(screen.getByLabelText(/api key/i), {
      target: { value: 'gsk_brand_new_key_9999' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add to pool/i }))

    await waitFor(() =>
      expect(screen.getByText(/Added Zachariah — Groq 2/)).toBeInTheDocument(),
    )

    const post = requests.find((item) => item.method === 'POST' && item.url.endsWith('/keys'))
    expect(post?.body).toEqual({
      label: 'Zachariah — Groq 2',
      provider: 'groq',
      api_key: 'gsk_brand_new_key_9999',
      base_url: null,
      model: null,
    })
    expect(screen.getByLabelText(/api key/i)).toHaveValue('')
  })

  it('starts the automatic key grabber', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: /auto-grab keys/i }))

    expect(await screen.findByText('Key grabber started.')).toBeInTheDocument()
    const post = requests.find((item) => item.url.endsWith('/api/router/grab'))
    expect(post?.body).toEqual({ seconds: 300 })
  })

  it('saves the routing strategy and reports a failed pool test', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    expect(screen.getByRole('button', { name: /task-aware/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /cheapest first/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /round robin/i })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /priority/i }))

    await waitFor(() => {
      const post = requests.find((item) => item.url.endsWith('/api/router/mode'))
      expect(post?.body).toEqual({ mode: 'priority' })
    })

    fireEvent.click(screen.getByRole('button', { name: /test pool/i }))
    await waitFor(() => expect(screen.getByText(/240 ms · 9 tokens/)).toBeInTheDocument())
  })

  it('shows custom provider usage and resets its own counter', async () => {
    state.keys = [
      key(),
      customKey({
        usage: {
          day: '2026-12-15',
          requests: 7,
          requests_last_minute: 1,
          tokens_in: 200,
          tokens_out: 100,
          tokens_total: 300,
          limits: {
            requests_per_minute: null,
            requests_per_day: null,
            tokens_per_day: null,
          },
          published: false,
          limit_lines: [],
          limit_percent: 0,
          near_limit: false,
          headline: 'No published limit',
        },
      }),
    ]
    const requests = installFetch(state)
    render(<RouterPage />)

    expect(await screen.findByText('No published limit')).toBeInTheDocument()
    const customPanel = screen
      .getByRole('heading', { name: 'Custom providers' })
      .closest('article') as HTMLElement
    expect(within(customPanel).getByText(/7 requests today · 300 tokens/)).toBeInTheDocument()
    fireEvent.click(
      within(customPanel).getByRole('button', {
        name: "Reset today's usage for My gateway",
      }),
    )

    expect(
      await screen.findByText("Reset today's counter for My gateway."),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(within(customPanel).getByText(/0 requests today · 0 tokens/)).toBeInTheDocument(),
    )
    const reset = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/usage/custom_1/reset'),
    )
    expect(reset).toBeDefined()
  })

  it('saves a custom provider with its models and a masked key', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    fireEvent.change(screen.getByLabelText(/provider name/i), {
      target: { value: 'My FreeLLMAPI' },
    })
    fireEvent.change(screen.getByLabelText(/custom base url/i), {
      target: { value: 'http://localhost:3001/v1' },
    })
    fireEvent.change(screen.getByLabelText(/custom provider key/i), {
      target: { value: 'sk-local-custom-123456789' },
    })
    fireEvent.change(screen.getByLabelText(/models \(comma-separated\)/i), {
      target: { value: 'model-a, model-b' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add custom provider/i }))

    await waitFor(() =>
      expect(screen.getByText(/Saved My FreeLLMAPI/)).toBeInTheDocument(),
    )
    const post = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/custom-providers'),
    )
    expect(post?.body).toEqual({
      name: 'My FreeLLMAPI',
      base_url: 'http://localhost:3001/v1',
      api_key: 'sk-local-custom-123456789',
      models: ['model-a', 'model-b'],
      primary: false,
    })
    expect(screen.getByLabelText(/custom provider key/i)).toHaveValue('')
    expect((await screen.findAllByText('Not tested')).length).toBeGreaterThan(0)
  })

  it('fills both FreeLLMAPI presets so only the key is left', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'FreeLLMAPI (hosted)' }))
    expect(screen.getByLabelText(/provider name/i)).toHaveValue('FreeLLMAPI (hosted)')
    expect(screen.getByLabelText(/custom base url/i)).toHaveValue(
      'https://api.freellmapi.ai/v1',
    )
    expect(screen.getByLabelText(/models \(comma-separated\)/i)).toHaveValue('auto')
    expect(screen.getByPlaceholderText(/sk_live/i)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/custom provider key/i), {
      target: { value: 'sk_live_hosted_key_123456' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add custom provider/i }))

    await waitFor(() =>
      expect(screen.getByText(/Saved FreeLLMAPI \(hosted\)/)).toBeInTheDocument(),
    )
    const post = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/custom-providers'),
    )
    expect(post?.body).toEqual({
      name: 'FreeLLMAPI (hosted)',
      base_url: 'https://api.freellmapi.ai/v1',
      api_key: 'sk_live_hosted_key_123456',
      models: ['auto'],
      primary: false,
    })

    fireEvent.click(screen.getByRole('button', { name: 'FreeLLMAPI (local)' }))
    expect(screen.getByLabelText(/custom base url/i)).toHaveValue(
      'http://localhost:3001/v1',
    )
    expect(screen.getByLabelText(/models \(comma-separated\)/i)).toHaveValue('auto')
    expect(
      screen.getByText('FreeLLMAPI (local) works only when the backend runs on your own computer.'),
    ).toBeInTheDocument()
  })

  it('tests one custom provider and shows the reply', async () => {
    state.keys.push(customKey())
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'My gateway', level: 3 })).toBeInTheDocument(),
    )

    fireEvent.change(screen.getByLabelText(/model picker for my gateway/i), {
      target: { value: 'model-b' },
    })
    await waitFor(() => {
      const selected = requests.find(
        (item) => item.method === 'POST' && item.url.endsWith('/model'),
      )
      expect(selected?.body).toEqual({ model: 'model-b' })
    })
    fireEvent.click(screen.getByRole('button', { name: /^test$/i }))

    await waitFor(() => expect(screen.getByText('“OK”')).toBeInTheDocument())
    const post = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/test'),
    )
    expect(post?.body).toEqual({ model: 'model-b' })
  })

  it('links every built-in provider to its real key page and lists the four steps', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    const help = screen.getByRole('heading', { name: /how to add a key/i }).parentElement
    expect(help).not.toBeNull()
    expect(within(help as HTMLElement).getAllByRole('listitem')).toHaveLength(4)
    expect(
      within(help as HTMLElement).getByText(/open the provider page from this form/i),
    ).toBeInTheDocument()
    expect(
      within(help as HTMLElement).getByText(/paste it in the API key field under Add a key/i),
    ).toBeInTheDocument()
    expect(
      within(help as HTMLElement).getByText(/press Add to pool/i),
    ).toBeInTheDocument()

    const pages = [
      ['groq', 'Open Groq Console', 'https://console.groq.com/keys'],
      ['cerebras', 'Open the Cerebras console', 'https://cloud.cerebras.ai/'],
      ['gemini', 'Open Google AI Studio', 'https://aistudio.google.com/apikey'],
      ['mistral', 'Open Mistral API keys', 'https://console.mistral.ai/api-keys'],
      ['openrouter', 'Open OpenRouter keys', 'https://openrouter.ai/keys'],
    ] as const

    for (const [id, label, url] of pages) {
      fireEvent.change(screen.getByLabelText(/^provider$/i), { target: { value: id } })
      const link = screen.getByRole('link', { name: label })
      expect(link).toHaveAttribute('href', url)
      expect(link).toHaveAttribute('target', '_blank')
      expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    }

    const signup = screen.getByRole('link', { name: 'Create a free OpenRouter account' })
    expect(signup).toHaveAttribute('href', 'https://openrouter.ai/sign-up')
    expect(signup).toHaveAttribute('target', '_blank')
    expect(signup).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('links each cloud free provider to its real key page and explains local providers', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    const panel = finderPanel()
    const rows = within(panel).getAllByRole('listitem')
    expect(rows).toHaveLength(7)

    const links = [
      ['Groq', 'https://console.groq.com/keys'],
      ['Cerebras', 'https://cloud.cerebras.ai/'],
      ['Google Gemini', 'https://aistudio.google.com/apikey'],
      ['Mistral', 'https://console.mistral.ai/api-keys'],
      ['OpenRouter', 'https://openrouter.ai/keys'],
    ] as const
    for (const [name, url] of links) {
      const row = rows.find((item) => within(item).queryByRole('heading', { name }))
      expect(row).toBeDefined()
      const link = within(row as HTMLElement).getByRole('link', {
        name: `Get a key from ${name}`,
      })
      expect(link).toHaveTextContent('Get a key')
      expect(link).toHaveAttribute('href', url)
      expect(link).toHaveAttribute('target', '_blank')
      expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    }

    for (const name of ['Ollama', 'LM Studio']) {
      const row = rows.find((item) => within(item).queryByRole('heading', { name }))
      expect(row).toBeDefined()
      const item = row as HTMLElement
      expect(within(item).queryByRole('link')).not.toBeInTheDocument()
      expect(within(item).getByText(/no signup page/i)).toBeInTheDocument()
      expect(
        within(item).getByRole('button', { name: `Use this provider: ${name}` }),
      ).toBeInTheDocument()
    }
  })

  it('filters the free provider finder with its search box', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    const panel = finderPanel()
    const search = within(panel).getByRole('searchbox', {
      name: /search free providers/i,
    })
    fireEvent.change(search, { target: { value: 'ollama' } })
    let rows = within(panel).getAllByRole('listitem')
    expect(rows).toHaveLength(1)
    expect(within(rows[0]).getByRole('heading', { name: 'Ollama' })).toBeInTheDocument()

    fireEvent.change(search, { target: { value: 'local' } })
    rows = within(panel).getAllByRole('listitem')
    expect(rows).toHaveLength(2)
    expect(within(panel).getByRole('heading', { name: 'Ollama' })).toBeInTheDocument()
    expect(within(panel).getByRole('heading', { name: 'LM Studio' })).toBeInTheDocument()

    fireEvent.change(search, { target: { value: 'no such provider' } })
    expect(within(panel).queryAllByRole('listitem')).toHaveLength(0)
    expect(within(panel).getByText(/no free provider matches/i)).toBeInTheDocument()

    fireEvent.change(search, { target: { value: '' } })
    expect(within(panel).getAllByRole('listitem')).toHaveLength(7)
  })

  it('jumps from the Key pool pill to the free provider finder', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Free providers found · 7' }))

    expect(
      within(finderPanel()).getByRole('searchbox', { name: /search free providers/i }),
    ).toHaveFocus()
  })

  it('opens the Add a key dialog prefilled for a cloud free provider', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    const groqRow = finderRow('Groq')
    const trigger = within(groqRow).getByRole('button', { name: 'Use this provider: Groq' })
    trigger.focus()
    fireEvent.click(trigger)

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('heading', { name: 'Add a key' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText(/^provider$/i)).toHaveValue('groq')
    expect(within(dialog).getByLabelText(/base url/i)).toHaveValue(
      'https://api.groq.com/openai/v1',
    )
    const keyField = within(dialog).getByLabelText(/api key/i)
    expect(keyField).toHaveFocus()
    expect(keyField).toHaveValue('')
    expect(within(dialog).queryByLabelText(/^model$/i)).not.toBeInTheDocument()

    fireEvent.change(keyField, { target: { value: 'gsk_dialog_key_123456' } })
    expect(keyField).toHaveValue('gsk_dialog_key_123456')
    fireEvent.keyDown(window, { key: 'Escape' })

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
    // The dialog shares the inline form state, so the typed key is still there.
    expect(screen.getByLabelText(/api key/i)).toHaveValue('gsk_dialog_key_123456')
  })

  it('opens the Add a key dialog for a local provider and saves it as a custom endpoint', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    const ollamaRow = finderRow('Ollama')
    fireEvent.click(
      within(ollamaRow).getByRole('button', { name: 'Use this provider: Ollama' }),
    )

    const dialog = await screen.findByRole('dialog')
    const providerField = within(dialog).getByLabelText(/^provider$/i)
    expect(providerField).toHaveValue('custom')
    expect(providerField).toHaveDisplayValue('Ollama (local endpoint)')
    expect(within(dialog).getByLabelText(/owner \/ label/i)).toHaveValue('Ollama')
    expect(within(dialog).getByLabelText(/base url/i)).toHaveValue(
      'http://127.0.0.1:11434/v1',
    )
    const keyField = within(dialog).getByLabelText(/api key/i)
    expect(keyField).toHaveFocus()
    expect(within(dialog).getByText(/no signup page for ollama/i)).toBeInTheDocument()

    fireEvent.change(keyField, { target: { value: 'ollama-local-key' } })
    fireEvent.change(within(dialog).getByLabelText(/^model$/i), {
      target: { value: 'llama3.1' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: /add to pool/i }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const post = requests.find((item) => item.method === 'POST' && item.url.endsWith('/keys'))
    expect(post?.body).toEqual({
      label: 'Ollama',
      provider: 'custom',
      api_key: 'ollama-local-key',
      base_url: 'http://127.0.0.1:11434/v1',
      model: 'llama3.1',
    })
  })

  it('opens the OpenRouter pill and lists the models behind the count', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    const trigger = screen.getByRole('button', {
      name: /3 free OpenRouter models found/i,
    })
    trigger.focus()
    fireEvent.click(trigger)

    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Free OpenRouter models')
    expect(within(dialog).getByRole('button', { name: /close model list/i })).toHaveFocus()
    expect(await within(dialog).findByText(/3 models/)).toBeInTheDocument()
    expect(
      within(dialog).getByText('meta-llama/llama-3.3-70b-instruct:free'),
    ).toBeInTheDocument()
    expect(within(dialog).getByText('qwen/qwen3-coder:free')).toBeInTheDocument()
    expect(
      within(dialog).getByText('qwen/qwen2.5-vl-72b-instruct:free'),
    ).toBeInTheDocument()
    expect(within(dialog).getAllByRole('row')).toHaveLength(4)
    expect(within(dialog).getAllByText('OpenRouter')).toHaveLength(3)
    const keysLink = within(dialog).getByRole('link', { name: 'Open OpenRouter keys' })
    expect(keysLink).toHaveAttribute('href', 'https://openrouter.ai/keys')
    expect(keysLink).toHaveAttribute('target', '_blank')
    expect(keysLink).toHaveAttribute('rel', 'noopener noreferrer')
    const signupLink = within(dialog).getByRole('link', {
      name: 'Create a free OpenRouter account',
    })
    expect(signupLink).toHaveAttribute('href', 'https://openrouter.ai/sign-up')
    expect(
      requests.some((item) => item.url.endsWith('/api/router/models')),
    ).toBe(true)

    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
  })

  it('opens the keyless pill and the key grabber pill with their real state', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: /keyless tier ready/i }))
    let dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('openai')).toBeInTheDocument()
    expect(within(dialog).getByText(/1 model/)).toBeInTheDocument()
    expect(within(dialog).getAllByText('Pollinations (keyless)').length).toBeGreaterThan(0)
    expect(
      within(dialog).getByText(/Free, no account. One reply every 45 seconds/i),
    ).toBeInTheDocument()
    expect(within(dialog).getByText(/this tier needs no key/i)).toBeInTheDocument()
    expect(within(dialog).queryByRole('link')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: /close model list/i }))
    fireEvent.click(screen.getByRole('button', { name: /key grabber: 1 captured/i }))

    dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Key grabber')
    expect(await within(dialog).findByText('Google AI Studio')).toBeInTheDocument()
    expect(within(dialog).getByText(/1 key captured/)).toBeInTheDocument()
    expect(within(dialog).getByText('gsk_…3456')).toBeInTheDocument()
    expect(
      within(dialog).getByText(/Open the page; add the key with the form/i),
    ).toBeInTheDocument()

    const portals = [
      'https://aistudio.google.com/apikey',
      'https://console.groq.com/keys',
      'https://cloud.cerebras.ai/',
      'https://console.mistral.ai/api-keys',
      'https://openrouter.ai/keys',
    ]
    for (const url of portals) {
      const link = within(dialog).getByRole('link', { name: url })
      expect(link).toHaveAttribute('href', url)
      expect(link).toHaveAttribute('target', '_blank')
      expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    }
  })

  it('deletes a key from the pool', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getByText('gsk_…3456')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Delete Hilal — Groq 1' }))

    await waitFor(() => expect(screen.queryByText('gsk_…3456')).not.toBeInTheDocument())
    expect(screen.getByText('AIza…9x2a')).toBeInTheDocument()
  })
})
