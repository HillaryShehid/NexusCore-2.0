import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RouterProviderCatalog from '../components/RouterProviderCatalog'
import type {
  CatalogProviderState,
  OmniRoutePendingUpdate,
  RouterCatalogProvider,
  RouterProviderUsage,
} from '../lib/api'

type Seed = {
  id: string
  name: string
  tier: 'keyless' | 'free' | 'paid'
  tier_label: string
  keyless: boolean
  key_url: string | null
  good_for: string
  models: string[]
  free_note: string
  source: string
}

const SEEDS: Seed[] = [
  {
    id: 'pollinations',
    name: 'Pollinations',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Instant free chat and image generation with no account.',
    models: ['openai'],
    free_note: 'Free, no key. One reply every 45 seconds per IP.',
    source: 'curated',
  },
  {
    id: 'aihorde',
    name: 'AI Horde',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Crowdsourced open models on a shared volunteer queue.',
    models: ['koboldcpp/Apertus-v1.5-8B', 'Qwen/Qwen3.8-Flash-Next'],
    free_note: 'Free, no key. Shared queue.',
    source: 'curated',
  },
  {
    id: 'groq',
    name: 'Groq',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://console.groq.com/keys',
    good_for: 'Very fast open models and Whisper speech-to-text.',
    models: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant'],
    free_note: 'Free plan with per-model daily token limits.',
    source: 'curated',
  },
  {
    id: 'gemini',
    name: 'Google Gemini',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://aistudio.google.com/apikey',
    good_for: 'Large-context chat, vision and video.',
    models: ['gemini-2.5-flash', 'gemini-2.5-pro'],
    free_note: 'Free tier through Google AI Studio.',
    source: 'curated',
  },
  {
    id: 'openrouter',
    name: 'OpenRouter',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://openrouter.ai/keys',
    good_for: 'One key for many free community models.',
    models: ['qwen/qwen3-coder:free', 'meta-llama/llama-3.3-70b-instruct:free'],
    free_note: 'Free models with a shared daily request limit.',
    source: 'curated',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    tier: 'paid',
    tier_label: 'Paid',
    keyless: false,
    key_url: 'https://platform.openai.com/api-keys',
    good_for: "OpenAI's GPT models through the official API.",
    models: ['gpt-5.4-mini', 'gpt-5.4'],
    free_note: 'Paid API usage; prepaid credits or billing required.',
    source: 'curated',
  },
]

type CatalogFixture = {
  states: Record<
    string,
    {
      state: CatalogProviderState
      masked_key?: string | null
      last_error?: string | null
      healthState?: string
      healthLabel?: string
    }
  >
  pending: OmniRoutePendingUpdate[]
  lastChecked: string | null
  appliedNow: Array<{ id: string; kind: string; summary: string }>
  canManage: boolean
  usage: Record<string, RouterProviderUsage>
}

function usage(overrides: Partial<RouterProviderUsage> = {}): RouterProviderUsage {
  return {
    day: '2026-12-15',
    requests: 0,
    requests_last_minute: 0,
    tokens_in: 0,
    tokens_out: 0,
    tokens_total: 0,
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
    ...overrides,
  }
}

let fixture: CatalogFixture

beforeEach(() => {
  fixture = {
    states: {
      pollinations: { state: 'connected' },
      aihorde: { state: 'not_connected' },
      groq: { state: 'not_connected' },
      gemini: { state: 'connected', masked_key: 'AIza…9x2a' },
      openrouter: { state: 'connected', masked_key: 'sk-or…1234' },
      openai: { state: 'error', masked_key: 'sk-o…4321', last_error: 'That key was rejected.' },
    },
    pending: [],
    lastChecked: null,
    appliedNow: [],
    canManage: true,
    usage: {
      openrouter: usage({
        requests: 42,
        requests_last_minute: 2,
        tokens_in: 900,
        tokens_out: 300,
        tokens_total: 1200,
        limits: { requests_per_minute: 20, requests_per_day: 50, tokens_per_day: null },
        published: true,
        limit_lines: [
          { kind: 'requests_per_minute', label: 'Requests per minute', used: 2, limit: 20, percent: 10 },
          { kind: 'requests_per_day', label: 'Requests per day', used: 42, limit: 50, percent: 84 },
        ],
        limit_percent: 84,
        near_limit: false,
        headline: '42 / 50 today',
      }),
      groq: usage({
        requests: 5,
        tokens_in: 1000,
        tokens_out: 500,
        tokens_total: 1500,
      }),
    },
  }
})

