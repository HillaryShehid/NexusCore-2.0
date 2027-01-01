import { describe, expect, it } from 'vitest'
import {
  RAILWAY_BACKEND_URL,
  TAILSCALE_BACKEND_URL,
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

  it('accepts the Tailscale laptop link as an explicit origin', () => {
    expect(resolveBuildApiBaseUrl(TAILSCALE_BACKEND_URL)).toBe(
      TAILSCALE_BACKEND_URL,
    )
    expect(resolveBuildApiBaseUrl(`${TAILSCALE_BACKEND_URL}/`)).toBe(
      TAILSCALE_BACKEND_URL,
    )
    expect(resolveBuildApiBaseUrl(` ${TAILSCALE_BACKEND_URL} `)).toBe(
      TAILSCALE_BACKEND_URL,
    )
  })

  it('resolves same-origin to an empty base', () => {
    expect(resolveBuildApiBaseUrl('same-origin')).toBe('')
    expect(resolveBuildApiBaseUrl('  same-origin  ')).toBe('')
    expect(resolveBuildApiBaseUrl('SAME-ORIGIN')).toBe('')
    expect(resolveBuildApiBaseUrl('same-origin/')).toBe('')
    expect(resolveBuildApiBaseUrl('/')).toBe('')
    expect(resolveBuildApiBaseUrl(' / ')).toBe('')
  })

  it('rejects the dead Render backend loudly', () => {
    expect(() =>
      resolveBuildApiBaseUrl('https://nexus-backend-rhaj.onrender.com'),
    ).toThrow(/not an allowed backend/)
  })

  it('rejects any other host', () => {
    expect(() => resolveBuildApiBaseUrl('https://example.com')).toThrow(
      /not an allowed backend/,
    )
    expect(() =>
      resolveBuildApiBaseUrl('https://nexus-backend-production-893e2b23.up.railway.app.evil.test'),
    ).toThrow(/not an allowed backend/)
  })

  it('refuses http, credentials, ports and paths', () => {
    expect(() => resolveBuildApiBaseUrl('http://127.0.0.1:8000')).toThrow(
      /must use https/,
    )
    expect(() => resolveBuildApiBaseUrl('http://desktop-ldm1bt6.tailed28fe.ts.net')).toThrow(
      /must use https/,
    )
    expect(() =>
      resolveBuildApiBaseUrl('https://user:pass@desktop-ldm1bt6.tailed28fe.ts.net'),
    ).toThrow(/must not contain credentials/)
    expect(() =>
      resolveBuildApiBaseUrl('https://desktop-ldm1bt6.tailed28fe.ts.net:8443'),
    ).toThrow(/origin only/)
    expect(() => resolveBuildApiBaseUrl(`${RAILWAY_BACKEND_URL}/api`)).toThrow(
      /origin only/,
    )
    expect(() =>
      resolveBuildApiBaseUrl('https://desktop-ldm1bt6.tailed28fe.ts.net/api'),
    ).toThrow(/origin only/)
    expect(() =>
      resolveBuildApiBaseUrl('https://desktop-ldm1bt6.tailed28fe.ts.net/?x=1'),
    ).toThrow(/origin only/)
  })

  it('normalizes blanks without inventing a host', () => {
    expect(normalizeApiBaseUrl(undefined)).toBe('')
    expect(normalizeApiBaseUrl(' https://backend.example.test/ ')).toBe(
      'https://backend.example.test',
    )
  })
})
