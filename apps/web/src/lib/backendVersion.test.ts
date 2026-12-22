import { describe, expect, it } from 'vitest'
import {
  EXPECTED_BACKEND_ROUTE_COUNT,
  evaluateBackendVersion,
  type BackendVersionInfo,
  type BackendVersionProbe,
} from './backendVersion'

function info(routeCount: number): BackendVersionInfo {
  return {
    app_version: '0.1.0',
    build: 'abc123456789',
    route_count: routeCount,
    started_at: '2026-12-22T10:00:00+00:00',
  }
}

describe('backend version check', () => {
  it('uses a route count recorded from the backend code at build time', () => {
    expect(EXPECTED_BACKEND_ROUTE_COUNT).toBeGreaterThan(0)
  })

  it('marks a missing version route as outdated', () => {
    const probe: BackendVersionProbe = { kind: 'missing' }
    expect(evaluateBackendVersion(probe, 185)).toEqual({
      status: 'outdated',
      info: null,
    })
  })

  it('marks a lower route count as outdated and a matching count as current', () => {
    const low = evaluateBackendVersion({ kind: 'info', info: info(178) }, 185)
    expect(low.status).toBe('outdated')
    expect(low.info?.route_count).toBe(178)

    const same = evaluateBackendVersion({ kind: 'info', info: info(185) }, 185)
    expect(same.status).toBe('current')

    const newer = evaluateBackendVersion({ kind: 'info', info: info(190) }, 185)
    expect(newer.status).toBe('current')
  })

  it('stays unknown and silent when it cannot tell', () => {
    expect(evaluateBackendVersion({ kind: 'unknown' }, 185)).toEqual({
      status: 'unknown',
      info: null,
    })
    expect(evaluateBackendVersion({ kind: 'info', info: info(185) }, null)).toEqual({
      status: 'unknown',
      info: info(185),
    })
  })
})