function catalogPayload() {
  const providers: RouterCatalogProvider[] = SEEDS.map((seed) => {
    const state = fixture.states[seed.id] ?? { state: 'not_connected' as const }
    const connected = state.state === 'connected'
    return {
      ...seed,
      state: state.state,
      working: connected,
      masked_key: state.masked_key ?? null,
      connected_keys: connected && !seed.keyless ? 1 : 0,
      last_error: state.last_error ?? null,
      limits: (fixture.usage[seed.id] ?? usage()).limits,
      usage: fixture.usage[seed.id] ?? usage(),
      health: {
        state: state.healthState ?? (connected ? 'healthy' : 'not_connected'),
        label: state.healthLabel ?? (connected ? 'Healthy' : 'Not connected'),
        detail: connected ? 'Ready for requests.' : null,
        cooldown_remaining: 0,
        successes: connected ? 4 : 0,
        failures: 0,
        timeouts: 0,
        rate_limits: 0,
        consecutive_failures: 0,
        last_success_at: null,
        last_failure_at: null,
        last_timeout_at: null,
        last_rate_limit_at: null,
        last_error: null,
        last_latency_ms: 0,
      },
    }
  })
  const groupTitle = {
    keyless: 'Ready with one click (no key)',
    free: 'Free tier — add a key',
    paid: 'Paid — add a key',
  } as const
  const groups = (['keyless', 'free', 'paid'] as const).map((tier) => ({
    id: tier,
    title: groupTitle[tier],
    providers: providers.filter((provider) => provider.tier === tier),
  }))
  const sync = {
    last_checked_at: fixture.lastChecked,
    source_commit: fixture.lastChecked ? '094a1aa1c0b2c54a4c4e3065948b3d4e9c1d0165' : null,
    source_tag: fixture.lastChecked ? 'v3.8.53' : null,
    source_release_name: fixture.lastChecked ? 'OmniRoute v3.8.53' : null,
    source_repo: 'cheaper-inference/OmniRoute',
    source_repo_url: 'https://github.com/cheaper-inference/OmniRoute',
    pending: fixture.pending,
    pending_count: fixture.pending.length,
    applyable_count: fixture.pending.filter((item) => item.applyable).length,
    applied: [],
    applied_count: 0,
    applied_now: fixture.appliedNow,
    errors: [],
    files: [],
    docs: {},
  }
  return {
    groups,
    providers,
    counts: {
      keyless: 2,
      free: 3,
      paid: 1,
      total: providers.length,
    },
    routing: {
      strategy: 'task',
      strategy_label: 'Task-aware',
      strategies: [
        { id: 'task', label: 'Task-aware', detail: 'Picks the best connected model for the task.' },
        { id: 'priority', label: 'Priority', detail: 'Uses the provider priority order first.' },
        { id: 'cheapest', label: 'Cheapest first', detail: 'Tries free providers before paid ones.' },
        { id: 'round_robin', label: 'Round robin', detail: 'Spreads requests across providers in turn.' },
      ],
      tasks: [
        {
          id: 'coding',
          label: 'Coding',
          detail: 'Writing and fixing code.',
          provider: 'openrouter',
          provider_name: 'OpenRouter',
          model: 'qwen/qwen3-coder:free',
          summary: 'OpenRouter · qwen/qwen3-coder:free',
        },
        {
          id: 'vision',
          label: 'Vision',
          detail: 'Any request with an image.',
          provider: 'gemini',
          provider_name: 'Google Gemini',
          model: 'gemini-2.5-flash',
          summary: 'Google Gemini · gemini-2.5-flash',
        },
      ],
      provider_health: {},
    },
    sync,
    notice:
      'Provider metadata derived from OmniRoute (https://github.com/cheaper-inference/OmniRoute), Copyright (c) 2026 diegosouzapw, used under the MIT License.',
    rule: 'Only providers that work from a hosted server with an API key or with no key are listed. Web-cookie, OAuth-subscription, local CLI and local-install providers are excluded.',
    can_manage: fixture.canManage,
    source: {
      repo: 'cheaper-inference/OmniRoute',
      repo_url: 'https://github.com/cheaper-inference/OmniRoute',
      baseline_commit: '094a1aa1c0b2c54a4c4e3065948b3d4e9c1d0165',
      license: 'MIT',
      copyright: 'Copyright (c) 2026 diegosouzapw',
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

function installFetch() {
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url.endsWith('/api/router/catalog') && method === 'GET') {
      return jsonResponse(catalogPayload())
    }
    if (url.includes('/api/router/usage/') && url.endsWith('/reset') && method === 'POST') {
      const providerId = url.split('/').at(-2) as string
      const current = fixture.usage[providerId] ?? usage()
      const reset = usage({
        ...current,
        requests: 0,
        requests_last_minute: 0,
        tokens_in: 0,
        tokens_out: 0,
        tokens_total: 0,
        limit_percent: 0,
        near_limit: false,
        limit_lines: current.limit_lines.map((line) => ({ ...line, used: 0, percent: 0 })),
        headline: current.limits.requests_per_day
          ? `0 / ${current.limits.requests_per_day} today`
          : current.limits.tokens_per_day
            ? `0 / ${current.limits.tokens_per_day} tokens today`
            : current.limits.requests_per_minute
              ? `0 / ${current.limits.requests_per_minute} requests per minute`
              : 'No published limit',
      })
      fixture.usage[providerId] = reset
      return jsonResponse(reset)
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/connect')) {
      const providerId = url.split('/').at(-2) as string
      const seed = SEEDS.find((item) => item.id === providerId)
      const key = String(body.api_key ?? '')
      if (key.includes('bad')) {
        fixture.states[providerId] = {
          state: 'error',
          masked_key: 'sk-b…9999',
          last_error: 'That key was rejected.',
        }
        return jsonResponse({
          provider_id: providerId,
          provider: catalogPayload().providers.find((item) => item.id === providerId),
          worked: false,
          error: 'That key was rejected.',
          reply: null,
          model: seed?.models[0] ?? null,
          latency_ms: 25,
          tokens: 0,
          message: `${seed?.name} failed the test: That key was rejected.`,
        })
      }
      fixture.states[providerId] = { state: 'connected', masked_key: 'gsk_…9999' }
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        worked: true,
        error: null,
        reply: 'OK',
        model: seed?.models[0] ?? null,
        latency_ms: 120,
        tokens: 2,
        message: `Connected ${seed?.name}. Test worked.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/test')) {
      const providerId = url.split('/').at(-2) as string
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        worked: true,
        error: null,
        reply: 'OK',
        model: 'test-model',
        latency_ms: 90,
        tokens: 2,
        message: 'Test worked.',
      })
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/enable')) {
      const providerId = url.split('/').at(-2) as string
      const seed = SEEDS.find((item) => item.id === providerId)
      fixture.states[providerId] = { state: 'connected' }
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        worked: true,
        error: null,
        reply: null,
        model: null,
        latency_ms: 0,
        tokens: 0,
        message: `${seed?.name} is enabled. It needs no key and is ready for auto-routing.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && method === 'DELETE') {
      const providerId = url.split('/').at(-1) as string
      const seed = SEEDS.find((item) => item.id === providerId)
      fixture.states[providerId] = { state: 'not_connected' }
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        removed_keys: seed?.keyless ? 0 : 1,
        disabled_keyless: Boolean(seed?.keyless),
        message: `Removed ${seed?.name} from this account.`,
      })
    }
    if (url.endsWith('/api/router/catalog/omniroute/sync')) {
      fixture.lastChecked = '2026-12-15T12:00:00+00:00'
      fixture.pending = [
        {
          id: 'newlab',
          name: 'New Lab',
          kind: 'new_provider',
          summary: 'New provider in OmniRoute: New Lab (paid).',
          current: null,
          candidate: {
            key_url: 'https://newlab.example/keys',
            tier: 'paid',
            base_url: 'https://api.newlab.example/v1',
          },
          applyable: true,
        },
        {
          id: 'groq',
          name: 'Groq',
          kind: 'free_tier_changed',
          summary: 'Groq changed from free to paid in OmniRoute.',
          current: { tier: 'free' },
          candidate: { tier: 'paid' },
          applyable: true,
        },
        {
          id: 'badnew',
          name: 'Bad New',
          kind: 'new_provider',
          summary: 'New provider in OmniRoute: Bad New (paid).',
          current: null,
          candidate: { tier: 'paid' },
          applyable: false,
        },
      ]
      return jsonResponse(catalogPayload().sync)
    }
    if (url.endsWith('/api/router/catalog/omniroute/apply')) {
      const ids: string[] = Array.isArray(body.ids) ? body.ids : []
      const applied = fixture.pending.filter((item) => ids.includes(item.id) && item.applyable)
      fixture.pending = fixture.pending.filter(
        (item) => !(ids.includes(item.id) && item.applyable),
      )
      fixture.appliedNow = applied.map((item) => ({
        id: item.id,
        kind: item.kind,
        summary: item.summary,
      }))
      return jsonResponse({ ...catalogPayload().sync, applied_now: fixture.appliedNow })
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
}

function catalogPanel(): HTMLElement {
  const heading = screen.getByRole('heading', { name: 'Provider catalog' })
  const panel = heading.closest('article')
  if (!panel) throw new Error('Provider catalog panel not found')
  return panel
}

function providerButton(name: string): HTMLElement {
  const buttons = within(catalogPanel()).getAllByRole('button', {
    name: new RegExp(name, 'i'),
  })
  const header = buttons.find((button) => button.hasAttribute('aria-pressed'))
  if (!header) throw new Error(`Provider button for ${name} not found`)
  return header
}

function providerRow(name: string): HTMLElement {
  const row = providerButton(name).closest('li')
  if (!row) throw new Error(`Provider row for ${name} not found`)
  return row
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Router provider catalog', () => {
  it('shows the three groups with badges and connection states', async () => {
    installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByRole('heading', { name: 'Provider catalog' })
    expect(
      screen.getByRole('heading', { name: 'Ready with one click (no key)' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Free tier — add a key' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Paid — add a key' })).toBeInTheDocument()

    const groq = providerButton('Groq')
    expect(within(groq).getByText('Free tier')).toBeInTheDocument()
    expect(within(groq).getByText('Not connected')).toBeInTheDocument()
    const gemini = providerButton('Google Gemini')
    expect(within(gemini).getByText('Connected')).toBeInTheDocument()
    const openai = providerButton('OpenAI')
    expect(within(openai).getByText('Paid')).toBeInTheDocument()
    expect(within(openai).getByText('Error')).toBeInTheDocument()
  })

  it('opens the provider panel, links the real key page and connects with one click', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    await waitFor(() => expect(providerButton('Groq')).toBeInTheDocument())
    fireEvent.click(providerButton('Groq'))

    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /Groq provider panel/i,
    })
    expect(
      within(panel).getByText('Very fast open models and Whisper speech-to-text.'),
    ).toBeInTheDocument()
    expect(within(panel).getByText('llama-3.3-70b-versatile')).toBeInTheDocument()
    const link = within(panel).getByRole('link', { name: 'Get a key' })
    expect(link).toHaveAttribute('href', 'https://console.groq.com/keys')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')

    const field = within(panel).getByLabelText(/api key/i)
    fireEvent.change(field, { target: { value: 'gsk_new_secret_key_999999' } })
    fireEvent.click(within(panel).getByRole('button', { name: /connect & test/i }))

    await waitFor(() => expect(within(panel).getByText(/Worked\./)).toBeInTheDocument())
    expect(within(panel).getByText(/Reply “OK”/)).toBeInTheDocument()
    expect(within(panel).getByText('gsk_…9999')).toBeInTheDocument()
    expect(within(panel).getByText('Connected')).toBeInTheDocument()
    expect(within(panel).getByLabelText(/api key/i)).toHaveValue('')
    const post = requests.find((item) => item.url.endsWith('/providers/groq/connect'))
    expect(post?.method).toBe('POST')
    expect(post?.body).toEqual({ api_key: 'gsk_new_secret_key_999999', model: null })
  })

  it('shows a failed test with its reason and marks the provider row as error', async () => {
    installFetch()
    render(<RouterProviderCatalog />)

    await waitFor(() => expect(providerButton('Groq')).toBeInTheDocument())
    fireEvent.click(providerButton('Groq'))
    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /Groq provider panel/i,
    })
    fireEvent.change(within(panel).getByLabelText(/api key/i), {
      target: { value: 'gsk_bad_secret_key_999999' },
    })
    fireEvent.click(within(panel).getByRole('button', { name: /connect & test/i }))

    await waitFor(() =>
      expect(within(panel).getByText(/Failed\./)).toBeInTheDocument(),
    )
    expect(within(panel).getByText(/That key was rejected\./)).toBeInTheDocument()
    expect(within(panel).getByText('Error')).toBeInTheDocument()
    expect(providerButton('Groq')).toHaveTextContent('Error')
  })

  it('enables a keyless provider with one click and no key field', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    fireEvent.click(await screen.findByRole('button', { name: /AI Horde/ }))
    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /AI Horde provider panel/i,
    })
    expect(within(panel).queryByLabelText(/api key/i)).not.toBeInTheDocument()
    expect(within(panel).queryByRole('link', { name: /get a key/i })).not.toBeInTheDocument()
    expect(within(panel).getByText('koboldcpp/Apertus-v1.5-8B')).toBeInTheDocument()

    fireEvent.click(within(panel).getByRole('button', { name: 'Enable' }))

    await waitFor(() => expect(within(panel).getByText(/Worked\./)).toBeInTheDocument())
    expect(within(panel).getByText('Connected')).toBeInTheDocument()
    expect(within(panel).getByText(/needs no key/i)).toBeInTheDocument()
    const post = requests.find((item) => item.url.endsWith('/providers/aihorde/enable'))
    expect(post?.method).toBe('POST')
    expect(post?.body).toBeUndefined()
  })

  it('removes a connected provider in one click', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    await waitFor(() => expect(providerButton('Google Gemini')).toBeInTheDocument())
    fireEvent.click(providerButton('Google Gemini'))
    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /Google Gemini provider panel/i,
    })
    expect(within(panel).getByText('AIza…9x2a')).toBeInTheDocument()
    fireEvent.click(within(panel).getByRole('button', { name: /remove provider/i }))

    await waitFor(() =>
      expect(within(panel).getByText(/Removed Google Gemini from this account\./)).toBeInTheDocument(),
    )
    expect(within(panel).getByText('Not connected')).toBeInTheDocument()
    const removed = requests.find(
      (item) => item.method === 'DELETE' && item.url.endsWith('/providers/gemini'),
    )
    expect(removed).toBeDefined()
  })

  it('checks OmniRoute for updates and applies a flagged change for review', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    fireEvent.click(await screen.findByRole('button', { name: /check omniroute for updates/i }))

    await screen.findByText('New provider in OmniRoute: New Lab (paid).')
    expect(screen.getAllByText('New provider')).toHaveLength(2)
    expect(screen.getByText('Changed free tier')).toBeInTheDocument()
    expect(screen.getByText(/Last checked:/)).toBeInTheDocument()
    expect(screen.getByText(/Release: v3\.8\.53/)).toBeInTheDocument()
    expect(screen.getByText(/Pinned commit:/)).toBeInTheDocument()
    expect(screen.getByText('Needs manual review')).toBeInTheDocument()
    expect(screen.getByText(/change\(s\) to review/)).toBeInTheDocument()
    expect(screen.getByText(/MIT License/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Apply update for New Lab' }))

    await screen.findByText(/Applied 1 update\(s\) to the catalog\./)
    const apply = requests.find((item) => item.url.endsWith('/catalog/omniroute/apply'))
    expect(apply?.body).toEqual({ ids: ['newlab'] })
    await waitFor(() =>
      expect(
        screen.queryByText('New provider in OmniRoute: New Lab (paid).'),
      ).not.toBeInTheDocument(),
    )
    expect(screen.getByText('Changed free tier')).toBeInTheDocument()
  })

  it('shows catalog sync read-only for a non-owner account', async () => {
    fixture.canManage = false
    fixture.lastChecked = '2026-12-15T12:00:00+00:00'
    fixture.pending = [
      {
        id: 'groq',
        name: 'Groq',
        kind: 'free_tier_changed',
        summary: 'Groq changed from free to paid in OmniRoute.',
        current: { tier: 'free' },
        candidate: { tier: 'paid' },
        applyable: true,
      },
    ]
    installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByRole('heading', { name: 'Provider catalog' })
    expect(
      screen.queryByRole('button', { name: /check omniroute for updates/i }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByText(/Only the owner can check OmniRoute for updates or apply changes\./),
    ).toBeInTheDocument()
    expect(screen.getByText('Owner review only')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /apply update/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /apply all ready/i })).not.toBeInTheDocument()
  })

  it('shows used today, the published limit and no published limit under provider rows', async () => {
    installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByText('42 / 50 today')
    const openrouter = providerRow('OpenRouter')
    expect(within(openrouter).getByText('42 / 50 today')).toBeInTheDocument()
    expect(within(openrouter).getByText(/Requests per day: 42 \/ 50 \(84%\)/)).toBeInTheDocument()
    expect(within(openrouter).getByText(/Requests per minute: 2 \/ 20 \(10%\)/)).toBeInTheDocument()
    expect(within(openrouter).getByText(/42 requests today · 1,200 tokens/)).toBeInTheDocument()

    const groq = providerRow('Groq')
    expect(within(groq).getByText('No published limit')).toBeInTheDocument()
    expect(within(groq).getByText(/5 requests today · 1,500 tokens/)).toBeInTheDocument()
    expect(within(groq).queryByText(/Requests per day:/)).not.toBeInTheDocument()
    expect(within(groq).queryByText(/Tokens per day:/)).not.toBeInTheDocument()
  })

  it('resets today\'s counter from the provider row and updates the display', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByText('42 / 50 today')
    fireEvent.click(
      within(providerRow('OpenRouter')).getByRole('button', {
        name: "Reset today's usage for OpenRouter",
      }),
    )

    await screen.findByText("Reset today's counter for OpenRouter.")
    await waitFor(() =>
      expect(within(providerRow('OpenRouter')).getByText('0 / 50 today')).toBeInTheDocument(),
    )
    expect(
      within(providerRow('OpenRouter')).getByText(/Requests per day: 0 \/ 50 \(0%\)/),
    ).toBeInTheDocument()
    expect(
      within(providerRow('OpenRouter')).getByText(/0 requests today · 0 tokens/),
    ).toBeInTheDocument()
    const reset = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/usage/openrouter/reset'),
    )
    expect(reset).toBeDefined()
    // A provider with no usage and no connection has no reset control.
    expect(
      within(providerRow('AI Horde')).queryByRole('button', { name: /Reset today's usage/ }),
    ).not.toBeInTheDocument()
    // A disconnected provider with saved usage can still reset its own counter.
    expect(
      within(providerRow('Groq')).getByRole('button', { name: /Reset today's usage/ }),
    ).toBeInTheDocument()
  })
})

