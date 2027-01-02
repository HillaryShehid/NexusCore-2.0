import { describe, expect, it } from 'vitest'
// @ts-expect-error - plain ESM helper shared with the Worker deploy script
import { DEFAULT_BACKEND_URL, bundleProblems } from '../../../../workers/nexus-web/bundle-check.mjs'

describe('Worker bundle URL check', () => {
  it('passes a bundle with the laptop backend URL and no Render host', () => {
    const bundle = `fetch("${DEFAULT_BACKEND_URL}/api/auth/google/start")`
    expect(bundleProblems(bundle)).toEqual([])
  })

  it('fails a bundle that is missing the backend URL', () => {
    expect(bundleProblems('fetch("/api/auth/google/start")')).toContain(
      'missing backend URL',
    )
  })

  it('fails a bundle with any Render host', () => {
    const bundle = `"https://nexus-backend-rhaj.onrender.com"; "${DEFAULT_BACKEND_URL}"; "auth/google/start"`
    expect(bundleProblems(bundle)).toContain('contains onrender.com')
  })

  it('fails a bundle without the sign-in path', () => {
    expect(bundleProblems(`"${DEFAULT_BACKEND_URL}"`)).toContain(
      'missing auth/google/start',
    )
  })
})
