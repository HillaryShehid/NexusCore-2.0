import type { View } from './panelModel'
import { tabClass } from './panelModel'

type Props = {
  isPage: boolean
  statusLabel: string
  todayLine: string
  unreadReminders: number
  view: View
  memoryCount: number
  reminderCount: number
  bestSelf: boolean
  bestSelfBusy: boolean
  onToggleBestSelf: () => void
  onNewChat: () => void
  onClose: () => void
  onSelectView: (view: View) => void
}

export default function ChatHeader({
  isPage,
  statusLabel,
  todayLine,
  unreadReminders,
  view,
  memoryCount,
  reminderCount,
  bestSelf,
  bestSelfBusy,
  onToggleBestSelf,
  onNewChat,
  onClose,
  onSelectView,
}: Props) {
  return (
    <>
    <header
      className={
        isPage
          ? 'nx-chat-panel-head'
          : 'nx-chat-panel-head flex items-center justify-between gap-3 border-b border-line/80 px-4 py-3'
      }
    >
      <div>
        <p className="nx-chat-panel-kicker text-[10px] font-semibold uppercase tracking-[0.18em] text-teal/80">
          Nexus
        </p>
        <p className="nx-chat-panel-status mt-0.5 text-[10px] text-slate-500">
          {statusLabel}
        </p>
        {!isPage && (
          <p className="nx-chat-panel-date mt-0.5 text-[10px] text-slate-500">
            {todayLine}
          </p>
        )}
      </div>
      <div className="flex items-center gap-2">
        <button
          aria-pressed={bestSelf}
          className={
            bestSelf
              ? 'rounded-full border border-teal/45 bg-teal/15 px-2.5 py-1.5 text-[10px] font-semibold text-teal-100 shadow-[0_0_16px_rgba(45,212,191,0.2)] transition'
              : 'rounded-full border border-line bg-white/[0.02] px-2.5 py-1.5 text-[10px] font-semibold text-slate-400 transition hover:border-teal/30 hover:text-slate-200'
          }
          disabled={bestSelfBusy}
          onClick={onToggleBestSelf}
          title="Answer and plan as your best self"
          type="button"
        >
          {bestSelf ? 'Best Self on' : 'Best Self off'}
        </button>
        <button
          className="nx-new-chat-button rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-slate-200"
          onClick={onNewChat}
          type="button"
        >
          New chat
        </button>
        {!isPage && (
          <button
            aria-label="Close Nexus panel"
            className="rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-slate-200"
        onClick={onClose}
            type="button"
          >
            Close
          </button>
        )}
      </div>
    </header>

    <div
      className="nx-chat-tabs flex flex-wrap items-center gap-1 border-b border-line/70 px-3 py-2"
      role="group"
      aria-label="Nexus views"
    >
          <button
            aria-pressed={view === 'chat'}
            className={tabClass(view === 'chat')}
            onClick={() => onSelectView('chat')}
            type="button"
          >
            Chat{unreadReminders > 0 ? ` (${unreadReminders})` : ''}
          </button>
          <button
            aria-pressed={view === 'memory'}
            className={tabClass(view === 'memory')}
        onClick={() => onSelectView('memory')}
            type="button"
          >
            Remembers ({memoryCount})
          </button>
          <button
            aria-pressed={view === 'reminders'}
            className={tabClass(view === 'reminders')}
            data-tour="reminders"
        onClick={() => onSelectView('reminders')}
            type="button"
          >
            Reminders ({reminderCount})
          </button>
    </div>
    </>
  )
}
