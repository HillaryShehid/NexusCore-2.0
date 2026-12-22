import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  deriveOrbState,
  getOrbSnapshot,
  ingestOrbAutonomyActivity,
  ingestOrbPipelineJobs,
  isRunningStatus,
  markOrbNoticesSeen,
  publishOrbChatActivity,
  reportOrbBackendReachable,
  reportOrbBackendUnreachable,
  reportOrbReplyResult,
  resetOrbStateForTests,
  setOrbWork,
  subscribeOrbState,
  summarizeBackendActivity,
  type OrbStateInput,
} from './orbState'

function input(overrides: Partial<OrbStateInput> = {}): OrbStateInput {
  return {
    chatActivity: { state: 'idle', note: null },
    lastReplyFailed: null,
    backendUnreachable: null,
    work: {},
    jobs: [],
    passes: [],
    notices: [],
    ...overrides,
  }
}

afterEach(() => {
  resetOrbStateForTests()
})

describe('orb state mapping', () => {
  it('is idle by default with a calm label', () => {
    const snapshot = deriveOrbState(input())
    expect(snapshot.state).toBe('idle')
    expect(snapshot.label).toBe('Idle')
    expect(snapshot.detail).toBe('Ready when you are.')
  })

  it('is thinking while a chat reply is in flight', () => {
    const thinking = deriveOrbState(
      input({ chatActivity: { state: 'thinking', note: 'Composing a reply…' } }),
    )
    expect(thinking.state).toBe('thinking')
    expect(thinking.label).toBe('Thinking')
    expect(thinking.detail).toBe('Composing a reply…')

    const listening = deriveOrbState(
      input({ chatActivity: { state: 'listening', note: null } }),
    )
    expect(listening.state).toBe('thinking')
    expect(listening.detail).toBe('Listening for your voice…')
  })

  it('is working while a real builder or pipeline job runs', () => {
    const builder = deriveOrbState(input({ work: { builder: 'Building a page' } }))
    expect(builder.state).toBe('working')
    expect(builder.label).toBe('Working')
    expect(builder.detail).toBe('Building a page')

    const pipeline = deriveOrbState(
      input({ jobs: [{ status: 'running', title: 'Discovery pass' }] }),
    )
    expect(pipeline.state).toBe('working')
    expect(pipeline.detail).toBe('Running: Discovery pass')

    const pass = deriveOrbState(
      input({ passes: [{ status: 'in_progress', summary: 'Nexus pass' }] }),
    )
    expect(pass.state).toBe('working')
    expect(isRunningStatus('QUEUED')).toBe(true)
    expect(isRunningStatus('ok')).toBe(false)
  })

  it('shows a soft attention state for backend, reply and owner problems', () => {
    const unreachable = deriveOrbState(
      input({ backendUnreachable: 'The backend cannot be reached.' }),
    )
    expect(unreachable.state).toBe('error')
    expect(unreachable.label).toBe('Needs attention')
    expect(unreachable.detail).toBe('The backend cannot be reached.')

    const reply = deriveOrbState(input({ lastReplyFailed: 'The last reply failed.' }))
    expect(reply.state).toBe('error')

    const notice = deriveOrbState(
      input({
        notices: [{ id: 1, kind: 'site', priority: 'urgent', title: 'Site publish failed', seen_at: null } as never],
      }),
    )
    expect(notice.state).toBe('error')
    expect(notice.detail).toBe('Needs you: Site publish failed')

    const pass = deriveOrbState(input({ passes: [{ status: 'error', summary: 'Pass failed: timeout' }] }))
    expect(pass.state).toBe('error')
    expect(pass.detail).toBe('Needs you: Pass failed: timeout')
  })

  it('ignores seen or routine notices', () => {
    const summary = summarizeBackendActivity({
      notices: [
        { kind: 'site', priority: 'urgent', title: 'Old problem', seen_at: '2026-12-22T10:00:00Z' },
        { kind: 'lead', priority: 'normal', title: 'New lead', seen_at: null },
      ],
      passes: [{ status: 'ok', summary: 'Quiet pass' }],
    })
    expect(summary.needsOwner).toBeNull()
  })

  it('puts errors first, then thinking, then working', () => {
    expect(
      deriveOrbState(
        input({
          backendUnreachable: 'Offline',
          chatActivity: { state: 'thinking', note: 'Answering…' },
          work: { builder: 'Building a page' },
        }),
      ).state,
    ).toBe('error')

    expect(
      deriveOrbState(
        input({
          chatActivity: { state: 'thinking', note: 'Answering…' },
          work: { builder: 'Building a page' },
        }),
      ).state,
    ).toBe('thinking')
  })
})

describe('shared orb store', () => {
  it('updates from chat, work, backend and reply signals', () => {
    const listener = vi.fn()
    const unsubscribe = subscribeOrbState(listener)

    publishOrbChatActivity({ state: 'thinking', note: 'Answering…' })
    expect(getOrbSnapshot().state).toBe('thinking')

    publishOrbChatActivity({ state: 'idle', note: null })
    setOrbWork('builder', 'Building a page')
    expect(getOrbSnapshot().state).toBe('working')
    setOrbWork('builder', null)
    expect(getOrbSnapshot().state).toBe('idle')

    ingestOrbPipelineJobs([{ status: 'running', title: 'Pipeline pass' }])
    expect(getOrbSnapshot().state).toBe('working')
    ingestOrbPipelineJobs([{ status: 'ok', title: 'Pipeline pass' }])
    expect(getOrbSnapshot().state).toBe('idle')

    reportOrbReplyResult(false, 'The last reply failed.')
    expect(getOrbSnapshot().state).toBe('error')
    reportOrbReplyResult(true)
    expect(getOrbSnapshot().state).toBe('idle')

    reportOrbBackendUnreachable('Offline')
    expect(getOrbSnapshot().state).toBe('error')
    reportOrbBackendReachable()
    expect(getOrbSnapshot().state).toBe('idle')

    expect(listener).toHaveBeenCalled()
    unsubscribe()
  })

  it('clears an owner notice once it has been marked seen', () => {
    ingestOrbAutonomyActivity({
      passes: [{ status: 'ok', summary: 'Quiet pass' }],
      notices: [{ kind: 'error', priority: 'urgent', title: 'Build failed', seen_at: null }],
    })
    expect(getOrbSnapshot().state).toBe('error')
    expect(getOrbSnapshot().needsOwner).toBe('Build failed')

    markOrbNoticesSeen()
    expect(getOrbSnapshot().state).toBe('idle')
    expect(getOrbSnapshot().needsOwner).toBeNull()
  })
})
