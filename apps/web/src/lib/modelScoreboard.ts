import type { ModelScoreboardModel } from './api'

export type ModelSortMode = 'provider' | 'fastest' | 'reliable'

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
