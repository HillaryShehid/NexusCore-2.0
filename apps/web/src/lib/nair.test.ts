import { describe, expect, it } from 'vitest'
import {
  NAIR_RECENT_LIMIT,
  attachNairToMessages,
  buildNairRecord,
  formatNairLatency,
  getNairRecords,
  nairBackups,
  nairCompressionLevel,
  nairCompressionNote,
  nairPickReason,
  recordNairRequest,
  resetNairForTests,
  routingFromNairRecord,
  trimNairRecords,
  type NairCombosLike,
  type NairRecord,
  type NairRouting,
} from './nair'

function routing(overrides: Partial<NairRouting> = {}): NairRouting {
  return {
    task: 'quick_chat',
    task_label: 'Quick chat',
    provider: 'groq',
    provider_name: 'Groq',
    model: 'llama-3.1-8b-instant',
    attempts: 1,
    fallback_used: false,
    strategy: 'task',
    ...overrides,
  }
}

function combos(): NairCombosLike {
  return {
    tasks: [
      {
        id: 'quick_chat',
        chain: [
          { provider: 'groq', provider_name: 'Groq', model: 'llama-3.1-8b-instant', connected: true, available: true },
          { provider: 'gemini', provider_name: 'Google Gemini', model: 'gemini-3.5-flash-lite', connected: true, available: true },
          { provider: 'cerebras', provider_name: 'Cerebras', model: 'gpt-oss-120b', connected: false, available: true },
          { provider: 'freellmapi', provider_name: 'FreeLLMAPI', model: 'auto', connected: true, available: true },
          { provider: 'openrouter', provider_name: 'OpenRouter', model: 'nvidia/nemotron-3.5-lightning:free', connected: true, available: false },
          { provider: 'zai', provider_name: 'ZAI', model: 'glm-4.5-flash', connected: true, available: true },
          { provider: 'groq', provider_name: 'Groq', model: 'llama-3.1-8b-instant', connected: true, available: true },
          { provider: 'mistral', provider_name: 'Mistral', model: 'mistral-small-latest', connected: true, available: true },
        ],
      },
      {
        id: 'coding',
        chain: [
          { provider: 'freellmapi', provider_name: 'FreeLLMAPI', model: 'auto:coding', connected: true, available: true },
          { provider: 'openrouter', provider_name: 'OpenRouter', model: 'z-ai/glm-5.3:free', connected: true, available: true },
        ],
      },
    ],
  }
}

function record(id: string): NairRecord {
  return {
    id,
    created_at: '2026-12-22T10:00:00.000Z',
    task: 'quick_chat',
    task_label: 'Quick chat',
    provider: 'groq',
    provider_name: 'Groq',
    model: 'llama-3.1-8b-instant',
    ok: true,
    latency_ms: 420,
    fallback_used: false,
    assistant_message_id: null,
  }
}

describe('NAIR pick reason mapping', () => {
  it('uses fast and free for quick chat', () => {
    const pick = nairPickReason(routing())
    expect(pick.kind).toBe('fast')
    expect(pick.sentence).toBe(
      'NAIR picked llama-3.1-8b-instant because it is fast and free for this request.',
    )
  })

  it('uses best for code for coding and website tasks', () => {
    expect(nairPickReason(routing({ task: 'coding', provider: 'freellmapi', model: 'auto:coding' })).kind).toBe('code')
    expect(nairPickReason(routing({ task: 'website', model: 'z-ai/glm-5.3:free' })).sentence).toBe(
      'NAIR picked z-ai/glm-5.3:free because it is best for code.',
    )
  })

  it('uses best for long text for research', () => {
    const pick = nairPickReason(routing({ task: 'research', model: 'gemini-3.8-flash' }))
    expect(pick.kind).toBe('long-text')
    expect(pick.sentence).toBe(
      'NAIR picked gemini-3.8-flash because it is best for long text.',
    )
  })

  it('uses free and working for other model tasks', () => {
    for (const task of ['writing', 'reasoning', 'vision']) {
      const pick = nairPickReason(routing({ task, model: 'gemini-3.5-flash-lite' }))
      expect(pick.kind).toBe('free-working')
      expect(pick.sentence).toContain('free and working for this request')
    }
  })

  it('uses fallback after another model failed when attempts were made', () => {
    expect(nairPickReason(routing({ fallback_used: true })).kind).toBe('fallback')
    const fallback = nairPickReason(
      routing({ task: 'coding', attempts: 3, model: 'gpt-oss-120b' }),
    )
    expect(fallback.sentence).toBe(
      'NAIR picked gpt-oss-120b because another model failed first.',
    )
  })

  it('is honest for local replies with no model call', () => {
    expect(
      nairPickReason({ provider: 'reminder', provider_name: 'Local reminder', model: null }).kind,
    ).toBe('local-reminder')
    const local = nairPickReason({ provider: 'mock', provider_name: 'Mock mode', model: null })
    expect(local.kind).toBe('local-reply')
    expect(local.sentence).toContain('did not call a model')
  })
})

