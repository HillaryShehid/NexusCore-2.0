import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  getNexusActivity: vi.fn(),
  markNexusActivitySeen: vi.fn(),
  undoNexusChange: vi.fn(),
}))

vi.mock('../lib/api', () => ({
  ApiError: class ApiError extends Error {},
  getNexusActivity: mocks.getNexusActivity,
  markNexusActivitySeen: mocks.markNexusActivitySeen,
  undoNexusChange: mocks.undoNexusChange,
}))

import NexusActivityPanel from './NexusActivityPanel'

const activity = {
  passes: [
    {
      id: 1,
      trigger: 'cron',
      status: 'ok' as const,
      started_at: '2026-12-22T07:14:00+00:00',
      finished_at: '2026-12-22T07:14:05+00:00',
      checked: { built_sites: 1 },
      did: ['Rebuilt the Harbor site.'],
      needs: [],
      notified: 0,
      summary: 'Rebuilt the Harbor site.',
    },
  ],
  notices: [],
  timezone: 'America/Toronto',
  undo: [
    {
      id: 'undo-1',
      action: 'Replaced the site build',
      description: 'Put back the earlier Harbor site build from 2:14 am',
      where: 'Websites',
      entity_type: 'built_site',
      entity_id: 'site-1',
      created_at: '2026-12-22T07:14:03+00:00',
      expires_at: '2027-01-21T07:14:03+00:00',
      status: 'available',
    },
  ],
  undo_window_days: 30,
}

describe('NexusActivityPanel undo', () => {
  beforeEach(() => {
    mocks.getNexusActivity.mockReset()
    mocks.markNexusActivitySeen.mockReset()
    mocks.undoNexusChange.mockReset()
    mocks.getNexusActivity.mockResolvedValue(activity)
    mocks.markNexusActivitySeen.mockResolvedValue({ ok: true, seen: 0 })
    mocks.undoNexusChange.mockResolvedValue({
      ok: true,
      message: 'Took back: Replaced the site build.',
      undone_id: 'undo-1',
    })
  })

  afterEach(() => {
    cleanup()
    localStorage.clear()
  })

  it('shows the plain undo row, states the window, and takes the change back once', async () => {
    render(<NexusActivityPanel />)

    const undoRows = await screen.findAllByText(
      'Put back the earlier Harbor site build from 2:14 am',
    )
    expect(undoRows.length).toBeGreaterThanOrEqual(1)
    const panel = screen.getByTestId('nexus-undo-panel')
    expect(panel).toHaveTextContent(
      'Undo records stay for 30 days, then they drop out.',
    )

    const buttons = screen.getAllByRole('button', { name: 'Undo' })
    expect(buttons.length).toBeGreaterThanOrEqual(1)
    fireEvent.click(buttons[0])

    await waitFor(() => expect(mocks.undoNexusChange).toHaveBeenCalledWith('undo-1'))
    expect(
      await screen.findByText('Took back: Replaced the site build.'),
    ).toBeInTheDocument()
    expect(mocks.getNexusActivity).toHaveBeenCalledTimes(2)
  })
})
