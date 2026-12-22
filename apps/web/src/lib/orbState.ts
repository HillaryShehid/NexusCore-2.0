import { useSyncExternalStore } from 'react'

// One shared store for what the Nexus orb shows. Chat, Overview, the landing
// hero and the docked mini orb all read this snapshot, so they always agree.
// Every input is real app or backend state; nothing here runs a fake loop.

export type OrbState = 'idle' | 'thinking' | 'working' | 'error'

export type OrbChatActivityState = 'idle' | 'listening' | 'thinking' | 'speaking'

export type OrbChatActivity = {
  state: OrbChatActivityState
  note: string | null
}

export type OrbPipelineJob = {
  status?: string | null
  title?: string | null
  job_type?: string | null
}

export type OrbPass = {
  status?: string | null
  summary?: string | null
}

export type OrbNotice = {
  kind?: string | null
  priority?: string | null
  title?: string | null
  seen_at?: string | null
}

export type OrbStateInput = {
  chatActivity: OrbChatActivity
  lastReplyFailed: string | null
  backendUnreachable: string | null
  work: Record<string, string>
  jobs: OrbPipelineJob[]
  passes: OrbPass[]
  notices: OrbNotice[]
}

export type OrbSnapshot = {
  state: OrbState
  label: string
  detail: string
  title: string
  needsOwner: string | null
  runningJob: string | null
}

const RUNNING_STATUSES = new Set([
  'running',
  'in_progress',
  'in-progress',
  'started',
  'queued',
  'pending',
  'working',
])

function statusOf(value: string | null | undefined): string {
  return (value ?? '').trim().toLowerCase()
}

export function isRunningStatus(value: string | null | undefined): boolean {
  return RUNNING_STATUSES.has(statusOf(value))
}

/**
 * Read the existing job log, pass log and owner notices. A running job means
 * Nexus is working. An unseen urgent/error notice, or a failed latest pass,
 * means something needs the owner.
 */
export function summarizeBackendActivity(input: {
  jobs?: OrbPipelineJob[]
  passes?: OrbPass[]
  notices?: OrbNotice[]
}): { runningJob: string | null; needsOwner: string | null } {
  const running = (input.jobs ?? []).find((job) => isRunningStatus(job.status))
  const runningPass = (input.passes ?? []).find((pass) => isRunningStatus(pass.status))
  const runningJob = running
    ? running.title?.trim() || running.job_type?.trim() || 'Background job'
    : runningPass
      ? runningPass.summary?.trim() || 'Nexus pass'
      : null

  const unseenNotice = (input.notices ?? []).find((notice) => {
    if (notice.seen_at) return false
    const priority = statusOf(notice.priority)
    const kind = statusOf(notice.kind)
    return priority === 'urgent' || kind === 'error'
  })
  const latestPass = input.passes?.[0]
  const failedPass =
    latestPass && statusOf(latestPass.status) === 'error'
      ? latestPass.summary?.trim() || 'The last Nexus pass failed.'
      : null

  const needsOwner = unseenNotice
    ? unseenNotice.title?.trim() || 'An owner notice needs you.'
    : failedPass

  return { runningJob, needsOwner }
}

const LABELS: Record<OrbState, string> = {
  idle: 'Idle',
  thinking: 'Thinking',
  working: 'Working',
  error: 'Needs attention',
}

/** Map all real state inputs to the one visible orb state. */
export function deriveOrbState(input: OrbStateInput): OrbSnapshot {
  const { runningJob, needsOwner } = summarizeBackendActivity(input)
  const activity = input.chatActivity

  const make = (state: OrbState, detail: string): OrbSnapshot => ({
    state,
    label: LABELS[state],
    detail,
    title: `${LABELS[state]}. ${detail}`,
    needsOwner,
    runningJob,
  })

  if (input.backendUnreachable) {
    return make('error', input.backendUnreachable)
  }
  if (input.lastReplyFailed) {
    return make('error', input.lastReplyFailed)
  }
  if (needsOwner) {
    return make('error', `Needs you: ${needsOwner}`)
  }

  if (activity.state === 'thinking' || activity.state === 'listening' || activity.state === 'speaking') {
    const fallback =
      activity.state === 'listening'
        ? 'Listening for your voice…'
        : activity.state === 'speaking'
          ? 'Reading the reply aloud…'
          : 'Answering…'
    return make('thinking', activity.note?.trim() || fallback)
  }

  const workDetails = Object.values(input.work).filter(Boolean)
  if (workDetails.length > 0) {
    return make('working', workDetails[0])
  }
  if (runningJob) {
    return make('working', `Running: ${runningJob}`)
  }

  return make('idle', 'Ready when you are.')
}

