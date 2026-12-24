import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RouterPage from './RouterPage'
import type {
  RouterCatalogProvider,
  RouterKey,
  RouterProviderCatalog as RouterProviderCatalogData,
  RouterStats,
} from '../lib/api'

type State = {
  mode: RouterStats['mode']
  last_provider: string | null
  keys: RouterKey[]
  keyless?: RouterStats['keyless']
  model_check?: RouterStats['model_check']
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
  const keyless = state.keyless ?? [
    { provider: 'pollinations', name: 'Pollinations (keyless)', model: 'openai' },
  ]
  const knownKeyModels = state.keys.reduce(
    (total, item) =>
      total + (item.models_known !== false && typeof item.model_count === 'number' ? item.model_count : 0),
    0,
  )
  const knownKeylessModels = keyless.reduce(
    (total, item) =>
      total + (item.models_known !== false && typeof item.model_count === 'number' ? item.model_count : 0),
    0,
  )
  const unknownKeys = state.keys.filter(
    (item) => item.models_known === false || typeof item.model_count !== 'number',
  ).length +
    keyless.filter(
      (item) => item.models_known === false || typeof item.model_count !== 'number',
    ).length
  return {
    mode: state.mode,
    last_provider: state.last_provider,
    total_keys: state.keys.length,
    active_keys: state.keys.filter((item) => item.status === 'active').length,
    total_models: knownKeyModels + knownKeylessModels,
    unknown_model_keys: unknownKeys,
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
    keyless,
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
    model_check: state.model_check,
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

function scoreboardFixture(): NonNullable<RouterStats['model_check']> {
  return {
    generated_at: '2026-12-22T09:57:31+00:00',
    run_id: 'run_honest_fixture',
    keys_saved: 3,
    keys_active: 2,
    keys_answered: 2,
    keyless_routes_total: 0,
    keyless_routes_answered: 0,
    models_unknown: 1,
    summary: {
      models_total: 3,
      models_answered: 1,
      models_failed: 1,
      models_not_tested: 1,
    },
    keys: [
      {
        key_id: 'key_groq',
        key_label: 'Hilal — Groq 1',
        provider: 'groq',
        provider_name: 'Groq',
        key_kind: 'key',
        status: 'active',
        models_unknown: false,
        models_error: null,
        models_listed: ['slow-model'],
        answered: ['slow-model'],
        failed: [],
        skipped: [],
      },
      {
        key_id: 'key_ovh',
        key_label: 'OVH key',
        provider: 'ovh',
        provider_name: 'OVHcloud AI Endpoints',
        key_kind: 'key',
        status: 'active',
        models_unknown: false,
        models_error: null,
        models_listed: ['fast-model'],
        answered: ['fast-model'],
        failed: [],
        skipped: [],
      },
      {
        key_id: 'key_mistral',
        key_label: 'Mistral key',
        provider: 'mistral',
        provider_name: 'Mistral',
        key_kind: 'key',
        status: 'cooldown',
        models_unknown: true,
        models_error: null,
        models_listed: [],
        answered: [],
        failed: [],
        skipped: [],
      },
    ],
    providers: [
      { id: 'groq', name: 'Groq' },
      { id: 'ovh', name: 'OVHcloud AI Endpoints' },
      { id: 'gemini', name: 'Google Gemini' },
    ],
    models: [
      {
        provider: 'groq',
        provider_name: 'Groq',
        model: 'slow-model',
        status: 'answered',
        reason: null,
        latency_ms: 900,
        checked_at: '2026-12-22T09:57:31+00:00',
        answered_count: 4,
        checks_count: 5,
        recent: ['answered', 'failed', 'answered', 'answered', 'answered'],
        trend: 'up',
      },
      {
        provider: 'ovh',
        provider_name: 'OVHcloud AI Endpoints',
        model: 'fast-model',
        status: 'answered',
        reason: null,
        latency_ms: 50,
        checked_at: '2026-12-22T09:57:31+00:00',
        answered_count: 2,
        checks_count: 2,
        recent: ['answered', 'answered'],
        trend: 'steady',
      },
      {
        provider: 'gemini',
        provider_name: 'Google Gemini',
        model: 'failed-model',
        status: 'failed',
        reason: 'No key saved in this pool.',
        latency_ms: 0,
        checked_at: '2026-12-22T09:57:31+00:00',
        answered_count: 0,
        checks_count: 2,
        recent: ['failed', 'failed'],
        trend: 'steady',
      },
    ],
    job: null,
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

const CATALOG_SEEDS = [
  {
    id: 'pollinations',
    name: 'Pollinations',
    tier: 'keyless' as const,
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Instant free chat with no account.',
    models: ['openai'],
    free_note: 'Free, no key. One reply every 45 seconds per IP.',
  },
  {
    id: 'aihorde',
    name: 'AI Horde',
    tier: 'keyless' as const,
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Crowdsourced open models on a shared volunteer queue.',
    models: ['koboldcpp/Apertus-v1.5-8B'],
    free_note: 'Free, no key. Shared queue.',
  },
  {
    id: 'groq',
    name: 'Groq',
    tier: 'free' as const,
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://console.groq.com/keys',
    good_for: 'Very fast open models and Whisper speech-to-text.',
    models: ['llama-3.3-70b-versatile'],
    free_note: 'Free plan with per-model daily token limits.',
  },
  {
    id: 'gemini',
    name: 'Google Gemini',
    tier: 'free' as const,
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://aistudio.google.com/apikey',
    good_for: 'Large-context chat, vision and video.',
    models: ['gemini-2.5-flash'],
    free_note: 'Free tier through Google AI Studio.',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    tier: 'paid' as const,
    tier_label: 'Paid',
    keyless: false,
    key_url: 'https://platform.openai.com/api-keys',
    good_for: "OpenAI's GPT models through the official API.",
    models: ['gpt-5.4-mini'],
    free_note: 'Paid API usage.',
  },
]

function catalogPayload(
  state: State,
  keylessEnabled: Set<string> = new Set(),
  providerErrors: Map<string, string> = new Map(),
): RouterProviderCatalogData {
  const providers: RouterCatalogProvider[] = CATALOG_SEEDS.map((seed) => {
    const matching = state.keys.filter((item) => !item.custom && item.provider === seed.id)
    const error = providerErrors.get(seed.id)
    const stateName = seed.keyless
      ? keylessEnabled.has(seed.id)
        ? 'connected'
        : 'not_connected'
      : error
        ? 'error'
        : matching.length
          ? 'connected'
          : 'not_connected'
    return {
      ...seed,
      state: stateName,
      working: stateName === 'connected',
      masked_key: matching[0]?.masked_key ?? null,
      connected_keys: seed.keyless ? 0 : matching.length,
      keys: seed.keyless
        ? []
        : matching.map((item) => ({
            id: item.id,
            label: item.label,
            provider: item.provider,
            provider_name: item.provider_name,
            masked_key: item.masked_key,
            status: item.status,
            cooldown_remaining: item.cooldown_remaining,
            requests: item.requests,
            tokens: item.tokens,
            last_latency_ms: item.last_latency_ms,
            last_error: item.last_error,
          })),
      last_error: error ?? matching[0]?.last_error ?? null,
      source: 'curated',
    }
  })
  const groupTitle = {
    keyless: 'Ready with one click (no key)',
    free: 'Free tier — add a key',
    paid: 'Paid — add a key',
  } as const
  return {
    groups: (['keyless', 'free', 'paid'] as const).map((tier) => ({
      id: tier,
      title: groupTitle[tier],
      providers: providers.filter((item) => item.tier === tier),
    })),
    providers,
    counts: {
      keyless: providers.filter((item) => item.tier === 'keyless').length,
      free: providers.filter((item) => item.tier === 'free').length,
      paid: providers.filter((item) => item.tier === 'paid').length,
      total: providers.length,
    },
    routing: {
      strategy: state.mode,
      strategy_label: 'Task-aware',
      strategies: [
        { id: 'task', label: 'Task-aware', detail: 'Best connected model for the task.' },
        { id: 'priority', label: 'Priority', detail: 'Uses the provider priority order first.' },
        { id: 'cheapest', label: 'Cheapest first', detail: 'Tries free providers first.' },
        { id: 'round_robin', label: 'Round robin', detail: 'Spreads requests in turn.' },
      ],
      tasks: [
        {
          id: 'coding',
          label: 'Coding',
          detail: 'Code and debugging.',
          provider: 'openrouter',
          provider_name: 'OpenRouter',
          model: 'qwen/qwen3-coder:free',
          summary: 'OpenRouter · qwen/qwen3-coder:free',
        },
      ],
      provider_health: {},
    },
    usage_day: '2026-12-15',
    sync: {
      last_checked_at: null,
      source_commit: null,
      source_tag: null,
      source_release_name: null,
      source_repo: 'cheaper-inference/OmniRoute',
      source_repo_url: 'https://github.com/cheaper-inference/OmniRoute',
      pending: [],
      pending_count: 0,
      applyable_count: 0,
      applied: [],
      applied_count: 0,
      errors: [],
      files: [],
      docs: {},
    },
    notice: 'Provider metadata derived from OmniRoute under the MIT License.',
    rule: 'Only hosted providers with a key or no key are listed.',
    source: {
      repo: 'cheaper-inference/OmniRoute',
      repo_url: 'https://github.com/cheaper-inference/OmniRoute',
      license: 'MIT',
    },
    can_manage: true,
  }
}

function installFetch(state: State) {
  const requests: { url: string; method: string; body?: unknown }[] = []
  const keylessEnabled = new Set<string>()
  const providerErrors = new Map<string, string>()

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url.endsWith('/api/router/catalog') && method === 'GET') {
      return jsonResponse(catalogPayload(state, keylessEnabled, providerErrors))
    }
    if (url.endsWith('/api/router/api-keys') && method === 'GET') {
      return jsonResponse([])
    }
    if (url.endsWith('/api/router/api-keys') && method === 'POST') {
      const created = {
        id: 'nrk_1',
        name: body.name,
        masked_key: 'nr_live_Ab12…cd34',
        rate_limit_per_minute: body.rate_limit_per_minute,
        requests: 0,
        created_at: '2026-12-15T12:00:00+00:00',
        last_used_at: null,
        key: 'nr_live_test_raw_key_once',
      }
      return jsonResponse(created, 201)
    }
    if (url.includes('/api/router/api-keys/') && method === 'DELETE') {
      return jsonResponse({}, 204)
    }
    if (url.endsWith('/api/router/requests') || url.includes('/api/router/requests?')) {
      return jsonResponse({
        items: [],
        total: 0,
        limit: 100,
        filters: { providers: [], statuses: ['success', 'error'] },
        stats: {
          requests: 0,
          successes: 0,
          errors: 0,
          success_rate: 0,
          avg_latency_ms: 0,
          tokens_in: 0,
          tokens_out: 0,
          compression_requests: 0,
          tokens_before: 0,
          tokens_saved: 0,
          compression_percent: 0,
          providers: [],
        },
      })
    }
    if (url.endsWith('/api/router/combos') && method === 'GET') {
      return jsonResponse({ tasks: [], options: [] })
    }
    if (url.includes('/api/router/combos/') && (method === 'PUT' || method === 'DELETE')) {
      return jsonResponse({ tasks: [], options: [] })
    }
    if (url.includes('/api/router/catalog/providers/') && url.includes('/keys/') && method === 'DELETE') {
      const segments = url.split('/')
      const keyId = decodeURIComponent(segments.at(-1) as string)
      const providerId = segments.at(-3) as string
      const removed = state.keys.find((item) => item.id === keyId)
      state.keys = state.keys.filter((item) => item.id !== keyId)
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload(state, keylessEnabled, providerErrors).providers.find(
          (item) => item.id === providerId,
        ),
        deleted_key_id: keyId,
        message: `Deleted ${removed?.label ?? 'key'}. Other keys are unchanged.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/connect')) {
      const providerId = url.split('/').at(-2) as string
      const seed = CATALOG_SEEDS.find((item) => item.id === providerId)
      if (!seed) return jsonResponse({ detail: 'Not found' }, 404)
      const apiKey = String(body.api_key ?? '')
      if (apiKey.includes('bad')) {
        providerErrors.set(providerId, 'That key was rejected.')
        return jsonResponse({
          provider_id: providerId,
          provider: catalogPayload(state, keylessEnabled, providerErrors).providers.find(
            (item) => item.id === providerId,
          ),
          worked: false,
          error: 'That key was rejected.',
          reply: null,
          model: seed.models[0],
          latency_ms: 25,
          tokens: 0,
          message: `${seed.name} failed the test: That key was rejected.`,
        })
      }
      providerErrors.delete(providerId)
      state.keys = state.keys.filter((item) => item.custom || item.provider !== providerId)
      state.keys.push(
        key({
          id: `key_${providerId}_new`,
          label: body.label || `${seed.name} key`,
          provider: providerId,
          provider_name: seed.name,
          masked_key: 'gsk_…9999',
          status: 'active',
          requests: 0,
          tokens: 0,
          last_latency_ms: 0,
        }),
      )
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload(state, keylessEnabled, providerErrors).providers.find(
          (item) => item.id === providerId,
        ),
        worked: true,
        error: null,
        reply: 'OK',
        model: seed.models[0],
        latency_ms: 120,
        tokens: 2,
        message: `Connected ${seed.name}. Test worked.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/enable')) {
      const providerId = url.split('/').at(-2) as string
      keylessEnabled.add(providerId)
      const seed = CATALOG_SEEDS.find((item) => item.id === providerId)
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload(state, keylessEnabled, providerErrors).providers.find(
          (item) => item.id === providerId,
        ),
        worked: true,
        error: null,
        reply: null,
        model: seed?.models[0] ?? null,
        latency_ms: 0,
        tokens: 0,
        message: `${seed?.name} is enabled. It needs no key and is ready for auto-routing.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/test')) {
      const providerId = url.split('/').at(-2) as string
      const seed = CATALOG_SEEDS.find((item) => item.id === providerId)
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload(state, keylessEnabled, providerErrors).providers.find(
          (item) => item.id === providerId,
        ),
        worked: true,
        error: null,
        reply: 'OK',
        model: seed?.models[0] ?? 'test-model',
        latency_ms: 90,
        tokens: 2,
        message: 'Test worked.',
      })
    }
    if (url.includes('/api/router/catalog/providers/') && method === 'DELETE') {
      const providerId = url.split('/').at(-1) as string
      const seed = CATALOG_SEEDS.find((item) => item.id === providerId)
      state.keys = state.keys.filter((item) => item.custom || item.provider !== providerId)
      keylessEnabled.delete(providerId)
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload(state, keylessEnabled, providerErrors).providers.find(
          (item) => item.id === providerId,
        ),
        removed_keys: seed?.keyless ? 0 : 1,
        disabled_keyless: Boolean(seed?.keyless),
        message: `Removed ${seed?.name} from this account.`,
      })
    }
    if (url.endsWith('/api/router/catalog/omniroute/sync')) {
      return jsonResponse({ ...catalogPayload(state).sync, last_checked_at: '2026-12-15T12:00:00+00:00' })
    }
    if (url.endsWith('/api/router/catalog/omniroute/apply')) {
      return jsonResponse({ ...catalogPayload(state).sync, applied_now: [] })
    }
    if (url.endsWith('/api/router/omniroute/status') && method === 'GET') {
      return jsonResponse({
        configured: true,
        url: 'https://nexus-route-production.up.railway.app',
        gateway_url: 'https://nexus-route-production.up.railway.app/v1',
        connected: true,
        auth_ok: true,
        providers: 3,
        combos: 1,
        api_keys: 1,
        version: '3.8.56',
        error: null,
      })
    }
    if (url.endsWith('/api/router/omniroute/launch') && method === 'POST') {
      return jsonResponse({
        url: 'https://nexus-route-production.up.railway.app/api/auth/nexus-exchange?token=test',
        expires_in: 300,
      })
    }
    if (url.endsWith('/api/router/nexusroute/pull') && method === 'POST') {
      return jsonResponse({
        pulled: 2,
        keys_added: 1,
        combos: 1,
        skipped: 0,
        failed: 0,
        pulled_at: '2026-12-16T12:00:00+00:00',
        results: [
          { source: 'Cloudflare AI Playground', status: 'migrated', detail: 'Pulled into Nexus' },
        ],
      })
    }
    if (url.endsWith('/api/router/model-check/run') && method === 'POST') {
      const current = state.model_check ?? scoreboardFixture()
      const provider = body?.provider ?? null
      const next = {
        ...current,
        job: {
          running: true,
          provider,
          done: 1,
          total: current.models.length,
          current: 'Groq · slow-model',
          started_at: '2026-12-22T10:00:00+00:00',
          finished_at: null,
          error: null,
          summary: null,
        },
      }
      state.model_check = next
      return jsonResponse(next)
    }
    if (url.endsWith('/api/router/stats')) {
      return jsonResponse(statsPayload(state))
    }
    if (url.endsWith('/api/router/link-all') && method === 'GET') {
      const defs = [
        ['openrouter', 'OpenRouter', 'oauth'],
        ['gemini', 'Google Gemini', 'key_page'],
        ['groq', 'Groq', 'key_page'],
      ] as const
      const steps = defs.map(([id, name, method]) => {
        const found = state.keys.find((item) => item.provider === id)
        const status: 'linked' | 'needs_key' = found ? 'linked' : 'needs_key'
        return {
          id,
          name,
          method,
          status,
          key_url: `https://example.test/${id}`,
          description: 'Link this provider.',
          message: found ? 'Linked and tested.' : 'Link this provider.',
          masked_key: found?.masked_key ?? null,
          connected_keys: found ? 1 : 0,
          last_error: null,
        }
      })
      const counts = { linked: 0, needs_key: 0, skipped: 0, error: 0 }
      for (const item of steps) counts[item.status] += 1
      return jsonResponse({
        steps,
        counts,
        total: steps.length,
        oauth: {
          openrouter: {
            ready: true,
            callback_path: '/api/router/link-all/oauth/openrouter/callback',
            callback_url: 'https://nexus-backend.example/api/router/link-all/oauth/openrouter/callback',
            note: 'OpenRouter OAuth PKCE needs no client id or secret.',
          },
        },
      })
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

    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    expect(screen.getByRole('heading', { name: 'NexusRoute' })).toBeInTheDocument()
    expect(screen.getByText('1 / 2')).toBeInTheDocument()
    expect(screen.getByText('15')).toBeInTheDocument()
    expect(screen.getByText('3,100')).toBeInTheDocument()
    expect(screen.getByText('Cooldown 42s')).toBeInTheDocument()
    expect(screen.getByText('Active')).toBeInTheDocument()
    expect(screen.getAllByText('AIza…9x2a')[0]).toBeInTheDocument()
    // The full key never comes back from the API, and the page must not invent one.
    expect(screen.queryByDisplayValue(/gsk_…/)).not.toBeInTheDocument()
  })

  it('shows separate key and model counts with a per-key breakdown', async () => {
    state.keys = [
      key({
        id: 'key_groq',
        provider: 'groq',
        provider_name: 'Groq',
        masked_key: 'gsk_…3456',
        status: 'active',
        model_count: 22,
        models_known: true,
      }),
      key({
        id: 'key_ovh',
        provider: 'ovh',
        provider_name: 'OVH',
        masked_key: 'ovh_…9876',
        status: 'active',
        model_count: 18,
        models_known: true,
      }),
      key({
        id: 'key_unknown',
        provider: 'mistral',
        provider_name: 'Mistral',
        masked_key: 'mis_…1111',
        status: 'cooldown',
        cooldown_remaining: 12,
        model_count: 0,
        models_known: false,
      }),
    ]
    state.keyless = [
      {
        provider: 'aihorde',
        name: 'AI Horde',
        model: 'koboldcpp/Apertus-v1.5-8B',
        model_count: 22,
        models_known: true,
      },
    ]
    installFetch(state)
    render(<RouterPage />)

    const counts = await screen.findByTestId('pool-counts')
    expect(within(counts).getByText('3 keys')).toBeInTheDocument()
    expect(within(counts).getByText('62 models')).toBeInTheDocument()
    expect(within(counts).getByText('2 active')).toBeInTheDocument()
    expect(within(counts).getByText('One key can give many models.')).toBeInTheDocument()
    expect(within(counts).getByText('Models unknown for 1 entry.')).toBeInTheDocument()
    const modelCheck = within(counts).getByTestId('model-check-summary')
    expect(modelCheck).toHaveTextContent('No real model check saved yet')
    expect(modelCheck).not.toHaveTextContent('23')
    expect(modelCheck).not.toHaveTextContent('74')
    expect(within(counts).getByText('1 unknown')).toBeInTheDocument()

    const breakdown = await screen.findByTestId('pool-key-breakdown')
    const groqRow = within(breakdown).getByText('Groq').closest('li') as HTMLElement
    expect(groqRow).toHaveTextContent('gsk_…3456')
    expect(groqRow).toHaveTextContent('active')
    expect(groqRow).toHaveTextContent('22 models')

    const ovhRow = within(breakdown).getByText('OVH').closest('li') as HTMLElement
    expect(ovhRow).toHaveTextContent('ovh_…9876')
    expect(ovhRow).toHaveTextContent('18 models')

    const hordeRow = within(breakdown).getByText('AI Horde').closest('li') as HTMLElement
    expect(hordeRow).toHaveTextContent('No key needed')
    expect(hordeRow).toHaveTextContent('22 models')

    const unknownRow = within(breakdown).getByText('Mistral').closest('li') as HTMLElement
    expect(unknownRow).toHaveTextContent('models unknown')
    expect(breakdown.textContent).not.toContain('gsk_full_secret_value')
  })

  it('shows the model scoreboard, sorts it, and starts a check', async () => {
    state.model_check = scoreboardFixture()
    const requests = installFetch(state)
    render(<RouterPage />)

    const board = await screen.findByTestId('model-scoreboard')
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '1 answered',
    )
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent('1 failed')
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '1 not tested',
    )
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '3 keys saved',
    )
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '2 keys active',
    )
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '1 models unknown',
    )
    expect(within(board).getByTestId('model-scoreboard-date')).toHaveTextContent(
      '2026-12-22 09:57 UTC',
    )
    expect(within(board).getByTestId('model-scoreboard-answered')).toHaveTextContent(
      'slow-model',
    )
    expect(within(board).getByTestId('model-scoreboard-answered')).toHaveTextContent(
      'fast-model',
    )
    const keyTable = within(board).getByTestId('model-check-key-table')
    expect(keyTable).toHaveTextContent('Hilal — Groq 1')
    expect(keyTable).toHaveTextContent('slow-model')
    expect(keyTable).toHaveTextContent('Mistral key')
    expect(keyTable).toHaveTextContent('models unknown')
    const list = within(board).getByTestId('model-scoreboard-list')
    const rowModels = () =>
      within(list)
        .getAllByRole('listitem')
        .map((item) => item.querySelector('.router-score-name strong')?.textContent)

    expect(rowModels()).toEqual(['failed-model', 'slow-model', 'fast-model'])
    fireEvent.click(within(board).getByRole('button', { name: 'Fastest' }))
    expect(rowModels()).toEqual(['fast-model', 'slow-model', 'failed-model'])
    fireEvent.click(within(board).getByRole('button', { name: 'Most reliable' }))
    expect(rowModels()).toEqual(['slow-model', 'fast-model', 'failed-model'])
    expect(within(list).getByText('No key saved in this pool.')).toBeInTheDocument()

    fireEvent.click(within(board).getByRole('button', { name: 'Check models now' }))
    await waitFor(() =>
      expect(
        requests.some(
          (request) =>
            request.url.endsWith('/api/router/model-check/run') && request.method === 'POST',
        ),
      ).toBe(true),
    )
    expect(await within(board).findByRole('status')).toHaveTextContent(/Checking all tested providers/)
  })

  it('shows no stale snapshot and disables checks when live data is missing', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)

    const board = await screen.findByTestId('model-scoreboard')
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '0 answered',
    )
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent('0 failed')
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '0 not tested',
    )
    expect(within(board).getByTestId('model-scoreboard-fallback')).toHaveTextContent(
      'No live model check yet. Live re-checks need the backend update.',
    )
    expect(within(board).getByTestId('model-scoreboard-date')).toHaveTextContent('no run yet')
    expect(within(board).queryByTestId('model-scoreboard-list')).not.toBeInTheDocument()
    expect(board.textContent).not.toMatch(/23 answered|26 failed|25 not tested|Qwen3\.5-397B-A17B/)

    const button = within(board).getByRole('button', { name: 'Check models now' })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('title', 'Backend update needed')
    expect(within(board).getByText('Backend update needed')).toBeInTheDocument()

    fireEvent.click(button)
    expect(
      requests.some((request) => request.url.includes('/model-check/run')),
    ).toBe(false)
    expect(board.querySelector('.router-inline-error')).not.toBeInTheDocument()
    expect(within(board).queryByRole('alert')).not.toBeInTheDocument()
    expect(board.textContent).not.toMatch(/Could not start|Failed to fetch|stack trace|backend update failed/i)
  })

  it('replaces the shipped snapshot with live scoreboard data when the route answers', async () => {
    state.model_check = scoreboardFixture()
    installFetch(state)
    render(<RouterPage />)

    const board = await screen.findByTestId('model-scoreboard')
    expect((await within(board).findAllByText('slow-model')).length).toBeGreaterThan(0)
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '1 answered',
    )
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent('1 failed')
    expect(within(board).getByTestId('model-scoreboard-totals')).toHaveTextContent(
      '1 not tested',
    )
    expect(within(board).queryByTestId('model-scoreboard-fallback')).not.toBeInTheDocument()
    expect(within(board).getByRole('button', { name: 'Check models now' })).toBeEnabled()
    expect(within(board).queryByText('Qwen3.5-397B-A17B')).not.toBeInTheDocument()
    expect(within(board).getByTestId('model-scoreboard-totals')).not.toHaveTextContent(
      '23 answered',
    )
  })

  it('uses the live check key table for model counts and says when no key is active', async () => {
    state.keys = [
      key({ id: 'key_groq', model_count: 0, models_known: false, status: 'cooldown' }),
    ]
    state.keyless = []
    state.model_check = {
      ...scoreboardFixture(),
      keys_saved: 1,
      keys_active: 0,
      models_unknown: 0,
      keys: [
        {
          key_id: 'key_groq',
          key_label: 'Hilal — Groq 1',
          provider: 'groq',
          provider_name: 'Groq',
          key_kind: 'key',
          status: 'cooldown',
          models_unknown: false,
          models_error: null,
          models_listed: ['slow-model', 'fast-model'],
          answered: ['slow-model'],
          failed: [],
          skipped: [],
        },
      ],
    }
    installFetch(state)
    render(<RouterPage />)

    const counts = await screen.findByTestId('pool-counts')
    expect(within(counts).getByText('1 key')).toBeInTheDocument()
    expect(within(counts).getByText('2 models')).toBeInTheDocument()
    expect(within(counts).getByText('0 active')).toBeInTheDocument()
    expect(within(counts).getByTestId('no-active-keys')).toHaveTextContent(
      'No active keys saved.',
    )
    expect(within(counts).getByTestId('model-check-summary')).toHaveTextContent(
      '1 saved, 0 active',
    )
  })

  it('shows the Link all button and opens the provider walk', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    const section = document.getElementById('router-link-all') as HTMLElement
    expect(section).not.toBeNull()
    fireEvent.click(within(section).getByRole('button', { name: 'Link all' }))

    expect(
      await within(section).findByRole('heading', { name: 'OpenRouter' }),
    ).toBeInTheDocument()
    expect(within(section).getByText('2 of 3 linked')).toBeInTheDocument()
    expect(
      within(section).getByRole('button', { name: /Connect with OpenRouter/i }),
    ).toBeInTheDocument()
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
  })

  it('adds a key from the provider detail and clears the password field', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    fireEvent.click(await screen.findByRole('button', { name: /open groq details/i }))
    fireEvent.change(screen.getByLabelText(/owner \/ label/i), {
      target: { value: 'Zachariah — Groq 2' },
    })
    fireEvent.change(screen.getByLabelText(/api key/i), {
      target: { value: 'gsk_brand_new_key_9999' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add to pool/i }))

    await waitFor(() => expect(screen.getByText(/Connected Groq\. Test worked\./)).toBeInTheDocument())

    const post = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/providers/groq/connect'),
    )
    expect(post?.body).toEqual({
      api_key: 'gsk_brand_new_key_9999',
      label: 'Zachariah — Groq 2',
      model: null,
      base_url: null,
    })
    expect(screen.getByLabelText(/api key/i)).toHaveValue('')
  })

  it('starts the automatic key grabber', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: /auto-grab keys/i }))

    expect(await screen.findByText('Key grabber started.')).toBeInTheDocument()
    const post = requests.find((item) => item.url.endsWith('/api/router/grab'))
    expect(post?.body).toEqual({ seconds: 300 })
  })

  it('saves the routing strategy and reports a failed pool test', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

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
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    fireEvent.change(screen.getByLabelText(/provider name/i), {
      target: { value: 'My FreeLLMAPI' },
    })
    fireEvent.change(screen.getByLabelText(/custom base url/i), {
      target: { value: 'http://localhost:3001/v1' },
    })
    fireEvent.change(screen.getByLabelText(/custom provider key/i), {
      target: { value: 'sk-local-custom-123456789' },
    })
    fireEvent.change(screen.getByLabelText(/models \(optional, comma-separated\)/i), {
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

  it('fills every FreeLLMAPI preset so only the key is left', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'FreeLLMAPI (hosted URL)' }))
    expect(screen.getByLabelText(/provider name/i)).toHaveValue('FreeLLMAPI')
    expect(screen.getByLabelText(/custom base url/i)).toHaveValue(
      'https://freellmapi.co/v1',
    )
    expect(screen.getByLabelText(/models \(optional, comma-separated\)/i)).toHaveValue('')

    fireEvent.change(screen.getByLabelText(/custom provider key/i), {
      target: { value: 'flm_hosted_key_123456' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add custom provider/i }))

    await waitFor(() =>
      expect(screen.getByText(/Saved FreeLLMAPI/)).toBeInTheDocument(),
    )
    const post = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/custom-providers'),
    )
    expect(post?.body).toEqual({
      name: 'FreeLLMAPI',
      base_url: 'https://freellmapi.co/v1',
      api_key: 'flm_hosted_key_123456',
      models: [],
      primary: false,
    })

    fireEvent.click(screen.getByRole('button', { name: 'FreeLLMAPI (self-hosted)' }))
    expect(screen.getByLabelText(/custom base url/i)).toHaveValue(
      'http://localhost:3001/v1',
    )
    expect(screen.getByLabelText(/models \(optional, comma-separated\)/i)).toHaveValue('')
    expect(
      screen.getByText(/A localhost URL works only when Nexus runs on the same computer/i),
    ).toBeInTheDocument()
  })

  it('tests one custom provider and shows the reply', async () => {
    state.keys.push(customKey())
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'My gateway', level: 4 })).toBeInTheDocument(),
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
    const customPanel = screen
      .getByRole('heading', { name: 'Custom providers' })
      .closest('article') as HTMLElement
    fireEvent.click(within(customPanel).getByRole('button', { name: /^test$/i }))

    await waitFor(() => expect(screen.getByText('“OK”')).toBeInTheDocument())
    const post = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/test'),
    )
    expect(post?.body).toEqual({ model: 'model-b' })
  })

  it('opens the provider detail with its real key page and connect form', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    fireEvent.click(await screen.findByRole('button', { name: /open groq details/i }))
    const panel = screen.getByRole('complementary', { name: /Groq provider panel/i })
    const link = within(panel).getByRole('link', { name: 'Get a key' })
    expect(link).toHaveAttribute('href', 'https://console.groq.com/keys')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(within(panel).getByLabelText(/owner \/ label/i)).toBeInTheDocument()
    expect(within(panel).getByLabelText(/api key/i)).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: /add to pool/i })).toBeInTheDocument()
  })

  it('links each cloud free provider to its real key page and explains local providers', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    const panel = finderPanel()
    const rows = within(panel).getAllByRole('listitem')
    expect(rows).toHaveLength(14)

    const links = [
      ['Groq', 'https://console.groq.com/keys'],
      ['Cerebras', 'https://cloud.cerebras.ai/'],
      ['Google Gemini', 'https://aistudio.google.com/apikey'],
      ['OpenRouter', 'https://openrouter.ai/keys'],
      ['NVIDIA NIM', 'https://build.nvidia.com/settings/api-keys'],
      ['Cohere', 'https://dashboard.cohere.com/api-keys'],
      ['SambaNova', 'https://cloud.sambanova.ai/apis'],
      ['SiliconFlow', 'https://cloud.siliconflow.com/account/ak'],
      ['DeepInfra', 'https://deepinfra.com/dash/keys'],
      ['Z.ai (GLM)', 'https://z.ai/manage-apikey/apikey-list'],
      ['Cloudflare Workers AI', 'https://dash.cloudflare.com/profile/api-tokens'],
      ['FreeLLMAPI', 'https://freellmapi.co/'],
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
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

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
    expect(within(panel).getAllByRole('listitem')).toHaveLength(14)
  })

  it('jumps from the Key pool pill to the free provider finder', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Free providers found · 14' }))

    expect(
      within(finderPanel()).getByRole('searchbox', { name: /search free providers/i }),
    ).toHaveFocus()
  })

  it('opens the Add a key dialog prefilled for a cloud free provider', async () => {
    installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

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
    // Closing the dialog returns to the page without a stray key field.
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument()
  })

  it('opens the Add a key dialog for a local provider and saves it as a custom endpoint', async () => {
    const requests = installFetch(state)
    render(<RouterPage />)
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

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
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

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
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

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
    await waitFor(() => expect(screen.getAllByText('gsk_…3456')[0]).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Delete Hilal — Groq 1' }))

    await waitFor(() => expect(screen.queryByText('gsk_…3456')).not.toBeInTheDocument())
    expect(screen.getAllByText('AIza…9x2a')[0]).toBeInTheDocument()
  })

  it('renders the provider grid and filters it with the search box', async () => {
    installFetch(state)
    render(<RouterPage />)

    expect(
      await screen.findByRole('heading', { name: 'Keyless (no key)' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Free tier (add a key)' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Paid (add a key)' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /open groq details/i })).toBeInTheDocument()
    expect(screen.getByText('5 of 5')).toBeInTheDocument()

    const search = screen.getByRole('searchbox', { name: /search providers/i })
    fireEvent.change(search, { target: { value: 'horde' } })

    expect(screen.getByRole('button', { name: /open ai horde details/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /open groq details/i })).not.toBeInTheDocument()
    expect(screen.getByText('1 of 5')).toBeInTheDocument()

    fireEvent.change(search, { target: { value: 'no such provider' } })
    expect(screen.getByText(/no provider matches/i)).toBeInTheDocument()
  })

  it('opens a keyless provider with Connect and no key field', async () => {
    installFetch(state)
    render(<RouterPage />)

    fireEvent.click(await screen.findByRole('button', { name: /open ai horde details/i }))
    const panel = screen.getByRole('complementary', { name: /AI Horde provider panel/i })

    expect(within(panel).getByRole('button', { name: 'Connect' })).toBeInTheDocument()
    expect(within(panel).queryByLabelText(/api key/i)).not.toBeInTheDocument()
    expect(within(panel).queryByRole('link', { name: /get a key/i })).not.toBeInTheDocument()
    expect(within(panel).getByText('koboldcpp/Apertus-v1.5-8B')).toBeInTheDocument()
  })

  it('switches the active section from the page sidebar', async () => {
    installFetch(state)
    render(<RouterPage />)
    await screen.findByRole('button', { name: /open groq details/i })

    const keyPool = screen.getByRole('button', { name: 'Key pool' })
    expect(screen.getByRole('button', { name: 'Providers' })).toHaveAttribute('aria-current', 'page')
    fireEvent.click(keyPool)

    expect(keyPool).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('heading', { name: 'Saved keys' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Task choices' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Usage today' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Token savings' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Catalog check' })).toBeInTheDocument()
  })
})