describe('NAIR compression level wording', () => {
  it('maps every level to short plain words', () => {
    expect(nairCompressionLevel('very_high')).toBe('very_high')
    expect(nairCompressionLevel('very high')).toBe('very_high')
    expect(nairCompressionNote('none')).toBe('NAIR kept this request whole.')
    expect(nairCompressionNote('light')).toBe('NAIR compacted this a little to save room.')
    expect(nairCompressionNote('normal')).toBe('NAIR compacted this to save room.')
    expect(nairCompressionNote('high')).toBe('NAIR compacted this a lot to save room.')
    expect(nairCompressionNote('very_high')).toBe(
      'NAIR compacted this a lot to save room.',
    )
    expect(nairCompressionNote('unknown')).toBeNull()
  })

  it('keeps the compression level on stored NAIR records', () => {
    resetNairForTests()
    const built = buildNairRecord(routing({ compression_level: 'very_high' }), {
      latencyMs: 50,
      ok: true,
      assistantMessageId: 7,
    })
    expect(built.compression_level).toBe('very_high')
    expect(routingFromNairRecord(built).compression_level).toBe('very_high')
  })
})

describe('NAIR backup order', () => {
  it('returns the next two or three models in saved order, skipping the pick and dead steps', () => {
    const backups = nairBackups(combos(), routing())
    expect(backups.map((step) => step.model)).toEqual([
      'gemini-3.5-flash-lite',
      'auto',
      'glm-4.5-flash',
    ])
    expect(backups.map((step) => step.providerName)).toEqual([
      'Google Gemini',
      'FreeLLMAPI',
      'ZAI',
    ])
  })

  it('keeps the task chain order for coding', () => {
    const backups = nairBackups(
      combos(),
      routing({ task: 'coding', provider: 'freellmapi', model: 'auto:coding' }),
    )
    expect(backups.map((step) => step.model)).toEqual(['z-ai/glm-5.3:free'])
  })

  it('does not list the chosen model again later in the chain', () => {
    const backups = nairBackups(combos(), routing(), 10)
    expect(backups.map((step) => step.model)).not.toContain('llama-3.1-8b-instant')
    expect(backups.map((step) => step.model)).toEqual([
      'gemini-3.5-flash-lite',
      'auto',
      'glm-4.5-flash',
      'mistral-small-latest',
    ])
  })

  it('returns no backups without a model or without chain data', () => {
    expect(nairBackups(combos(), routing({ model: null }))).toEqual([])
    expect(nairBackups(null, routing())).toEqual([])
  })
})

describe('NAIR recent records', () => {
  it('caps the list and trims old rows', () => {
    const rows = Array.from({ length: 26 }, (_, index) => record(`row-${index}`))
    const trimmed = trimNairRecords(rows, NAIR_RECENT_LIMIT)
    expect(trimmed).toHaveLength(NAIR_RECENT_LIMIT)
    expect(trimmed[0].id).toBe('row-0')
    expect(trimmed[trimmed.length - 1].id).toBe('row-19')
  })

  it('records each request newest first and never grows past the cap', () => {
    resetNairForTests()
    for (let index = 0; index < NAIR_RECENT_LIMIT + 5; index += 1) {
      recordNairRequest(record(`req-${index}`))
    }
    const stored = getNairRecords()
    expect(stored).toHaveLength(NAIR_RECENT_LIMIT)
    expect(stored[0].id).toBe('req-24')
    expect(stored.some((row) => row.id === 'req-0')).toBe(false)
  })

  it('builds a record from routing and restores it onto an assistant message', () => {
    resetNairForTests()
    const built = buildNairRecord(routing({ fallback_used: true }), {
      latencyMs: 1234,
      ok: true,
      assistantMessageId: 42,
    })
    expect(built.model).toBe('llama-3.1-8b-instant')
    expect(built.ok).toBe(true)
    expect(built.latency_ms).toBe(1234)
    expect(formatNairLatency(built.latency_ms)).toBe('1.2 s')
    expect(formatNairLatency(420)).toBe('420 ms')

    recordNairRequest(built)
    const messages: Array<{ id: number; role: string; nair?: NairRouting | null }> = [
      { id: 41, role: 'user' },
      { id: 42, role: 'assistant' },
    ]
    const restored = attachNairToMessages(messages)
    expect(restored[1].nair?.model).toBe('llama-3.1-8b-instant')
    expect(routingFromNairRecord(built).fallback_used).toBe(true)
  })
})
