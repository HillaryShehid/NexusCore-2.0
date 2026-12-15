import type { Reminder } from '../../lib/api'
import type { PushState } from '../../lib/push'
import { dueLabel } from './panelModel'

type NotificationPermissionState = NotificationPermission | 'unsupported'

type Props = {
  demo: boolean
  accountTimezone: string
  notificationPermission: NotificationPermissionState
  speechSynthesisAvailable: boolean
  reminderVoice: boolean
  onToggleReminderVoice: () => void
  onEnableNotifications: () => void
  pushState: PushState
  pushBusy: boolean
  pushError: string | null
  onEnablePush: () => void
  onTurnOffPush: () => void
  standalone: boolean
  loading: boolean
  reminders: Reminder[]
  cancellingId: number | null
  error: string | null
  onCancelReminder: (id: number) => void
}

export default function RemindersView({
  demo,
  accountTimezone,
  notificationPermission,
  speechSynthesisAvailable,
  reminderVoice,
  onToggleReminderVoice,
  onEnableNotifications,
  pushState,
  pushBusy,
  pushError,
  onEnablePush,
  onTurnOffPush,
  standalone,
  loading,
  reminders,
  cancellingId,
  error,
  onCancelReminder,
}: Props) {
  return (
        <div className="flex-1 overflow-y-auto px-3 py-3">
          <p className="px-1 pb-2 text-[10px] leading-relaxed text-slate-500">
            Reminders Nexus will speak first with. Set one in chat by typing
            “remind me in 10 minutes to take the chicken out”. Times follow your
            account timezone ({accountTimezone}).
          </p>

          <div className="mb-3 space-y-2 rounded-xl border border-line bg-ink/50 px-3 py-2.5">
            {demo ? (
              <p className="text-[10px] leading-relaxed text-slate-500">
                Demo mode keeps alerts quiet. Browser notifications, spoken reminders
                and phone ringing are off; you can still cancel a sample reminder below.
              </p>
            ) : (
              <>
            {notificationPermission === 'unsupported' && (
              <p className="text-[10px] leading-relaxed text-slate-500">
                Browser notifications are not supported here. The reminder still
                appears in the chat.
              </p>
            )}
            {notificationPermission === 'default' && (
              <button
                className="rounded-lg border border-teal/30 bg-teal/10 px-2.5 py-1.5 text-[10px] font-medium text-teal transition hover:bg-teal/20"
                onClick={() => void onEnableNotifications()}
                type="button"
              >
                Enable browser notifications
              </button>
            )}
            {notificationPermission === 'granted' && (
              <p className="text-[10px] text-teal/80">Browser notifications are on.</p>
            )}
            {notificationPermission === 'denied' && (
              <p className="text-[10px] leading-relaxed text-amber-200">
                Browser notifications are blocked in this browser. Allow them in
                site settings to see reminders outside this tab.
              </p>
            )}
            {speechSynthesisAvailable ? (
              <label className="flex items-center gap-2 text-[11px] text-slate-300">
                <input
                  aria-label="Speak reminders aloud"
                  checked={reminderVoice}
                  className="accent-teal"
                  onChange={onToggleReminderVoice}
                  type="checkbox"
                />
                Speak reminders aloud
              </label>
            ) : (
              <p className="text-[10px] leading-relaxed text-slate-500">
                Spoken reminders are not supported in this browser.
              </p>
            )}

            <div className="mt-2 border-t border-line/70 pt-2">
              <div className="flex items-center justify-between gap-2">
                <p className="text-[11px] font-medium text-slate-300">Ring my phone</p>
                {pushState === 'on' ? (
                  <button
                    className="rounded-lg border border-line px-2 py-1 text-[10px] text-slate-400 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-40"
                    disabled={pushBusy}
                    onClick={() => void onTurnOffPush()}
                    type="button"
                  >
                    Turn off
                  </button>
                ) : pushState === 'off' || pushState === 'blocked' ? (
                  <button
                    className="rounded-lg border border-teal/30 bg-teal/10 px-2.5 py-1.5 text-[10px] font-medium text-teal transition hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-40"
                    disabled={pushBusy}
                    onClick={() => void onEnablePush()}
                    type="button"
                  >
                    {pushState === 'blocked' ? 'Try again' : 'Turn on'}
                  </button>
                ) : pushState === 'asking' ? (
                  <button
                    className="rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-500"
                    disabled
                    type="button"
                  >
                    Asking…
                  </button>
                ) : null}
              </div>
              {pushState === 'on' && (
                <p className="mt-1 text-[10px] leading-relaxed text-teal/80">
                  On. A due reminder rings this phone even when Nexus is closed.
                </p>
              )}
              {pushState === 'off' && (
                <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                  Off. Turn it on to let a due reminder ring this phone.
                </p>
              )}
              {pushState === 'asking' && (
                <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                  Asking this browser for notification permission…
                </p>
              )}
              {pushState === 'unsupported' && (
                <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                  This browser cannot ring your phone yet. On iPhone, add Nexus to
                  your home screen first. Reminders still appear in the chat.
                </p>
              )}
              {pushState === 'unavailable' && (
                <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                  Phone ringing is not set up on this server.
                </p>
              )}
              {pushState === 'blocked' && (
                <p className="mt-1 text-[10px] leading-relaxed text-amber-200">
                  Notifications are blocked. Allow them in site settings, then try
                  again.
                </p>
              )}
              {pushError && (
                <p className="mt-1 text-[10px] leading-relaxed text-amber-200" role="alert">
                  {pushError}
                </p>
              )}
              {!standalone && (
                <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                  Add Nexus to your home screen to let it ring your phone.
                </p>
              )}
            </div>
              </>
            )}
          </div>

          {loading && (
            <p className="px-1 text-[11px] text-slate-500">Loading reminders…</p>
          )}

          {!loading && reminders.length === 0 && (
            <p className="px-1 text-[11px] leading-relaxed text-slate-500">
              No reminders waiting. Try “remind me in 10 minutes to take the
              chicken out”, “remind me at 6pm to call Sam”, or “remind me tomorrow
              at 9am to send the invoice”.
            </p>
          )}

          <ul className="space-y-2">
            {reminders.map((reminder) => (
              <li
                className="rounded-xl border border-line bg-ink/50 px-3 py-2"
                key={reminder.id}
              >
                <p className="text-[11px] leading-relaxed text-slate-300">
                  {reminder.text}
                </p>
                <div className="mt-1 flex items-center justify-between gap-2">
                  <p className="text-[10px] text-slate-500">{dueLabel(reminder.due_at, reminder.timezone)}</p>
                  <button
                    aria-label={`Cancel reminder: ${reminder.text}`}
                    className="rounded-lg border border-line px-1.5 py-0.5 text-[10px] text-slate-500 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-40"
                    disabled={cancellingId === reminder.id}
                    onClick={() => void onCancelReminder(reminder.id)}
                    type="button"
                  >
                    Cancel
                  </button>
                </div>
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
