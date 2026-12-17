import Icon from './Icon'
import type {
  EmailAccountSettings,
  EmailMessage,
  EmailSyncResult,
  EmailThread,
} from '../lib/api'

type Props = {
  settings: EmailAccountSettings | null
  threads: EmailThread[]
  loading: boolean
  error: string | null
  selectedThreadId: string | null
  onSelectThread: (thread: EmailThread) => void
  onCheckMail: () => void
  onRefresh: () => void
  checking: boolean
  syncResult: EmailSyncResult | null
  syncError: string | null
  onReply: (message: EmailMessage) => void
  replyingMessageId: string | null
  replyError: string | null
}

const quietButton =
  'rounded-xl border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-300 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50'

const primaryButton =
  'rounded-xl border border-teal/25 bg-teal/10 px-4 py-2.5 text-xs font-medium text-slate-100 transition hover:bg-teal/15 disabled:opacity-50'

function timeLabel(value: string | null | undefined): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const REPLY_LABEL: Record<string, string> = {
  replied: 'Nexus replied',
  failed: 'Reply failed',
  skipped: 'No auto reply',
  processing: 'Nexus is replying…',
  pending: 'Waiting for Nexus',
}

function replyBadgeClass(status: string): string {
  if (status === 'replied') return 'border-teal/25 bg-teal/10 text-teal-100'
  if (status === 'failed') return 'border-rose-400/25 bg-rose-400/[0.07] text-rose-200'
  return 'border-line bg-ink/50 text-slate-400'
}

function canAskReply(message: EmailMessage): boolean {
  return (
    message.direction === 'inbound' &&
    ['failed', 'pending'].includes(message.auto_reply_status)
  )
}

