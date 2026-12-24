import { describe, expect, it } from 'vitest'
import type { ModelScoreboardModel } from './api'
import { SHIPPED_MODEL_SCOREBOARD, formatCheckedAt, sortModelRows } from './modelScoreboard'

function model(overrides: Partial<ModelScoreboardModel>): ModelScoreboardModel {
  return {
    provider: 'groq',
    provider_name: 'Groq',
    model: 'm',
    status: 'answered',
    reason: null,
    latency_ms: 100,
    checked_at: '2026-12-22T09:57:31+00:00',
    answered_count: 1,
    checks_count: 1,
    recent: ['answered'],
    trend: 'steady',
    ...overrides,
  }
}

describe('model scoreboard helpers', () => {
  it('keeps provider order by default and puts fast and reliable models first', () => {
    const rows = [
      model({
        provider: 'groq',
        provider_name: 'Groq',
        model: 'slow',
        latency_ms: 900,
        answered_count: 4,
        checks_count: 5,
      }),
      model({
        provider: 'ovh',
        provider_name: 'OVH',
        model: 'fast',
        latency_ms: 50,
        answered_count: 2,
        checks_count: 2,
      }),
      model({
        provider: 'kilo',
        provider_name: 'Kilo',
        model: 'failed',
        status: 'failed',
        latency_ms: 0,
        answered_count: 0,
        checks_count: 2,
        recent: ['failed', 'failed'],
        trend: 'down',
      }),
    ]

    expect(sortModelRows(rows, 'provider').map((item) => item.model)).toEqual([
      'slow',
      'failed',
      'fast',
    ])
    expect(sortModelRows(rows, 'fastest').map((item) => item.model)).toEqual([
      'fast',
      'slow',
      'failed',
    ])
    expect(sortModelRows(rows, 'reliable').map((item) => item.model)).toEqual([
      'slow',
      'fast',
      'failed',
    ])
  })

  it('ships no stale snapshot when live data is missing', () => {
    expect(SHIPPED_MODEL_SCOREBOARD.generated_at).toBeNull()
    expect(SHIPPED_MODEL_SCOREBOARD.summary).toEqual({
      models_total: 0,
      models_answered: 0,
      models_failed: 0,
      models_not_tested: 0,
    })
    expect(SHIPPED_MODEL_SCOREBOARD.models).toHaveLength(0)
    expect(SHIPPED_MODEL_SCOREBOARD.keys).toHaveLength(0)
    expect(SHIPPED_MODEL_SCOREBOARD.keys_saved).toBe(0)
  })

  it('formats a checked time in UTC', () => {
    expect(formatCheckedAt('2026-12-22T09:57:31+00:00')).toBe('2026-12-22 09:57 UTC')
    expect(formatCheckedAt('')).toBe('—')
  })
})
