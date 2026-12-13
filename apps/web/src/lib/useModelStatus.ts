import { useEffect, useState } from 'react'
import { getModelStatus, type ModelStatus } from './api'

let cached: ModelStatus | null = null
let inflight: Promise<ModelStatus | null> | null = null

export function resetModelStatus(): void {
  cached = null
  inflight = null
}

function load(): Promise<ModelStatus | null> {
  inflight ??= getModelStatus()
    .then((status) => {
      cached = status
      return status
    })
    .catch(() => null)
  return inflight
}

/**
 * One owner for "is a model connected?". The header chip, the overview strip
 * and the NexusRoute page all read the same answer instead of guessing.
 */
export function useModelStatus(): { status: ModelStatus | null; failed: boolean } {
  const [status, setStatus] = useState<ModelStatus | null>(cached)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (cached) {
      return
    }
    let alive = true
    void load().then((next) => {
      if (!alive) {
        return
      }
      if (next) {
        setStatus(next)
      } else {
        setFailed(true)
      }
    })
    return () => {
      alive = false
    }
  }, [])

  return { status, failed }
}

export type ModelSummary = { label: string; detail: string; live: boolean }

export function describeModel(status: ModelStatus | null, failed = false): ModelSummary {
  if (!status) {
    return failed
      ? {
          label: 'Model status unavailable',
          detail: 'Model status is unavailable right now.',
          live: false,
        }
      : {
          label: 'Checking model…',
          detail: 'Checking whether a model is connected…',
          live: false,
        }
  }
  if (status.source === 'key_pool') {
    const keys = status.active_keys === 1 ? '1 active key' : `${status.active_keys} active keys`
    return {
      label: `Key pool ready · ${status.active_keys}`,
      detail: `Nexus answers through your key pool — ${keys}.`,
      live: true,
    }
  }
  if (status.source === 'gateway') {
    return {
      label: 'Gateway configured',
      detail: 'Nexus answers through the configured gateway.',
      live: true,
    }
  }
  return {
    label: 'No model connected',
    detail: 'No model connected — replies are placeholders in this foundation build.',
    live: false,
  }
}
