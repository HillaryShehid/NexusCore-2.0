import { useContext } from 'react'
import { AuthContext } from '../lib/auth'
import { setLitePreference, useLiteMode } from '../lib/liteMode'

function CubeIcon() {
  return (
    <svg
      aria-hidden="true"
      className="orb-mode-icon"
      fill="none"
      focusable="false"
      viewBox="0 0 24 24"
    >
      <path
        d="M12 3 4.5 7.2v9.6L12 21l7.5-4.2V7.2L12 3Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.5"
      />
      <path
        d="M12 12 4.5 7.2M12 12l7.5-4.8M12 12v9"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.5"
      />
    </svg>
  )
}

function FlatIcon() {
  return (
    <svg
      aria-hidden="true"
      className="orb-mode-icon"
      fill="none"
      focusable="false"
      viewBox="0 0 24 24"
    >
      <circle cx="12" cy="12" r="7.5" stroke="currentColor" strokeWidth="1.5" />
      <path d="M8.5 12h7" stroke="currentColor" strokeLinecap="round" strokeWidth="1.5" />
    </svg>
  )
}

/**
 * Quiet two-state switch beside the orb. It edits the same Lite mode
 * preference as Settings: 3D picks manual Off, Lite picks manual On.
 * The 3D orb only loads when the effective mode leaves Lite.
 */
export default function OrbModeSwitch() {
  const auth = useContext(AuthContext)
  const { effective } = useLiteMode()
  const accountId = auth?.session.user?.id ?? null
  const current = effective ? 'lite' : '3d'

  return (
    <div aria-label="Orb mode" className="orb-mode-switch" data-testid="orb-mode-switch" role="group">
      <button
        aria-pressed={current === '3d'}
        className={current === '3d' ? 'is-active' : undefined}
        onClick={() => setLitePreference('off', accountId)}
        title="Live 3D orb"
        type="button"
      >
        <CubeIcon />
        <span>3D</span>
      </button>
      <button
        aria-pressed={current === 'lite'}
        className={current === 'lite' ? 'is-active' : undefined}
        onClick={() => setLitePreference('on', accountId)}
        title="Flat Lite orb"
        type="button"
      >
        <FlatIcon />
        <span>Lite</span>
      </button>
    </div>
  )
}