type StoreState = {
  input: OrbStateInput
}

const listeners = new Set<() => void>()

let store: StoreState = {
  input: {
    chatActivity: { state: 'idle', note: null },
    lastReplyFailed: null,
    backendUnreachable: null,
    work: {},
    jobs: [],
    passes: [],
    notices: [],
  },
}

let snapshot: OrbSnapshot = deriveOrbState(store.input)

function recompute() {
  const next = deriveOrbState(store.input)
  const changed =
    next.state !== snapshot.state ||
    next.label !== snapshot.label ||
    next.detail !== snapshot.detail ||
    next.title !== snapshot.title ||
    next.needsOwner !== snapshot.needsOwner ||
    next.runningJob !== snapshot.runningJob
  snapshot = next
  if (changed) {
    for (const listener of [...listeners]) listener()
  }
}

function setInput(patch: Partial<OrbStateInput>) {
  store = { input: { ...store.input, ...patch } }
  recompute()
}

export function getOrbSnapshot(): OrbSnapshot {
  return snapshot
}

export function subscribeOrbState(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useOrbState(): OrbSnapshot {
  return useSyncExternalStore(subscribeOrbState, getOrbSnapshot, getOrbSnapshot)
}

/** Live chat state: listening, thinking while a reply is in flight, speaking. */
export function publishOrbChatActivity(activity: OrbChatActivity): void {
  const current = store.input.chatActivity
  if (current.state === activity.state && current.note === activity.note) return
  setInput({ chatActivity: { state: activity.state, note: activity.note } })
}

/** True clears the last chat failure; false marks the last reply as failed. */
export function reportOrbReplyResult(ok: boolean, message?: string | null): void {
  if (ok) {
    if (store.input.lastReplyFailed === null) return
    setInput({ lastReplyFailed: null })
    return
  }
  setInput({ lastReplyFailed: message?.trim() || 'The last reply failed.' })
}

/** Any HTTP answer from the backend proves it is reachable again. */
export function reportOrbBackendReachable(): void {
  if (store.input.backendUnreachable === null) return
  setInput({ backendUnreachable: null })
}

/** A network error, timeout or gateway error with no answer. */
export function reportOrbBackendUnreachable(message?: string | null): void {
  const next = message?.trim() || 'The backend cannot be reached.'
  if (store.input.backendUnreachable === next) return
  setInput({ backendUnreachable: next })
}

/** Client-side background work, keyed by source so two jobs do not clash. */
export function setOrbWork(source: string, detail: string | null): void {
  const current = store.input.work[source]
  if (detail) {
    if (current === detail) return
    setInput({ work: { ...store.input.work, [source]: detail } })
    return
  }
  if (current === undefined) return
  const next = { ...store.input.work }
  delete next[source]
  setInput({ work: next })
}

export function ingestOrbPipelineJobs(jobs: OrbPipelineJob[]): void {
  setInput({ jobs: Array.isArray(jobs) ? jobs : [] })
}

export function ingestOrbAutonomyActivity(activity: {
  passes?: OrbPass[]
  notices?: OrbNotice[]
}): void {
  setInput({
    passes: Array.isArray(activity.passes) ? activity.passes : [],
    notices: Array.isArray(activity.notices) ? activity.notices : [],
  })
}

/** The owner opened the activity panel, so those notices no longer need them. */
export function markOrbNoticesSeen(): void {
  if (store.input.notices.every((notice) => notice.seen_at)) return
  const seen = new Date().toISOString()
  setInput({
    notices: store.input.notices.map((notice) =>
      notice.seen_at ? notice : { ...notice, seen_at: seen },
    ),
  })
}

/** Test helper: return the store to the calm idle state. */
export function resetOrbStateForTests(): void {
  store = {
    input: {
      chatActivity: { state: 'idle', note: null },
      lastReplyFailed: null,
      backendUnreachable: null,
      work: {},
      jobs: [],
      passes: [],
      notices: [],
    },
  }
  snapshot = deriveOrbState(store.input)
  for (const listener of [...listeners]) listener()
}
