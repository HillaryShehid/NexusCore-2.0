import { useEffect, useState } from 'react'
import {
  OUTDATED_BACKEND_NOTICE,
  backendNoticeAlreadyShown,
  markBackendNoticeShown,
  refreshBackendVersion,
  useBackendVersion,
} from '../lib/backendVersion'

/** Quiet owner-only line when the live backend lags behind this frontend. */
export default function BackendVersionNotice({ isOwner }: { isOwner: boolean }) {
  const version = useBackendVersion()
  const [visible, setVisible] = useState(false)

  // Check once on app load, and never at all for a normal account.
  useEffect(() => {
    if (!isOwner) {
      setVisible(false)
      return
    }
    void refreshBackendVersion()
  }, [isOwner])

  useEffect(() => {
    if (!isOwner || version.status !== 'outdated') {
      setVisible(false)
      return
    }
    if (backendNoticeAlreadyShown()) {
      setVisible(false)
      return
    }
    markBackendNoticeShown()
    setVisible(true)
  }, [isOwner, version.status])

  if (!isOwner || !visible || version.status !== 'outdated') return null

  return (
    <div className="nx-backend-older" role="status">
      <span>{OUTDATED_BACKEND_NOTICE}</span>
      <button
        className="nx-backend-older-retry"
        disabled={version.checking}
        onClick={() => void refreshBackendVersion()}
        type="button"
      >
        {version.checking ? 'Checking…' : 'Check again'}
      </button>
    </div>
  )
}
