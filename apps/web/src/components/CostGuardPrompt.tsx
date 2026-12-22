type CostGuardPromptProps = {
  message: string
  busy?: boolean
  onRunAnyway: () => void
  onCancel: () => void
}

/**
 * Plain one-line cost question with two choices. Run anyway applies to this
 * one job only; the next job asks again.
 */
export default function CostGuardPrompt({
  message,
  busy = false,
  onRunAnyway,
  onCancel,
}: CostGuardPromptProps) {
  return (
    <div
      aria-label="Cost guard"
      aria-live="polite"
      className="money-guard-prompt"
      data-testid="cost-guard-prompt"
      role="group"
    >
      <p className="money-guard-question">{message}</p>
      <div className="money-guard-actions">
        <button
          className="money-guard-run"
          disabled={busy}
          onClick={onRunAnyway}
          type="button"
        >
          Run anyway
        </button>
        <button
          className="money-guard-cancel"
          disabled={busy}
          onClick={onCancel}
          type="button"
        >
          Cancel
        </button>
      </div>
    </div>
  )
}
