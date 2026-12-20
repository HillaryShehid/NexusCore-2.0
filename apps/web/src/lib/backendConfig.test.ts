import { describe, expect, it } from 'vitest'
import {
  RAILWAY_BACKEND_URL,
  normalizeApiBaseUrl,
  resolveBuildApiBaseUrl,
} from './backendConfig'

describe('production backend URL', () => {
  it('defaults to the Railway backend when the env is missing or blank', () => {
    expect(resolveBuildApiBaseUrl(undefined)).toBe(RAILWAY_BACKEND_URL)
    expect(resolveBuildApiBaseUrl('')).toBe(RAILWAY_BACKEND_URL)
    expect(resolveBuildApiBaseUrl('   ')).toBe(RAILWAY_BACKEND_URL)
  })

  it('accepts the Railway backend with a trailing slash', () => {
    expect(resolveBuildApiBaseUrl(`${RAILWAY_BACKEND_URL}/`)).toBe(
      RAILWAY_BACKEND_URL,
    )
  })

  it('rejects the dead Render backend loudly', () => {
    expect(() =>
      resolveBuildApiBaseUrl('https://nexus-backend-rhaj.onrender.com'),
    ).toThrow(/dead or non-Railway host/)
  })

  it('rejects any other non-Railway or insecure host', () => {
    expect(() => resolveBuildApiBaseUrl('https://example.com')).toThrow(
      /dead or non-Railway host/,
    )
    expect(() => resolveBuildApiBaseUrl('http://127.0.0.1:8000')).toThrow(
      /must use https/,
    )
    expect(() =>
      resolveBuildApiBaseUrl(`${RAILWAY_BACKEND_URL}/api`),
    ).toThrow(/origin only/)
  })

  it('normalizes blanks without inventing a host', () => {
    expect(normalizeApiBaseUrl(undefined)).toBe('')
    expect(normalizeApiBaseUrl(' https://backend.example.test/ ')).toBe(
      'https://backend.example.test',
    )
  })
})
