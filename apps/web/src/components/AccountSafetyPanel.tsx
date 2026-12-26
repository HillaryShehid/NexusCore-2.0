import { useEffect, useState, type ChangeEvent } from 'react'
import {
  ApiError,
  createRecoveryCode,
  exportAccountBackup,
  getRecoveryStatus,
  isDemoMode,
  restoreAccountBackup,
} from '../lib/api'
import { useAuth } from '../lib/auth'

function backupFilename(): string {
  const day = new Date().toISOString().slice(0, 10)
  return `nexus-backup-${day}.json`
}

/** Make the browser save the already-fetched backup as a real JSON file. */
function downloadBackup(backup: Record<string, unknown>): void {
  const blob = new Blob([JSON.stringify(backup, null, 2)], {
    type: 'application/json',
  })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = backupFilename()
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

type Busy = 'code' | 'export' | 'restore' | null

/**
 * Two account safety controls in Settings: a one-time recovery code that can
 * reset a hosted password without email, and a real workspace backup that can
 * be exported and restored by the same account.
 */
export default function AccountSafetyPanel() {
  const { session } = useAuth()
  const demo = isDemoMode()
  const local = Boolean(session.local || session.user?.local)
  const canUseHosted = !demo && !local

  const [busy, setBusy] = useState<Busy>(null)
  const [recoveryError, setRecoveryError] = useState<string | null>(null)
  const [recoveryNotice, setRecoveryNotice] = useState<string | null>(null)
  const [hasCode, setHasCode] = useState(false)
  const [code, setCode] = useState<string | null>(null)
  const [backupError, setBackupError] = useState<string | null>(null)
  const [backupNotice, setBackupNotice] = useState<string | null>(null)

  useEffect(() => {
    if (!canUseHosted) return
    let active = true
    getRecoveryStatus()
      .then((status) => {
        if (active) setHasCode(status.has_code)
      })
      .catch(() => {
        // The status is only a hint. Creating a code still works and reports
        // its own error, so a failed check does not block the panel.
      })
    return () => {
      active = false
    }
  }, [canUseHosted])

  async function makeCode() {
    if (busy) return
    setBusy('code')
    setRecoveryError(null)
    setRecoveryNotice(null)
    try {
      const result = await createRecoveryCode()
      setCode(result.code)
      setRecoveryNotice(result.message)
      setHasCode(true)
    } catch (caught) {
      setCode(null)
      setRecoveryError(
        caught instanceof ApiError
          ? caught.message
          : 'The recovery code could not be created.',
      )
    } finally {
      setBusy(null)
    }
  }

  async function exportBackup() {
    if (busy) return
    setBusy('export')
    setBackupError(null)
    setBackupNotice(null)
    try {
      const backup = await exportAccountBackup()
      downloadBackup(backup)
      setBackupNotice(
        `Backup downloaded as ${backupFilename()}. Keep it somewhere safe. It holds your conversations, memories, reminders, pastes, personal notes and goals, and no passwords or keys.`,
      )
    } catch (caught) {
      setBackupError(
        caught instanceof ApiError
          ? caught.message
          : 'The backup could not be exported.',
      )
    } finally {
      setBusy(null)
    }
  }

  async function chooseBackup(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const file = input.files?.[0]
    if (!file || busy) return
    setBusy('restore')
    setBackupError(null)
    setBackupNotice(null)
    try {
      let parsed: unknown
      try {
        parsed = JSON.parse(await file.text())
      } catch {
        throw new Error('That file is not valid JSON. Choose a NexusCore backup file.')
      }
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('That file is not a NexusCore account backup.')
      }
      const ok = window.confirm(
        'Restore this backup? Your conversations, messages, memories, reminders, pastes, personal notes and goals will be replaced by the copy in the file. Other data is not changed.',
      )
      if (!ok) {
        setBackupNotice('Restore cancelled. Nothing was changed.')
        return
      }
      const result = await restoreAccountBackup(parsed as Record<string, unknown>)
      setBackupNotice(result.message)
    } catch (caught) {
      setBackupError(
        caught instanceof ApiError
          ? caught.message
          : caught instanceof Error
            ? caught.message
            : 'The backup could not be restored. Nothing was changed.',
      )
    } finally {
      input.value = ''
      setBusy(null)
    }
  }

  return (
    <>
      <section aria-labelledby="recovery-heading" className="panel safety-panel">
        <div className="panel-head">
          <h2 className="panel-title" id="recovery-heading">
            Account recovery
          </h2>
          <span className="panel-tag">
            {demo || local ? 'Hosted only' : hasCode ? 'Code saved' : 'No code yet'}
          </span>
        </div>
        <p className="account-lede">
          Use a one-time recovery code to set a new password when you cannot sign in.
          No email is sent. Creating a new code replaces any earlier code.
        </p>
        {demo ? (
          <p className="account-help">
            Demo mode does not create recovery codes or change passwords.
          </p>
        ) : local ? (
          <p className="account-help">
            This local workspace has no password to recover. Recovery codes work on a
            hosted account with an email sign-in.
          </p>
        ) : (
          <>
            <div className="safety-actions">
              <button
                className="button button-primary account-save"
                disabled={busy !== null}
                onClick={() => void makeCode()}
                type="button"
              >
                {busy === 'code'
                  ? 'Creating…'
                  : hasCode
                    ? 'Create a new recovery code'
                    : 'Create recovery code'}
              </button>
            </div>
            {code && (
              <code className="safety-code" data-testid="recovery-code">
                {code}
              </code>
            )}
            {recoveryNotice && (
              <p className="account-status account-status-saved" role="status">
                {recoveryNotice}
              </p>
            )}
            {recoveryError && (
              <p className="account-status account-status-error" role="alert">
                {recoveryError}
              </p>
            )}
            <p className="account-help">
              The code is shown once and stored only as a hash. On the sign-in page,
              choose “Use a recovery code” to enter it with a new password.
            </p>
          </>
        )}
      </section>

      <section aria-labelledby="backup-heading" className="panel safety-panel">
        <div className="panel-head">
          <h2 className="panel-title" id="backup-heading">
            Backup and restore
          </h2>
          <span className="panel-tag">Your account</span>
        </div>
        <p className="account-lede">
          Download a real JSON backup of your private workspace, or restore one you
          saved earlier. A backup includes conversations and messages, memories,
          reminders, pastes, personal notes and goals. It never includes passwords,
          sessions, API keys or provider keys.
        </p>
        {demo ? (
          <p className="account-help">
            Demo mode does not read or restore a real account backup.
          </p>
        ) : (
          <>
            <div className="safety-actions">
              <button
                className="button button-primary account-save"
                disabled={busy !== null}
                onClick={() => void exportBackup()}
                type="button"
              >
                {busy === 'export' ? 'Preparing…' : 'Download backup'}
              </button>
            </div>
            <div className="safety-restore">
              <label className="account-field" htmlFor="backup-file">
                <span>Restore from a backup file</span>
                <input
                  accept=".json,application/json"
                  disabled={busy !== null}
                  id="backup-file"
                  onChange={(event) => void chooseBackup(event)}
                  type="file"
                />
              </label>
              <p className="account-help">
                Restore replaces only your conversations, messages, memories,
                reminders, pastes, personal notes and goals. It asks first and
                refuses a file that belongs to another account.
              </p>
            </div>
            {backupNotice && (
              <p className="account-status account-status-saved" role="status">
                {backupNotice}
              </p>
            )}
            {backupError && (
              <p className="account-status account-status-error" role="alert">
                {backupError}
              </p>
            )}
          </>
        )}
      </section>
    </>
  )
}
