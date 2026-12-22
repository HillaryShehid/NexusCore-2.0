import { useEffect, useState } from 'react'
import { getRouterCombos } from '../lib/api'
import { useLiteMode } from '../lib/liteMode'
import {
  NAIR_MAX_BACKUPS,
  nairBackups,
  nairCompressionNote,
  nairPickReason,
  type NairCombosLike,
  type NairRouting,
} from '../lib/nair'

// One shared fetch per session: the task chains change only when the owner
// edits them in the Router area.
let cachedCombos: NairCombosLike | null = null
let pendingCombos: Promise<NairCombosLike> | null = null

function loadCombos(): Promise<NairCombosLike> {
  if (cachedCombos) return Promise.resolve(cachedCombos)
  if (!pendingCombos) {
    pendingCombos = getRouterCombos()
      .then((data) => {
        cachedCombos = data
        return data
      })
      .catch((cause) => {
        pendingCombos = null
        throw cause
      })
  }
  return pendingCombos
}

export function invalidateNairCombosCache(): void {
  cachedCombos = null
  pendingCombos = null
}

export function resetNairCombosCacheForTests(): void {
  invalidateNairCombosCache()
}

/**
 * Small NAIR line under a chat answer. It shows the model and plain reason.
 * Outside lite mode it also shows the next models in line from the saved task
 * chain. Lite mode shows only the model and reason: no extras, no fetch, no
 * animation.
 */
export default function NairReplyLine({ routing }: { routing: NairRouting }) {
  const lite = useLiteMode()
  const pick = nairPickReason(routing)
  const compactNote = nairCompressionNote(routing.compression_level)
  const [combos, setCombos] = useState<NairCombosLike | null>(() => cachedCombos)
  const canShowNext = !lite.effective && Boolean(routing.model)

  useEffect(() => {
    if (!canShowNext) return
    let active = true
    loadCombos()
      .then((data) => {
        if (active) setCombos(data)
      })
      .catch(() => {
        // Keep the chosen model and reason if the chains cannot be read.
      })
    return () => {
      active = false
    }
  }, [canShowNext, routing.task, routing.model])

  const backups = canShowNext ? nairBackups(combos, routing, NAIR_MAX_BACKUPS) : []

  return (
    <div
      className="nair-reply"
      data-lite={lite.effective ? 'true' : undefined}
      data-testid="nair-reply"
    >
      <div className="nair-reply-head">
        <span className="nair-tag">
          <svg
            aria-hidden="true"
            className="nair-tag-icon"
            fill="none"
            focusable="false"
            viewBox="0 0 20 20"
          >
            <path
              d="M3.5 6.5h4.2c2.6 0 2.6 7 5.2 7h3.6M13.8 4.8 16.5 6.5l-2.7 1.7M3.5 13.5h3"
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth="1.4"
            />
          </svg>
          NAIR
        </span>
        {routing.memory_used && (
          <span className="nair-memory-tag" data-testid="nair-memory-tag">
            memory
          </span>
        )}
        <p className="nair-pick">{pick.sentence}</p>
      </div>
      {compactNote && (
        <p className="nair-compact" data-testid="nair-compression">
          {compactNote}
        </p>
      )}
      {routing.cost_line && (
        <p className="nair-cost" data-testid="nair-cost">
          {routing.cost_line}
        </p>
      )}
      {backups.length > 0 && (
        <div className="nair-next" data-testid="nair-next">
          <span className="nair-next-label">Next in line</span>
          <ol className="nair-next-list">
            {backups.map((backup) => (
              <li key={`${backup.provider}-${backup.model}`}>
                <span className="nair-next-provider">{backup.providerName}</span>
                <code>{backup.model}</code>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  )
}
