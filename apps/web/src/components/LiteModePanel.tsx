import { useAuth } from '../lib/auth'
import {
  setLitePreference,
  useLiteMode,
  type LitePreference,
} from '../lib/liteMode'

const OPTIONS: Array<{ id: LitePreference; label: string; detail: string }> = [
  {
    id: 'auto',
    label: 'Auto',
    detail: 'Turn lite mode on when this device looks slow.',
  },
  {
    id: 'on',
    label: 'On',
    detail: 'Always use the light look, the static orb and slower checks.',
  },
  {
    id: 'off',
    label: 'Off',
    detail: 'Always use the full look, including the live orb and blur.',
  },
]

/** Lite mode choice for this account. Saved on this browser per account. */
function LiteModePanel() {
  const { session } = useAuth()
  const { preference, effective, autoDetected } = useLiteMode()
  const accountId = session.user?.id ?? null

  const status =
    preference === 'auto'
      ? autoDetected
        ? 'Lite mode is on because this device looks slow.'
        : 'Lite mode is off. Auto turns it on if this device runs slow.'
      : preference === 'on'
        ? 'Lite mode is on.'
        : 'Lite mode is off.'

  return (
    <section aria-labelledby="lite-mode-heading" className="panel lite-mode-panel">
      <div className="panel-head">
        <h2 className="panel-title" id="lite-mode-heading">
          Lite mode
        </h2>
        <span className="panel-tag">{effective ? 'On now' : 'Off now'}</span>
      </div>
      <p className="account-lede">
        Lite mode keeps Nexus light on slow computers. It shows a static orb instead of
        the live 3D orb, removes blur, stops big background motion, shortens transitions
        and checks for updates less often. The layout and colours stay the same.
      </p>
      <div aria-label="Lite mode" className="account-role-options lite-mode-options" role="group">
        {OPTIONS.map((option) => (
          <button
            aria-label={option.label}
            aria-pressed={preference === option.id}
            className={`account-role-option${preference === option.id ? ' is-selected' : ''}`}
            key={option.id}
            onClick={() => setLitePreference(option.id, accountId)}
            type="button"
          >
            <strong>{option.label}</strong>
            <span>{option.detail}</span>
          </button>
        ))}
      </div>
      <p className="account-help" role="status">
        {status}
      </p>
      {preference !== 'auto' && (
        <p className="lite-mode-manual">
          Manual pick. Choose Auto to let Nexus detect slow devices again.
        </p>
      )}
    </section>
  )
}

export default LiteModePanel
