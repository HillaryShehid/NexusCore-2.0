import { useEffect, useState } from 'react'
import {
  ApiError,
  clearMemories,
  deleteMemory,
  getAdminMemory,
  listMemories,
  saveAdminMemory,
  type AdminMemoryState,
  type Memory,
} from '../lib/api'

function formatDay(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function countLabel(value: number): string {
  return `${value} ${value === 1 ? 'memory' : 'memories'}`
}

/**
 * Owner card in Settings: whole-feature switch, the owner's own facts with
 * delete and clear all, and per-person counts by label only. No other
 * person's memory text is ever read here.
 */
export default function OwnerMemoryCard() {
  const [admin, setAdmin] = useState<AdminMemoryState | null>(null)
  const [memories, setMemories] = useState<Memory[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [toggling, setToggling] = useState(false)
  const [forgettingId, setForgettingId] = useState<number | null>(null)
  const [clearing, setClearing] = useState(false)
  const [confirmingClear, setConfirmingClear] = useState(false)

  useEffect(() => {
    let active = true
    setLoading(true)
    Promise.all([getAdminMemory(), listMemories()])
      .then(([state, own]) => {
        if (!active) return
        setAdmin(state)
        setMemories(Array.isArray(own) ? own : [])
        setError(null)
      })
      .catch((caught) => {
        if (!active) return
        setError(
          caught instanceof ApiError
            ? caught.message
            : 'Memory settings could not be read.',
        )
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function refreshCounts() {
    try {
      setAdmin(await getAdminMemory())
    } catch {
      // The change already succeeded; keep the current counts visible.
    }
  }

  async function toggleMemory() {
    if (!admin) return
    setError(null)
    setToggling(true)
    try {
      setAdmin(await saveAdminMemory(!admin.enabled))
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not save the memory switch.',
      )
    } finally {
      setToggling(false)
    }
  }

  async function forget(id: number) {
    setError(null)
    setForgettingId(id)
    try {
      await deleteMemory(id)
      setMemories((current) => current.filter((memory) => memory.id !== id))
      await refreshCounts()
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not delete that memory.',
      )
    } finally {
      setForgettingId(null)
    }
  }

  async function clearAll() {
    setError(null)
    setClearing(true)
    try {
      await clearMemories()
      setMemories([])
      await refreshCounts()
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not clear your memories.',
      )
    } finally {
      setClearing(false)
    }
  }

  return (
    <section aria-labelledby="owner-memory-heading" className="owner-memory-card">
      <div className="owner-memory-head">
        <div className="min-w-0">
          <h3 className="owner-memory-title" id="owner-memory-heading">
            Memory
          </h3>
          <p className="owner-memory-lede">
            Private facts per person. Nexus only reads a person&apos;s own facts back
            for that person. Secrets are never kept.
          </p>
        </div>
        <span className="owner-memory-tag">Per person</span>
      </div>

      {loading && <p className="owner-memory-note">Loading memory settings…</p>}

      {admin && (
        <>
          <div className="owner-memory-switch-row">
            <div className="min-w-0">
              <p className="owner-memory-label">Memory for everyone</p>
              <p className="owner-memory-help">
                {admin.enabled
                  ? 'On. Each person can still turn it off for themselves.'
                  : 'Off. Nexus will not save or use memories for anyone.'}
              </p>
            </div>
            <button
              aria-checked={admin.enabled}
              aria-label="Memory for everyone"
              className={`owner-memory-switch ${admin.enabled ? 'is-on' : ''}`}
              disabled={toggling}
              onClick={() => void toggleMemory()}
              role="switch"
              type="button"
            >
              {admin.enabled ? 'On' : 'Off'}
            </button>
          </div>

          <div className="owner-memory-section">
            <div className="owner-memory-section-head">
              <h4 className="owner-memory-subtitle">Your memories</h4>
              <span className="owner-memory-count">{memories.length}</span>
            </div>

            {memories.length === 0 ? (
              <p className="owner-memory-help">No facts stored for you yet.</p>
            ) : (
              <>
                <ul className="owner-memory-own-list">
                  {memories.map((memory) => (
                    <li className="owner-memory-own-item" key={memory.id}>
                      <div className="min-w-0 flex-1">
                        <p className="owner-memory-fact">{memory.fact}</p>
                        <p className="owner-memory-day">
                          <time dateTime={memory.updated_at || memory.created_at}>
                            {formatDay(memory.updated_at || memory.created_at)}
                          </time>
                        </p>
                      </div>
                      <button
                        aria-label={`Delete memory: ${memory.fact}`}
                        className="owner-memory-delete"
                        disabled={forgettingId === memory.id}
                        onClick={() => void forget(memory.id)}
                        type="button"
                      >
                        Delete
                      </button>
                    </li>
                  ))}
                </ul>
                <div className="owner-memory-clear-row">
                  {confirmingClear ? (
                    <div
                      aria-label="Confirm clear your memories"
                      className="owner-memory-confirm"
                      role="group"
                    >
                      <span>Clear all your memories? This cannot be undone.</span>
                      <div className="owner-memory-confirm-actions">
                        <button
                          className="owner-memory-confirm-yes"
                          disabled={clearing}
                          onClick={() => {
                            setConfirmingClear(false)
                            void clearAll()
                          }}
                          type="button"
                        >
                          Yes, clear all
                        </button>
                        <button
                          className="owner-memory-confirm-keep"
                          onClick={() => setConfirmingClear(false)}
                          type="button"
                        >
                          Keep them
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      className="owner-memory-clear"
                      disabled={clearing}
                      onClick={() => setConfirmingClear(true)}
                      type="button"
                    >
                      {clearing ? 'Clearing…' : 'Clear all'}
                    </button>
                  )}
                </div>
              </>
            )}
          </div>

          <div className="owner-memory-section">
            <div className="owner-memory-section-head">
              <h4 className="owner-memory-subtitle">Memories by person</h4>
              <span className="owner-memory-help">Counts only</span>
            </div>
            {admin.people.length === 0 ? (
              <p className="owner-memory-help">No accounts yet.</p>
            ) : (
              <ul className="owner-memory-people">
                {admin.people.map((person) => (
                  <li key={person.id}>
                    <span className="owner-memory-person-label">{person.label}</span>
                    <span className="owner-memory-person-count">
                      {countLabel(person.memories)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}

      {error && (
        <p className="owner-memory-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
