import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BackgroundJobsPanel from './BackgroundJobsPanel'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('BackgroundJobsPanel', () => {
  it('shows the per-account setting on by default and turns it off', async () => {
    let enabled = true
    const requests: Array<{ url: string; method: string; body: string }> = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        if (url === '/api/jobs/settings' && method === 'GET') {
          return jsonResponse({ run_in_background: enabled })
        }
        if (url === '/api/jobs/settings' && method === 'PUT') {
          const body = String(init?.body ?? '')
          requests.push({ url, method, body })
          enabled = JSON.parse(body).run_in_background === true
          return jsonResponse({ run_in_background: enabled })
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<BackgroundJobsPanel />)

    const onButton = await screen.findByRole('button', {
      name: 'Run jobs in background on',
    })
    expect(onButton).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('status')).toHaveTextContent('Background jobs are on.')

    fireEvent.click(
      screen.getByRole('button', { name: 'Run jobs in background off' }),
    )

    await waitFor(() => expect(requests).toHaveLength(1))
    expect(JSON.parse(requests[0].body)).toEqual({ run_in_background: false })
    expect(
      await screen.findByRole('button', { name: 'Run jobs in background off' }),
    ).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('status')).toHaveTextContent('Background jobs are off.')
  })

  it('says plainly when the backend does not have the setting yet', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Not Found' }, 404)),
    )

    render(<BackgroundJobsPanel />)

    expect(
      await screen.findByText(/does not have the background jobs setting yet/i),
    ).toBeInTheDocument()
  })
})
