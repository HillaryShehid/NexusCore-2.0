import { useRef, type ReactNode, type RefObject } from 'react'
import { useModalDialog } from '../lib/useModalDialog'

type Props = {
  children: ReactNode
  /** Field that receives focus when the dialog opens. */
  initialFocusRef: RefObject<HTMLElement | null>
  onClose: () => void
}

/**
 * The Add a key dialog shell. It reuses the Add a key fields and their state
 * from NexusRoute; it only adds the modal frame around them.
 */
export default function AddKeyDialog({ children, initialFocusRef, onClose }: Props) {
  const panelRef = useRef<HTMLDivElement>(null)
  useModalDialog({ panelRef, initialFocusRef, onClose })

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink/80 px-4 py-8 backdrop-blur-sm"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
    >
      <div
        aria-labelledby="add-key-dialog-title"
        aria-modal="true"
        className="w-full max-w-lg rounded-2xl border border-line bg-card shadow-2xl outline-none"
        ref={panelRef}
        role="dialog"
        tabIndex={-1}
      >
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
          <div>
            <h2 className="text-sm font-medium text-slate-100" id="add-key-dialog-title">
              Add a key
            </h2>
            <p className="mt-1 text-[11px] text-slate-500">
              Free-tier keys only. The key is encrypted for this account and shown masked.
            </p>
          </div>
          <button
            aria-label="Close add key dialog"
            className="rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-slate-200"
            onClick={onClose}
            type="button"
          >
            Close
          </button>
        </div>

        <div className="px-5 py-4">{children}</div>
      </div>
    </div>
  )
}