describe('RouterProviderCatalog routing brain', () => {
  it('shows task model choices and live provider health in catalog rows', async () => {
    fixture.states.gemini = {
      state: 'connected',
      masked_key: 'AIza…9x2a',
      healthState: 'cooling_down',
      healthLabel: 'Cooling down',
    }
    fixture.states.groq = {
      state: 'connected',
      masked_key: 'gsk_…1234',
      healthState: 'no_models',
      healthLabel: 'No models',
    }
    installFetch()
    render(<RouterProviderCatalog />)

    const heading = await screen.findByRole('heading', { name: 'Model choice by task' })
    const panel = heading.closest('article') as HTMLElement
    expect(within(panel).getByText(/Current strategy:/)).toBeInTheDocument()
    expect(within(panel).getAllByText('Task-aware').length).toBeGreaterThan(0)
    expect(within(panel).getByText('Coding')).toBeInTheDocument()
    expect(within(panel).getByText('OpenRouter · qwen/qwen3-coder:free')).toBeInTheDocument()
    expect(within(panel).getByText('Google Gemini · gemini-2.5-flash')).toBeInTheDocument()
    expect(within(panel).getByText('Cooling down')).toBeInTheDocument()
    expect(within(panel).getByText('No models')).toBeInTheDocument()
    expect(within(panel).getAllByText('Healthy').length).toBeGreaterThan(0)
  })
})
