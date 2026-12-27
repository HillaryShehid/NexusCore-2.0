import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  approveUltronApproval,
  getUltronStatus,
  listUltronApprovals,
  rejectUltronApproval,
  saveUltronSettings,
  type UltronApproval,
  type UltronStatus,
} from '../lib/api'
import { writeStored } from '../lib/storage'

export const ULTRON_WAKE_WORD_KEY = 'nexus.ultron.wakeWord'
export const ULTRON_WAKE_ENABLED_KEY = 'nexus.ultron.wakeEnabled'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

/** Owner controls for the Ultron approval gate and the browser wake word. */
export default function UltronGuardPanel() {
  const [status, setStatus] = useState<UltronStatus | null>(null)
  const [approvals, setApprovals] = useState<UltronApproval[]>([])
  const [wakeWord, setWakeWord] = useState('ultron')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [nextStatus, listed] = await Promise.all([
        getUltronStatus(),
        listUltronApprovals('pending'),
      ])
      setStatus(nextStatus)
      setWakeWord(nextStatus.wake_word || 'ultron')
      setApprovals(listed.items ?? [])
      writeStored(ULTRON_WAKE_WORD_KEY, nextStatus.wake_word || 'ultron')
      writeStored(ULTRON_WAKE_ENABLED_KEY, nextStatus.wake_enabled ? '1' : '0')
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not load the Ultron guard.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function saveWake(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const saved = await saveUltronSettings({ wake_word: wakeWord.trim().toLowerCase() })
      setWakeWord(saved.wake_word)
      writeStored(ULTRON_WAKE_WORD_KEY, saved.wake_word)
      setStatus((current) =>
        current ? { ...current, wake_word: saved.wake_word, wake_enabled: saved.wake_enabled } : current,
      )
      setNotice(`Wake word saved: “${saved.wake_word}”. Turn it on with the Wake button in chat.`)
    } catch (cause) {
      setError(message(cause, 'Could not save the wake word.'))
    } finally {
      setSaving(false)
    }
  }

  async function decide(id: string, approve: boolean) {
    setBusyId(id)
    setError(null)
    setNotice(null)
    try {
      const result = approve ? await approveUltronApproval(id) : await rejectUltronApproval(id)
      setNotice(result.message)
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not update that approval.'))
    } finally {
      setBusyId(null)
    }
  }

  return (
    <section className="panel" aria-labelledby="ultron-guard-title">
      <div className="panel-head">
        <div>
          <p className="eyebrow">Guard</p>
          <h2 className="panel-title" id="ultron-guard-title">
            Ultron guard
          </h2>
        </div>
        <span className="panel-tag">Asks first</span>
      </div>
      <p className="panel-note">
        Every risky action waits for your OK before it runs: money, external sends,
        publishing, deletes, shell or upload tools. Safe read and search tools run
        normally. OpenUltron screen control is a Windows app and cannot run on cloud
        Nexus; this gate and the browser wake word are the parts that work here.
      </p>
      {loading ? (
        <p className="panel-note">Loading the Ultron guard…</p>
      ) : error && !status ? (
        <p className="panel-note" role="alert">
          {error}
        </p>
      ) : (
        <>
          <form className="ultron-wake-form" onSubmit={saveWake}>
            <label htmlFor="ultron-wake-word">Browser mic wake word</label>
            <input
              id="ultron-wake-word"
              maxLength={30}
              onChange={(event) => setWakeWord(event.target.value)}
              placeholder="ultron"
              type="text"
              value={wakeWord}
            />
            <button className="button" disabled={saving || wakeWord.trim().length < 2} type="submit">
              {saving ? 'Saving…' : 'Save wake word'}
            </button>
          </form>
          <p className="panel-note">
            Say the wake word in Chrome or Edge after you turn on Wake in chat. The mic
            indicator stays visible while it listens; Firefox does not support browser
            speech recognition.
          </p>
          {status && (
            <p className="panel-note">
              Pending approvals: {status.pending_approvals}. The guard is on.
            </p>
          )}
          {approvals.length > 0 && (
            <ul className="ultron-approvals">
              {approvals.map((item) => (
                <li key={item.id} className="ultron-approval">
                  <div>
                    <strong>{item.tool}</strong>
                    <p>{item.reason}</p>
                    <p className="panel-note">{item.arguments || 'No arguments.'}</p>
                  </div>
                  <div className="ultron-approval-actions">
                    <button
                      className="button button-primary"
                      disabled={busyId === item.id}
                      onClick={() => void decide(item.id, true)}
                      type="button"
                    >
                      Approve once
                    </button>
                    <button
                      className="button"
                      disabled={busyId === item.id}
                      onClick={() => void decide(item.id, false)}
                      type="button"
                    >
                      Reject
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {notice && (
        <p className="panel-note" role="status">
          {notice}
        </p>
      )}
      {error && status && (
        <p className="panel-note" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