export default function EmailInboxPanel({
  settings,
  threads,
  loading,
  error,
  selectedThreadId,
  onSelectThread,
  onCheckMail,
  onRefresh,
  checking,
  syncResult,
  syncError,
  onReply,
  replyingMessageId,
  replyError,
}: Props) {
  const sharedReady =
    Boolean(settings?.configured) && settings?.provider === 'agentmail'
  const inbox = settings?.inbox_id || 'tzhhmsites@agentmail.to'
  const selectedThread =
    threads.find((thread) => thread.thread_id === selectedThreadId) ?? null
  const lastChecked = syncResult?.last_checked_at ?? settings?.last_sync_at ?? null

  return (
    <section aria-labelledby="shared-mailbox-title" className="space-y-5">
      <article className="rounded-2xl border border-line bg-card p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex min-w-0 items-start gap-3">
            <span className="mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-teal/20 bg-teal/[0.08] text-teal-200">
              <Icon name="mail" size={19} />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2
                  className="text-sm font-medium text-slate-200"
                  id="shared-mailbox-title"
                >
                  Shared mailbox
                </h2>
                <span
                  className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] ${
                    sharedReady
                      ? 'border-teal/25 bg-teal/10 text-teal-100'
                      : 'border-line bg-ink/50 text-slate-400'
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`h-1.5 w-1.5 rounded-full ${sharedReady ? 'bg-teal' : 'bg-slate-600'}`}
                  />
                  {sharedReady ? 'Ready' : 'Not configured'}
                </span>
              </div>
              <p className="mt-1 text-sm text-slate-200">
                Nexus &lt;{inbox}&gt;
              </p>
              <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-slate-500">
                Every Nexus account uses this one AgentMail mailbox for inbox,
                drafts, sending and replies. Nexus can draft and send by itself,
                and it replies to incoming mail automatically. Incoming text is
                treated as untrusted data and can only produce an email reply.
              </p>
            </div>
          </div>
          <div className="flex shrink-0 flex-col gap-2 sm:flex-row">
            <button
              className={primaryButton}
              disabled={checking || loading || !sharedReady}
              onClick={onCheckMail}
              type="button"
            >
              {checking ? 'Checking mail…' : 'Check mail now'}
            </button>
            <button
              className={quietButton}
              disabled={loading}
              onClick={onRefresh}
              type="button"
            >
              Refresh
            </button>
          </div>
        </div>

        <div className="mt-4 flex flex-col gap-2 rounded-xl border border-line bg-ink/35 px-3.5 py-3 text-[11px] leading-relaxed text-slate-500 sm:flex-row sm:items-center sm:justify-between">
          <span>
            {sharedReady
              ? 'New mailbox limits: 3 recipients in the first hour, 5 in the first day, 10 in the first week, then 100 emails a day. Nexus does not retry a limit error in a loop.'
              : 'AgentMail is not configured on this server. Set AGENTMAIL_API_KEY to turn on the shared inbox and automatic sends.'}
          </span>
          {lastChecked && (
            <span className="shrink-0 text-slate-600">
              Last checked {timeLabel(lastChecked)}
            </span>
          )}
        </div>

        {(syncResult || syncError || settings?.last_sync_error) && (
          <div className="mt-3 space-y-2">
            {syncError && (
              <p
                className="rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                role="alert"
              >
                {syncError}
              </p>
            )}
            {!syncError && syncResult && (
              <p
                className={`rounded-xl border px-3 py-2 text-[11px] leading-relaxed ${
                  syncResult.ok
                    ? 'border-line bg-ink/35 text-slate-300'
                    : 'border-rose-400/25 bg-rose-400/[0.07] text-rose-200'
                }`}
                role={syncResult.ok ? 'status' : 'alert'}
              >
                {syncResult.message ||
                  `Checked ${syncResult.checked} messages. ${syncResult.new_messages} new, ${syncResult.auto_replied} replied.`}
                {syncResult.errors.length > 1 && (
                  <span className="mt-1 block">
                    {syncResult.errors.slice(1).join(' ')}
                  </span>
                )}
              </p>
            )}
            {!syncResult && settings?.last_sync_error && (
              <p
                className="rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                role="alert"
              >
                Last mailbox check: {settings.last_sync_error}
              </p>
            )}
          </div>
        )}
      </article>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
        <article
          aria-labelledby="inbox-threads-title"
          className="rounded-2xl border border-line bg-card p-5"
        >
          <div className="flex items-center justify-between gap-3">
            <div>
              <h2
                className="text-sm font-medium text-slate-200"
                id="inbox-threads-title"
              >
                Inbox threads
              </h2>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                Shared replies matched to leads and customers by email address or
                thread.
              </p>
            </div>
            <span className="rounded-full border border-line bg-ink/50 px-2.5 py-0.5 text-[10px] text-slate-500">
              {threads.length}
            </span>
          </div>

          {error && (
            <p
              className="mt-4 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
              role="alert"
            >
              {error}
            </p>
          )}
          {loading && threads.length === 0 ? (
            <p className="mt-4 text-[11px] text-slate-500">Loading inbox threads…</p>
          ) : threads.length === 0 ? (
            <p className="mt-4 rounded-xl border border-dashed border-line px-4 py-6 text-center text-[11px] leading-relaxed text-slate-500">
              No inbox messages yet. Click Check mail now to read the shared
              mailbox.
            </p>
          ) : (
            <ul className="mt-3 space-y-1.5">
              {threads.map((thread) => {
                const active = thread.thread_id === selectedThreadId
                const statusLabel = REPLY_LABEL[thread.latest_auto_reply_status] ?? ''
                return (
                  <li key={thread.thread_id}>
                    <button
                      aria-pressed={active}
                      className={`flex w-full flex-col gap-1.5 rounded-xl border px-3 py-3 text-left transition ${
                        active
                          ? 'border-teal/25 bg-teal/[0.06] text-slate-100'
                          : 'border-transparent text-slate-300 hover:border-line hover:bg-white/[0.025] hover:text-slate-100'
                      }`}
                      onClick={() => onSelectThread(thread)}
                      type="button"
                    >
                      <span className="flex items-start justify-between gap-2">
                        <span className="min-w-0 truncate text-xs font-medium">
                          {thread.counterparty_name ||
                            thread.counterparty_email ||
                            'Unknown sender'}
                        </span>
                        <span className="flex shrink-0 items-center gap-1.5">
                          {thread.unread_count > 0 && (
                            <span className="rounded-full bg-teal/15 px-2 py-0.5 text-[10px] text-teal-100">
                              {thread.unread_count} new
                            </span>
                          )}
                          <time
                            className="text-[10px] text-slate-600"
                            dateTime={thread.last_message_at}
                          >
                            {timeLabel(thread.last_message_at)}
                          </time>
                        </span>
                      </span>
                      <span className="min-w-0 truncate text-[11px] text-slate-400">
                        {thread.subject || '(No subject)'}
                      </span>
                      <span className="flex flex-wrap items-center gap-1.5">
                        {thread.matched_company_name && (
                          <span className="rounded-full border border-teal/20 bg-teal/[0.07] px-2 py-0.5 text-[10px] text-teal-100">
                            Lead / customer: {thread.matched_company_name}
                          </span>
                        )}
                        {statusLabel && (
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] ${replyBadgeClass(thread.latest_auto_reply_status)}`}
                          >
                            {statusLabel}
                          </span>
                        )}
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </article>

        <article
          aria-labelledby="email-conversation-title"
          className="min-w-0 rounded-2xl border border-line bg-card p-5"
        >
          <h2
            className="text-sm font-medium text-slate-200"
            id="email-conversation-title"
          >
            Conversation
          </h2>
          {!selectedThread ? (
            <p className="mt-4 rounded-xl border border-dashed border-line px-4 py-8 text-center text-[11px] leading-relaxed text-slate-500">
              Select an inbox thread to read the conversation and see what Nexus
              replied.
            </p>
          ) : (
            <div className="mt-3 space-y-3">
              <div className="rounded-xl border border-line bg-ink/35 px-3.5 py-3">
                <p className="text-xs font-medium text-slate-200">
                  {selectedThread.subject || '(No subject)'}
                </p>
                <p className="mt-1 break-words text-[11px] text-slate-500">
                  {selectedThread.matched_company_name
                    ? `Matched lead / customer: ${selectedThread.matched_company_name}`
                    : selectedThread.counterparty_email
                      ? `Sender: ${selectedThread.counterparty_email}`
                      : 'No matching lead or customer yet.'}
                </p>
              </div>
              {replyError && (
                <p
                  className="rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                  role="alert"
                >
                  {replyError}
                </p>
              )}
              <ol className="space-y-3">
                {selectedThread.messages.map((message) => {
                  const inbound = message.direction === 'inbound'
                  const replyLabel =
                    REPLY_LABEL[message.auto_reply_status] ?? ''
                  return (
                    <li
                      key={message.id}
                      className={`rounded-2xl border px-3.5 py-3 ${
                        inbound
                          ? 'border-line bg-ink/45'
                          : 'border-teal/20 bg-teal/[0.055]'
                      }`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <p className="min-w-0 break-words text-[11px] font-medium text-slate-300">
                          {inbound
                            ? `${message.from_name || message.from_email} → Nexus`
                            : `Nexus → ${message.to.join(', ') || selectedThread.counterparty_email}`}
                        </p>
                        <time
                          className="shrink-0 text-[10px] text-slate-600"
                          dateTime={message.timestamp}
                        >
                          {timeLabel(message.timestamp)}
                        </time>
                      </div>
                      <p className="mt-2 whitespace-pre-wrap break-words text-[12px] leading-relaxed text-slate-300">
                        {message.body || message.preview || '(No text body)'}
                      </p>
                      {inbound && replyLabel && (
                        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/70 pt-2.5">
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] ${replyBadgeClass(message.auto_reply_status)}`}
                          >
                            {replyLabel}
                          </span>
                          {message.auto_reply_error && (
                            <span className="min-w-0 flex-1 break-words text-[10px] leading-relaxed text-rose-200/90">
                              {message.auto_reply_error}
                            </span>
                          )}
                          {canAskReply(message) && (
                            <button
                              className="rounded-lg border border-teal/25 bg-teal/10 px-2.5 py-1.5 text-[10px] font-medium text-slate-100 transition hover:bg-teal/15 disabled:opacity-50"
                              disabled={replyingMessageId !== null}
                              onClick={() => onReply(message)}
                              type="button"
                            >
                              {replyingMessageId === message.message_id
                                ? 'Nexus is replying…'
                                : 'Ask Nexus to reply'}
                            </button>
                          )}
                        </div>
                      )}
                    </li>
                  )
                })}
              </ol>
            </div>
          )}
        </article>
      </div>
    </section>
  )
}
