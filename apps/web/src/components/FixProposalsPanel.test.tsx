import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { leaveDemoMode } from '../lib/api'
import { activateDemo } from '../lib/demoClient'
import { setStorageScope } from '../lib/storage'
import FixProposalsPanel from './FixProposalsPanel'

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi.fn(() => Promise.reject(new Error('Demo mode must not call fetch.')))
  vi.stubGlobal('fetch', fetchMock)
  activateDemo()
})

afterEach(() => {
  cleanup()
  leaveDemoMode()
  setStorageScope(null)
  localStorage.clear()
  vi.unstubAllGlobals()
})

describe('FixProposalsPanel', () => {
  it('marks a pending proposal approved without running anything or calling the network', async () => {
    render(<FixProposalsPanel />)

    const title = await screen.findByText('Switch the live chat model to gemini-2.5-flash')
    const card = title.closest('article')
    expect(card).not.toBeNull()
    const article = card as HTMLElement
    expect(within(article).getByText('Risk: medium')).toBeInTheDocument()
    expect(within(article).getByText('Reason', { selector: 'dt' })).toBeInTheDocument()
    expect(article).toHaveTextContent('models/gemini-2.5-pro')

    fireEvent.click(within(article).getByRole('button', { name: 'Approve' }))

    expect(
      await screen.findByText(
        /Nothing ran automatically\. Treat it as an instruction for a developer or Code chat\./,
      ),
    ).toBeInTheDocument()
    expect(article).toHaveTextContent(
      'Approved. This does not run automatically. Use it as an instruction for a developer or Code chat.',
    )
    expect(within(article).queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(within(article).getByText('approved')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('rejects a pending proposal and keeps it in the list', async () => {
    render(<FixProposalsPanel />)

    const title = await screen.findByText('Switch the live chat model to gemini-2.5-flash')
    const card = title.closest('article') as HTMLElement
    fireEvent.click(within(card).getByRole('button', { name: 'Reject' }))

    expect(
      await screen.findByText(/rejected\. No change was made\./),
    ).toBeInTheDocument()
    expect(card).toHaveTextContent('Rejected. No change was made.')
    expect(within(card).queryByRole('button', { name: 'Reject' })).not.toBeInTheDocument()
    expect(within(card).getByText('rejected')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
