import { useState } from 'react'
import type { Memory, MemorySettings } from '../../lib/api'

type Props = {
  loading: boolean
  memories: Memory[]
  forgettingId: number | null
  error: string | null
  onForget: (id: number) => void
  settings: MemorySettings | null
  savingSettings: boolean
  clearing: boolean
  onToggle: (enabled: boolean) => void
  onClearAll: () => void
}

function formatDay(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function settingsNote(settings: MemorySettings): string {
  if (!settings.global_enabled) {
    return 'Memory is off for everyone right now. The owner can turn it back on.'
  }
  if (!settings.personal_enabled) {
    return 'Memory is off for you. Nexus will not save or use facts for you.'
  }
  return 'Memory is on for you. Only you can see your facts.'
}

export default function MemoryView({
  loading,
  memories,
  forgettingId,
  error,
  onForget,
  settings,
  savingSettings,
  clearing,
  onToggle,
  onClearAll,
}: Props) {
  const [confirmingClear, setConfirmingClear] = useState(false)

  return (
    <div className="flex-1 overflow-y-auto px-3 py-3">
      <p className="px-1 pb-2 text-[10px] leading-relaxed text-slate-500">
        Facts Nexus keeps between conversations. It saves one only when the model
        explicitly marks it, so mock replies never write memory.
      </p>

      {settings && (
        <div className="memory-controls">
          <div className="memory-toggle-row">
            <div className="memory-toggle-copy">
              <p className="memory-toggle-title">Memory</p>
              <p className="memory-toggle-note">{settingsNote(settings)}</p>
            </div>
            <button
              aria-checked={settings.personal_enabled}
              aria-label="Remember facts for me"
              className={`memory-switch ${settings.personal_enabled ? 'is-on' : ''}`}
              disabled={savingSettings}
              onClick={() => void onToggle(!settings.personal_enabled)}
              role="switch"
              type="button"
            >
              {settings.personal_enabled ? 'On' : 'Off'}
            </button>
          </div>
        </div>
      )}

      {loading && (
        <p className="px-1 text-[11px] text-slate-500">Loading memories…</p>
      )}

      {!loading && memories.length === 0 && (
        <p className="px-1 text-[11px] leading-relaxed text-slate-500">
          Nothing remembered yet. Replies only mark a fact when a real model writes one,
          so add a key on the NexusRoute page and tell Nexus something durable — it should
          appear here.
        </p>
      )}

      {memories.length > 0 && (
        <div className="memory-clear-row">
          {confirmingClear ? (
            <div className="memory-confirm" role="group" aria-label="Confirm clear all memories">
              <span>Clear all your memories? This cannot be undone.</span>
              <div className="memory-confirm-actions">
                <button
                  className="memory-confirm-yes"
                  disabled={clearing}
                  onClick={() => {
                    setConfirmingClear(false)
                    onClearAll()
                  }}
                  type="button"
                >
                  Yes, clear all
                </button>
                <button
                  className="memory-confirm-keep"
                  onClick={() => setConfirmingClear(false)}
                  type="button"
                >
                  Keep them
                </button>
              </div>
            </div>
          ) : (
            <button
              className="memory-clear"
              disabled={clearing}
              onClick={() => setConfirmingClear(true)}
              type="button"
            >
              {clearing ? 'Clearing…' : 'Clear all'}
            </button>
          )}
        </div>
      )}

      <ul className="space-y-2">
        {memories.map((memory) => (
          <li
            className="flex items-start gap-2 rounded-xl border border-line bg-ink/50 px-3 py-2"
            key={memory.id}
          >
            <div className="min-w-0 flex-1">
              <p className="text-[11px] leading-relaxed text-slate-300">
                {memory.fact}
              </p>
              <p className="memory-day">
                <time dateTime={memory.updated_at || memory.created_at}>
                  {formatDay(memory.updated_at || memory.created_at)}
                </time>
              </p>
            </div>
            <button
              aria-label={`Forget ${memory.fact}`}
              className="memory-item-forget rounded-lg border border-line px-1.5 py-0.5 text-[10px] text-slate-500 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-40"
              disabled={forgettingId === memory.id}
              onClick={() => void onForget(memory.id)}
              type="button"
            >
              Forget
            </button>
          </li>
        ))}
      </ul>

      {error && (
        <p
          className="mt-2 rounded-lg border border-rose-500/20 bg-rose-500/10 px-3 py-2 text-[11px] leading-relaxed text-rose-200"
          role="alert"
        >
          {error}
        </p>
      )}
    </div>
  )
}
