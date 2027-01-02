import { useEffect, useRef } from 'react'

/**
 * The fastest allowed background poll. Dashboard status calls used to fire
 * many times a second and exhaust the backend. A poll is a refresh, not a
 * heartbeat, so keep it at 10 seconds or slower.
 */
export const MIN_POLL_MS = 10_000

export type PollTask = () => void | Promise<void>

export function pollIntervalMs(requestedMs: number): number {
  if (!Number.isFinite(requestedMs) || requestedMs <= 0) return MIN_POLL_MS
  return Math.max(MIN_POLL_MS, Math.round(requestedMs))
}

/**
 * Run a refresh task on a sane interval.
 *
 * - A hidden tab pauses all polling. Coming back to the tab refreshes once.
 * - A new tick is skipped while the previous request is still running, so a
 *   slow backend never stacks overlapping requests.
 * - Errors are left to the task (or the next tick); they never stop the timer.
 */
export function startVisiblePolling(
  task: PollTask,
  intervalMs: number,
  options: { immediate?: boolean } = {},
): () => void {
  if (typeof window === 'undefined') {
    return () => undefined
  }
  let stopped = false
  let inFlight = false

  const tick = async () => {
    if (stopped || inFlight) return
    if (typeof document !== 'undefined' && document.hidden) return
    inFlight = true
    try {
      await task()
    } catch {
      // The task handles its own error message; the next tick retries.
    } finally {
      inFlight = false
    }
  }

  if (options.immediate) void tick()
  const timer = window.setInterval(() => {
    if (typeof document !== 'undefined' && document.hidden) return
    void tick()
  }, pollIntervalMs(intervalMs))

  const onVisibility = () => {
    if (typeof document === 'undefined' || document.hidden) return
    void tick()
  }
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', onVisibility)
  }

  return () => {
    stopped = true
    window.clearInterval(timer)
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }
}

/** React hook form of startVisiblePolling for simple components. */
export function useVisiblePolling(
  task: PollTask,
  intervalMs: number,
  options: { enabled?: boolean; immediate?: boolean } = {},
): void {
  const { enabled = true, immediate = false } = options
  const taskRef = useRef(task)
  taskRef.current = task
  const immediateRef = useRef(immediate)
  useEffect(() => {
    if (!enabled) return
    return startVisiblePolling(
      () => taskRef.current(),
      intervalMs,
      { immediate: immediateRef.current },
    )
  }, [enabled, intervalMs])
}
