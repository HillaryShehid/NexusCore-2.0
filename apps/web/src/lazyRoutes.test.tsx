import React from 'react'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { appRoutes } from './App'
import { workspaceRoutes } from './Workspace'

const callsMock = vi.hoisted(() => {
  let resolve!: (module: { default: React.ComponentType }) => void
  const module = new Promise<{ default: React.ComponentType }>((res) => {
    resolve = res
  })
  return { module, resolve }
})

vi.mock('./pages/CallsPage', async () => await callsMock.module)

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const localSession = {
  auth_required: false,
  local: true,
  setup_required: false,
  user: {
    id: 'local-owner',
    email: null,
    display_name: 'Hilal',
    local: true,
    is_admin: true,
  },
}

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/auth/session') return Promise.resolve(jsonResponse(localSession))
      if (path === '/api/status') {
        return Promise.resolve(
          jsonResponse({
            model_connected: false,
            source: 'none',
            gateway_configured: false,
            active_keys: 0,
            total_keys: 0,
            last_provider: null,
          }),
        )
      }
      if (path === '/api/router/stats') {
        return Promise.resolve(
          jsonResponse({
            mode: 'fast',
            last_provider: null,
            total_keys: 0,
            active_keys: 0,
            total_requests: 0,
            total_tokens: 0,
            keys: [],
            providers: [],
          }),
        )
      }
      if (path === '/api/admin/accounts') return Promise.resolve(jsonResponse([]))
      if (path === '/api/conversations' || path === '/api/reminders' || path === '/api/memories') {
        return Promise.resolve(jsonResponse([]))
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    }),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('lazy routes', () => {
  it('shows a shell-matched fallback while a non-chat route chunk loads, then renders the page', async () => {
    const router = createMemoryRouter(appRoutes, { initialEntries: ['/calls'] })
    render(<RouterProvider router={router} />)

    expect(await screen.findByRole('navigation', { name: 'Primary navigation' })).toBeInTheDocument()

    const fallback = document.querySelector('.nx-route-loading')
    expect(fallback).not.toBeNull()
    expect(fallback).toHaveAttribute('aria-busy', 'true')
    expect(fallback?.closest('.nx-page')).not.toBeNull()
    expect(fallback?.querySelector('.nx-route-loading-hero')).not.toBeNull()
    expect(fallback?.querySelectorAll('.nx-route-loading-card')).toHaveLength(4)
    expect(fallback?.querySelector('.nx-route-loading-panel')).not.toBeNull()
    expect(screen.getByText('Loading page…')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Calls' })).toBeNull()

    callsMock.resolve({
      default: function MockCallsPage() {
        return React.createElement(
          'section',
          { className: 'section-page' },
          React.createElement('h1', { className: 'section-heading' }, 'Calls'),
        )
      },
    })

    const heading = await screen.findByRole('heading', { name: 'Calls' })
    expect(heading).toBeInTheDocument()
    expect(heading.closest('.page-transition')).not.toBeNull()
    expect(document.querySelector('.nx-route-loading')).toBeNull()
    expect(document.querySelector('.nx-footer')).not.toBeNull()
  })

  it('keeps the chat home eager and every other workspace destination lazy', () => {
    const typeOf = (route: (typeof workspaceRoutes)[number]) =>
      (route.element as { type?: unknown } | null | undefined)?.type
    const chat = workspaceRoutes.find((route) => route.path === 'chat')
    expect(chat).toBeDefined()
    expect(typeof typeOf(chat!)).toBe('function')

    const otherRoutes = workspaceRoutes.filter((route) => route.path !== 'chat')
    expect(otherRoutes.length).toBeGreaterThanOrEqual(19)
    for (const route of otherRoutes) {
      const type = typeOf(route) as { $$typeof?: symbol } | undefined
      expect(String(type?.$$typeof)).toContain('react.lazy')
    }
  })
})
