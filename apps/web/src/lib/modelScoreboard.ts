import type { ModelScoreboard, ModelScoreboardModel } from './api'
import { MODEL_CHECK_REPORT } from './modelCheckReport'

export type ModelSortMode = 'provider' | 'fastest' | 'reliable'

// The scoreboard still works before the backend has the live model-check route.
// These are real measured results shipped with the page, never invented rows.
export const SHIPPED_MODEL_SCOREBOARD: ModelScoreboard = {
  generated_at: MODEL_CHECK_REPORT.generated_at,
  summary: {
    models_total: MODEL_CHECK_REPORT.summary.models_total,
    models_answered: MODEL_CHECK_REPORT.summary.models_answered,
    models_failed: MODEL_CHECK_REPORT.summary.models_failed,
    models_not_tested: MODEL_CHECK_REPORT.summary.models_not_tested,
  },
  providers: MODEL_CHECK_REPORT.providers.map((provider) => ({
    id: provider.id,
    name: provider.name,
  })),
  models: MODEL_CHECK_REPORT.models.map((item) => ({
    provider: item.provider,
    provider_name: item.provider_name,
    model: item.model,
    status: item.status,
    reason: item.reason,
    latency_ms: item.latency_ms,
    checked_at: item.checked_at,
    answered_count: item.answered_count,
    checks_count: item.checks_count,
    recent: item.recent.map((status) => status),
    trend: item.trend,
  })),
  job: null,
}

export function sortModelRows(
  models: readonly ModelScoreboardModel[],
  mode: ModelSortMode,
): ModelScoreboardModel[] {
  const rows = [...models]
  if (mode === 'fastest') {
    return rows.sort(
      (a, b) =>
        Number(a.status !== 'answered') - Number(b.status !== 'answered') ||
        (a.status === 'answered' ? a.latency_ms : Number.MAX_SAFE_INTEGER) -
          (b.status === 'answered' ? b.latency_ms : Number.MAX_SAFE_INTEGER) ||
        a.provider.localeCompare(b.provider) ||
        a.model.localeCompare(b.model),
    )
  }
  if (mode === 'reliable') {
    return rows.sort((a, b) => {
      const aRate = a.checks_count > 0 ? a.answered_count / a.checks_count : 0
      const bRate = b.checks_count > 0 ? b.answered_count / b.checks_count : 0
      return (
        b.answered_count - a.answered_count ||
        bRate - aRate ||
        Number(b.status === 'answered') - Number(a.status === 'answered') ||
        (a.status === 'answered' ? a.latency_ms : Number.MAX_SAFE_INTEGER) -
          (b.status === 'answered' ? b.latency_ms : Number.MAX_SAFE_INTEGER) ||
        a.provider.localeCompare(b.provider) ||
        a.model.localeCompare(b.model)
      )
    })
  }
  return rows.sort(
    (a, b) =>
      a.provider_name.localeCompare(b.provider_name) ||
      a.provider.localeCompare(b.provider) ||
      a.model.localeCompare(b.model),
  )
}

export function formatCheckedAt(value: string): string {
  const match = value.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/)
  return match ? `${match[1]} ${match[2]} UTC` : '—'
}

export function trendLabel(trend: ModelScoreboardModel['trend']): string {
  if (trend === 'up') return 'Up since the last check'
  if (trend === 'down') return 'Down since the last check'
  return 'Steady'
}
