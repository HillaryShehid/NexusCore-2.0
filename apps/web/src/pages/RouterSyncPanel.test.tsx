import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RouterSyncPanel from '../components/RouterSyncPanel'
import type { RouterProviderCatalog } from '../lib/api'

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function catalogFixture(options: { canManage?: boolean; pending?: boolean } = {}) {
  const pending = options.pending
    ? [
        {
          id: 'newlab',
          name: 'New Lab',
          kind: 'new_provider',
          summary: 'New provider in NexusRoute: New Lab (paid).',
          current: null,
          candidate: {
            key_url: 'https://newlab.example/keys',
            tier: 'paid',
          },
          applyable: true,
        },
        {
          id: 'badnew',
          name: 'Bad New',
          kind: 'new_provider',
          summary: 'New provider in NexusRoute: Bad New (paid).',
          current: null,
          candidate: { tier: 'paid' },
          applyable: false,
        },
      ]
    : []
  const catalog: RouterProviderCatalog = {
    groups: [],
    providers: [],
    counts: { total: 0 },
    sync: {
      last_checked_at: '2026-12-15T12:00:00+00:00',
      source_commit: '094a1aa1c0b2c54a4c4e3065948b3d4e9c1d0165',
      source_tag: 'v3.8.53',
      source_release_name: 'NexusRoute v3.8.53',
      source_repo: 'cheaper-inference/OmniRoute',
      source_repo_url: 'https://github.com/cheaper-inference/OmniRoute',
      pending,
      pending_count: pending.length,
      applyable_count: pending.filter((item) => item.applyable).length,
      applied: [],
      applied_count: 0,
      errors: [],
      files: [],
      docs: {},
    },
    notice:
      'Provider metadata derived from OmniRoute, Copyright (c) 2026 diegosouzapw, used under the MIT License.',
    rule: '',
    source: { repo_url: 'https://github.com/cheaper-inference/OmniRoute' },
    can_manage: options.canManage ?? true,
  }
  return catalog
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('RouterSyncPanel', () => {
  it('checks NexusRoute and applies a flagged update for review', async () => {
    const catalog = catalogFixture({ pending: true })
    const requests: { url: string; body?: unknown }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const body = init?.body ? JSON.parse(String(init.body)) : undefined
        requests.push({ url, body })
        if (url.endsWith('/api/router/catalog/omniroute/sync')) {
          return jsonResponse({ ...catalog.sync, pending: [], pending_count: 0, applyable_count: 0 })
        }
        if (url.endsWith('/api/router/catalog/omniroute/apply')) {
          return jsonResponse({
            ...catalog.sync,
            applied_now: [{ id: 'newlab', kind: 'new_provider', summary: 'New provider in NexusRoute: New Lab (paid).' }],
          })
        }
        return jsonResponse({ detail: 'Not found' }, 404)
      }),
    )
    const onReload = vi.fn(async () => undefined)
    const onPoolChanged = vi.fn()
    render(
      <RouterSyncPanel
        catalog={catalog}
        onPoolChanged={onPoolChanged}
        onReload={onReload}
      />,
    )

    expect(screen.getByText(/Last checked:/)).toBeInTheDocument()
    expect(screen.getByText(/Release: v3\.8\.53/)).toBeInTheDocument()
    expect(screen.getByText('New provider in NexusRoute: New Lab (paid).')).toBeInTheDocument()
    expect(screen.getByText('Needs manual review')).toBeInTheDocument()
    expect(screen.getByText(/MIT License/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Apply update for New Lab' }))
    await waitFor(() =>
      expect(screen.getByText(/Applied 1 update\(s\) to the catalog\./)).toBeInTheDocument(),
    )
    expect(requests.find((item) => item.url.endsWith('/apply'))?.body).toEqual({
      ids: ['newlab'],
    })
    expect(onReload).toHaveBeenCalledWith(true)
    expect(onPoolChanged).toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: /check nexusroute for updates/i }))
    await waitFor(() =>
      expect(screen.getByText(/NexusRoute checked: no new changes to review\./)).toBeInTheDocument(),
    )
  })

  it('keeps sync read-only for a non-owner account', () => {
    const catalog = catalogFixture({ canManage: false, pending: true })
    render(
      <RouterSyncPanel
        catalog={catalog}
        onReload={vi.fn(async () => undefined)}
      />,
    )

    expect(
      screen.queryByRole('button', { name: /check nexusroute for updates/i }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByText(/Only the owner can check NexusRoute for updates or apply changes\./),
    ).toBeInTheDocument()
    expect(screen.getByText('Owner review only')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /apply update/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /apply all ready/i })).not.toBeInTheDocument()
  })
})
