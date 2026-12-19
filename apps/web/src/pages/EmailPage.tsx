import {
  useCallback,
  useEffect,
  useState,
  type FormEvent,
  type MouseEvent,
} from 'react'
import EmailInboxPanel from '../components/EmailInboxPanel'
import EmailSettingsPanel from '../components/EmailSettingsPanel'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { emailPage } from './destinations'
import {
  ApiError,
  checkEmailNow,
  createEmailDraft,
  getEmailSettings,
  listEmails,
  listEmailThreads,
  markEmailThreadRead,
  regenerateEmailDraft,
  replyToEmailMessage,
  reviseEmailDraft,
  sendEmailDraft,
  updateEmailDraft,
  type EmailAccountSettings,
  type EmailItem,
  type EmailMessage,
  type EmailStatus,
  type EmailSyncResult,
  type EmailThread,
} from '../lib/api'
import { prefersReducedMotion } from '../lib/motion'

const EMPTY_SETTINGS: EmailAccountSettings = {
  configured: false,
  provider: 'resend',
  from_email: '',
  from_name: '',
  masked_key: '',
  updated_at: null,
  host: '',
  port: 465,
  username: '',
  tls: true,
  password_set: false,
  masked_password: '',
}

const STATUS_DOT: Record<EmailStatus, string> = {
  draft: 'bg-slate-400',
  sent: 'bg-teal',
  failed: 'bg-rose-400',
}

const STATUS_LABEL: Record<EmailStatus, string> = {
  draft: 'Draft',
  sent: 'Sent',
  failed: 'Failed',
}

const fieldClass =
  'mt-1.5 w-full rounded-lg border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40 disabled:opacity-60'
const quietButton =
  'w-full rounded-lg border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-300 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50 sm:w-auto'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function timeLabel(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function EmailStatusBadge({ status }: { status: EmailStatus }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 text-[10px] text-slate-400">
      <span
        aria-hidden="true"
        className={`h-1.5 w-1.5 rounded-full ${STATUS_DOT[status]}`}
      />
      {STATUS_LABEL[status]}
    </span>
  )
}

function EmailPage() {
  const [emails, setEmails] = useState<EmailItem[]>([])
  const [listLoading, setListLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [settings, setSettings] = useState<EmailAccountSettings | null>(null)
  const [settingsLoading, setSettingsLoading] = useState(true)
  const [threads, setThreads] = useState<EmailThread[]>([])
  const [threadsLoading, setThreadsLoading] = useState(true)
  const [threadsError, setThreadsError] = useState<string | null>(null)
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const [syncResult, setSyncResult] = useState<EmailSyncResult | null>(null)
  const [syncError, setSyncError] = useState<string | null>(null)
  const [replyingMessageId, setReplyingMessageId] = useState<string | null>(null)
  const [replyError, setReplyError] = useState<string | null>(null)

  const [instruction, setInstruction] = useState('')
  const [writing, setWriting] = useState(false)
  const [sendingAuto, setSendingAuto] = useState(false)
  const [writeError, setWriteError] = useState<string | null>(null)

  const [selected, setSelected] = useState<EmailItem | null>(null)
  const [to, setTo] = useState('')
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [change, setChange] = useState('')
  const [saving, setSaving] = useState(false)
  const [busyAction, setBusyAction] = useState<'revise' | 'regenerate' | 'send' | null>(
    null,
  )
  const [editorError, setEditorError] = useState<string | null>(null)
  const [editorNotice, setEditorNotice] = useState<string | null>(null)

  const refreshEmails = useCallback(async () => {
    try {
      const rows = await listEmails()
      setEmails(rows)
      setLoadError(null)
      return rows
    } catch (cause) {
      setLoadError(message(cause, 'Could not read your emails.'))
      return null
    } finally {
      setListLoading(false)
    }
  }, [])

  const refreshThreads = useCallback(async () => {
    try {
      const rows = await listEmailThreads()
      setThreads(rows)
      setThreadsError(null)
      return rows
    } catch (cause) {
      setThreadsError(message(cause, 'Could not read the shared inbox.'))
      return null
    } finally {
      setThreadsLoading(false)
    }
  }, [])

  const refreshSettings = useCallback(async () => {
    try {
      const account = await getEmailSettings()
      setSettings(account)
      return account
    } catch (cause) {
      setLoadError(
        (current) => current ?? message(cause, 'Could not read the sending account.'),
      )
      return null
    } finally {
      setSettingsLoading(false)
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const rows = await listEmails()
        if (!cancelled) {
          setEmails(rows)
          setLoadError(null)
        }
      } catch (cause) {
        if (!cancelled) setLoadError(message(cause, 'Could not read your emails.'))
      } finally {
        if (!cancelled) setListLoading(false)
      }
    })()
    void (async () => {
      try {
        const account = await getEmailSettings()
        if (!cancelled) setSettings(account)
      } catch (cause) {
        if (!cancelled) {
          setSettings(EMPTY_SETTINGS)
          setLoadError((current) => current ?? message(cause, 'Could not read the sending account.'))
        }
      } finally {
        if (!cancelled) setSettingsLoading(false)
      }
    })()
    void (async () => {
      try {
        const rows = await listEmailThreads()
        if (!cancelled) {
          setThreads(rows)
          setThreadsError(null)
        }
      } catch (cause) {
        if (!cancelled) {
          setThreadsError(message(cause, 'Could not read the shared inbox.'))
        }
      } finally {
        if (!cancelled) setThreadsLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (threads.length === 0) return
    const requested = new URLSearchParams(window.location.search).get('thread')
    if (requested && threads.some((thread) => thread.thread_id === requested)) {
      setSelectedThreadId(requested)
    }
  }, [threads])

  const readOnly = selected?.status === 'sent'
  const editable = selected !== null && !readOnly
  const dirty =
    editable && selected !== null
      ? to !== selected.to || subject !== selected.subject || body !== selected.body
      : false
  const configured = Boolean(settings?.configured)
  const sharedReady =
    Boolean(settings?.configured) && settings?.provider === 'agentmail'
  const senderName =
    settings?.provider === 'agentmail'
      ? 'AgentMail'
      : settings?.provider === 'smtp'
        ? 'SMTP'
        : 'Resend'
  const busy = busyAction !== null || saving || writing || sendingAuto
  const drafting = emails.filter((item) => item.status === 'draft').length
  const sentCount = emails.filter((item) => item.status === 'sent').length
  const failedCount = emails.filter((item) => item.status === 'failed').length

  function upsertEmail(next: EmailItem) {
    setEmails((current) => {
      const rest = current.filter((item) => item.id !== next.id)
      return [next, ...rest].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    })
  }

  function showInEditor(next: EmailItem) {
    setSelected(next)
    setTo(next.to)
    setSubject(next.subject)
    setBody(next.body)
    setChange('')
    setEditorError(null)
    setEditorNotice(null)
  }

  async function saveIfDirty(): Promise<EmailItem | null> {
    if (!selected) return null
    if (selected.status === 'sent') return selected
    if (!dirty) return selected
    setSaving(true)
    try {
      const updated = await updateEmailDraft(selected.id, { to, subject, body })
      upsertEmail(updated)
      setSelected(updated)
      setEditorError(null)
      return updated
    } catch (cause) {
      setEditorError(message(cause, 'Could not save this draft.'))
      return null
    } finally {
      setSaving(false)
    }
  }

  async function handleSaveDraft() {
    if (!dirty || busy) return
    const saved = await saveIfDirty()
    if (saved) setEditorNotice('Draft saved.')
  }

  async function handleWriteDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = instruction.trim()
    if (!text || writing || sendingAuto) return
    if (editable && dirty) {
      const saved = await saveIfDirty()
      if (!saved) return
    }
    setWriting(true)
    setWriteError(null)
    try {
      const created = await createEmailDraft(text)
      upsertEmail(created)
      showInEditor(created)
      setInstruction('')
    } catch (cause) {
      setWriteError(message(cause, 'Nexus could not write the draft.'))
    } finally {
      setWriting(false)
    }
  }

  async function handleNexusSends() {
    const text = instruction.trim()
    if (!text || writing || sendingAuto) return
    if (editable && dirty) {
      const saved = await saveIfDirty()
      if (!saved) return
    }
    setSendingAuto(true)
    setWriteError(null)
    setEditorError(null)
    setEditorNotice(null)
    try {
      const result = await createEmailDraft(text, { send: true })
      upsertEmail(result)
      showInEditor(result)
      setInstruction('')
      if (result.status === 'sent') {
        setEditorNotice('Nexus drafted and sent the email. It is now in your list as sent.')
      } else if (result.status === 'failed') {
        setEditorError(result.error || 'Nexus could not send the email.')
      }
    } catch (cause) {
      setWriteError(message(cause, 'Nexus could not draft and send the email.'))
    } finally {
      setSendingAuto(false)
    }
  }

  async function handleCheckMail() {
    if (checking) return
    setChecking(true)
    setSyncError(null)
    setSyncResult(null)
    setReplyError(null)
    try {
      const result = await checkEmailNow()
      if (result.ok) {
        setSyncResult(result)
      } else {
        setSyncResult(null)
        setSyncError(
          result.errors.join(' ') || result.message || 'The mailbox check found a problem.',
        )
      }
      await Promise.all([refreshThreads(), refreshEmails(), refreshSettings()])
    } catch (cause) {
      setSyncError(message(cause, 'Could not check the shared mailbox.'))
    } finally {
      setChecking(false)
    }
  }

  async function handleSelectThread(thread: EmailThread) {
    setSelectedThreadId(thread.thread_id)
    setReplyError(null)
    if (thread.unread_count > 0) {
      try {
        const updated = await markEmailThreadRead(thread.thread_id)
        setThreads((current) =>
          current.map((item) =>
            item.thread_id === updated.thread_id ? updated : item,
          ),
        )
      } catch {
        // Reading the thread still works when the read mark cannot be saved.
      }
    }
  }

  async function handleReplyWithNexus(item: EmailMessage) {
    if (replyingMessageId) return
    setReplyingMessageId(item.message_id)
    setReplyError(null)
    try {
      const updated = await replyToEmailMessage(item.message_id)
      await Promise.all([refreshThreads(), refreshEmails()])
      if (
        updated.auto_reply_status === 'failed' ||
        updated.auto_reply_status === 'skipped'
      ) {
        setReplyError(
          updated.auto_reply_error || 'Nexus could not reply to this email.',
        )
      }
    } catch (cause) {
      setReplyError(message(cause, 'Nexus could not reply right now.'))
    } finally {
      setReplyingMessageId(null)
    }
  }

  async function handleSettingsRemoved() {
    try {
      setSettings(await getEmailSettings())
    } catch {
      setSettings(EMPTY_SETTINGS)
    }
  }

  async function handleRevise() {
    if (!selected || selected.status === 'sent' || busyAction) return
    const request = change.trim()
    if (!request) {
      setEditorError(
        'Tell Nexus what to change first, for example “shorter” or “mention the deadline Friday”.',
      )
      return
    }
    setBusyAction('revise')
    setEditorError(null)
    setEditorNotice(null)
    try {
      const saved = await saveIfDirty()
      if (!saved) return
      const updated = await reviseEmailDraft(saved.id, request)
      upsertEmail(updated)
      showInEditor(updated)
      setEditorNotice('Draft updated. Review it before sending.')
    } catch (cause) {
      setEditorError(message(cause, 'Nexus could not update this draft.'))
    } finally {
      setBusyAction(null)
    }
  }

  async function handleRegenerate() {
    if (!selected || selected.status === 'sent' || busyAction) return
    setBusyAction('regenerate')
    setEditorError(null)
    setEditorNotice(null)
    try {
      const updated = await regenerateEmailDraft(selected.id)
      upsertEmail(updated)
      showInEditor(updated)
      setEditorNotice('Fresh draft ready. Review it before sending.')
    } catch (cause) {
      setEditorError(message(cause, 'Nexus could not regenerate this draft.'))
    } finally {
      setBusyAction(null)
    }
  }

  async function handleSend() {
    if (!selected || selected.status === 'sent' || busyAction) return
    if (!configured) {
      setEditorError(
        'Sending is blocked because no sending account is set up. Add a sending account in Sending account settings.',
      )
      return
    }
    const id = selected.id
    setBusyAction('send')
    setEditorError(null)
    setEditorNotice(null)
    try {
      const saved = await saveIfDirty()
      if (!saved) return
      if (!saved.to.trim()) {
        setEditorError(
          'No email address is set. Add a recipient in the To field, or open Researcher on the Business page to use the lead contact form, phone or social page.',
        )
        return
      }
      if (!saved.subject.trim()) {
        setEditorError('Add a subject before sending.')
        return
      }
      if (!saved.body.trim()) {
        setEditorError('Write a body before sending.')
        return
      }
      const sent = await sendEmailDraft(saved.id, saved.revision)
      upsertEmail(sent)
      showInEditor(sent)
      setEditorNotice('Sent. The email is now in your list as sent.')
    } catch (cause) {
      setEditorError(message(cause, 'The email could not be sent.'))
      // A failed send is stored with status failed. Refresh so the list and the
      // editor show the real saved state.
      const rows = await refreshEmails()
      const latest = rows?.find((item) => item.id === id)
      if (latest) {
        setSelected(latest)
        setTo(latest.to)
        setSubject(latest.subject)
        setBody(latest.body)
        if (latest.status === 'failed' && latest.error) {
          // The editor already shows this saved error under “Last attempt failed”.
          setEditorError(null)
        }
      }
    } finally {
      setBusyAction(null)
    }
  }

  async function selectEmail(item: EmailItem) {
    if (busy) return
    if (selected?.id === item.id) {
      showInEditor(item)
      return
    }
    if (editable && dirty) {
      const saved = await saveIfDirty()
      if (!saved) return
    }
    showInEditor(item)
  }

  async function copyDraft() {
    const lines: string[] = []
    if (to.trim()) lines.push(`To: ${to.trim()}`)
    lines.push(`Subject: ${subject.trim()}`, '', body)
    const text = lines.join('\n')
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard is not available.')
      }
      await navigator.clipboard.writeText(text)
      setEditorNotice('Draft copied.')
    } catch {
      setEditorNotice('Clipboard is not available here. Select the text and copy it.')
    }
  }

  function focusSettings(event: MouseEvent<HTMLAnchorElement>) {
    event.preventDefault()
    document.getElementById('email-settings')?.scrollIntoView?.({
      behavior: prefersReducedMotion() ? 'auto' : 'smooth',
      block: 'start',
    })
    const target =
      document.getElementById('email-smtp-host') ??
      document.getElementById('email-resend-key')
    target?.focus({ preventScroll: true })
  }

  return (
    <section aria-labelledby="email-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={emailPage} />
        <p className="eyebrow">Communication</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="email-title">
            Email
          </h1>
          <span className="status-pill">Shared mailbox · Nexus can send</span>
        </div>
        <p className="section-lede">
          Every Nexus account uses one shared AgentMail mailbox, Nexus
          &lt;tzhhmsites@agentmail.to&gt;. Ask Nexus to write a draft for review, or
          press Nexus sends to let it draft and send now. Customer replies arrive in
          the inbox threads, where Nexus can read them and answer by itself.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Email summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <article className="rounded-2xl border border-line bg-card p-4">
          <p className="text-[11px] text-slate-500">Drafts</p>
          <p className="mt-1 text-2xl font-medium tracking-tight text-slate-100">
            {listLoading ? '—' : drafting}
          </p>
          <p className="mt-1 text-[10px] text-slate-600">Waiting for your review</p>
        </article>
        <article className="rounded-2xl border border-line bg-card p-4">
          <p className="text-[11px] text-slate-500">Sent</p>
          <p className="mt-1 text-2xl font-medium tracking-tight text-slate-100">
            {listLoading ? '—' : sentCount}
          </p>
          <p className="mt-1 text-[10px] text-slate-600">Sent by your sending account</p>
        </article>
        <article className="rounded-2xl border border-line bg-card p-4">
          <p className="text-[11px] text-slate-500">Failed</p>
          <p className="mt-1 text-2xl font-medium tracking-tight text-slate-100">
            {listLoading ? '—' : failedCount}
          </p>
          <p className="mt-1 text-[10px] text-slate-600">Kept with the error</p>
        </article>
        <article className="rounded-2xl border border-line bg-card p-4">
          <p className="text-[11px] text-slate-500">Shared mailbox</p>
          <p className="mt-1 text-lg font-medium tracking-tight text-slate-100">
            {settingsLoading ? '—' : sharedReady ? 'Ready' : configured ? 'Legacy ready' : 'Not set up'}
          </p>
          <p className="mt-1 text-[10px] text-slate-600">
            {sharedReady
              ? 'Hilal Shahid <tzhhmsites@agentmail.to>'
              : configured
                ? `${senderName} account saved`
                : 'Drafting and copy still work'}
          </p>
        </article>
      </section>

      <EmailInboxPanel
        checking={checking}
        error={threadsError}
        loading={threadsLoading}
        onCheckMail={() => void handleCheckMail()}
        onRefresh={() => {
          void Promise.all([refreshThreads(), refreshEmails(), refreshSettings()])
        }}
        onReply={(item) => void handleReplyWithNexus(item)}
        onSelectThread={(thread) => void handleSelectThread(thread)}
        replyError={replyError}
        replyingMessageId={replyingMessageId}
        selectedThreadId={selectedThreadId}
        settings={settings}
        syncError={syncError}
        syncResult={syncResult}
        threads={threads}
      />

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.85fr)]">
        <div className="min-w-0 space-y-5">
          <article
            aria-labelledby="email-compose-title"
            className="rounded-2xl border border-line bg-card p-5"
          >
            <h2 className="text-sm font-medium text-slate-200" id="email-compose-title">
              Write an email
            </h2>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
              Give Nexus a short instruction. Write draft opens it below for review.
              Nexus sends drafts and sends it now through the shared mailbox without
              waiting for a second click.
            </p>
            <form className="mt-4 space-y-3" onSubmit={handleWriteDraft}>
              <label className="block" htmlFor="email-instruction">
                <span className="text-[11px] font-medium text-slate-400">
                  What should Nexus write?
                </span>
                <textarea
                  className={`${fieldClass} resize-y`}
                  id="email-instruction"
                  maxLength={2000}
                  onChange={(event) => setInstruction(event.target.value)}
                  placeholder="Follow up with the client about the invoice"
                  rows={3}
                  value={instruction}
                />
              </label>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <p className="text-[10px] leading-relaxed text-slate-600">
                  Write draft keeps the review step. Nexus sends drafts and sends now.
                </p>
                <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
                  <button
                    className="w-full rounded-lg border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-300 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50 sm:w-auto"
                    disabled={writing || sendingAuto || !instruction.trim()}
                    type="submit"
                  >
                    {writing ? 'Writing draft…' : 'Write draft'}
                  </button>
                  <button
                    className="w-full rounded-lg border border-teal/25 bg-teal/10 px-4 py-2.5 text-xs font-medium text-slate-100 transition hover:bg-teal/15 disabled:opacity-50 sm:w-auto"
                    disabled={writing || sendingAuto || !instruction.trim()}
                    onClick={() => void handleNexusSends()}
                    type="button"
                  >
                    {sendingAuto ? 'Nexus is sending…' : 'Nexus sends'}
                  </button>
                </div>
              </div>
              {writeError && (
                <p
                  className="rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                  role="alert"
                >
                  {writeError}
                </p>
              )}
            </form>
          </article>

          {!selected ? (
            <article className="rounded-2xl border border-dashed border-line px-5 py-8 text-center">
              <h2 className="text-sm font-medium text-slate-300">Your draft opens here</h2>
              <p className="mx-auto mt-1 max-w-md text-[11px] leading-relaxed text-slate-500">
                Write an instruction above or choose a draft from the list. You can edit
                To, Subject and Body, ask Nexus for changes, copy the draft out, or use
                Send for real when you want to approve this exact version yourself.
              </p>
            </article>
          ) : (
            <article
              aria-labelledby="email-editor-title"
              className="rounded-2xl border border-line bg-card p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-3">
                <div>
                  <h2
                    className="text-sm font-medium text-slate-200"
                    id="email-editor-title"
                  >
                    {selected.status === 'sent'
                      ? 'Sent email'
                      : selected.status === 'failed'
                        ? 'Failed email'
                        : 'Edit draft'}
                  </h2>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                    {selected.status === 'sent'
                      ? 'This email was sent. Sent mail cannot be changed.'
                      : selected.status === 'failed'
                        ? 'The last send failed. Edit the draft and click Send for real to try again.'
                        : 'Review every field. Edits stay drafts until you send them.'}
                  </p>
                </div>
                <div className="flex flex-col items-start gap-1 sm:items-end">
                  <EmailStatusBadge status={selected.status} />
                  <time
                    className="text-[10px] text-slate-600"
                    dateTime={selected.sent_at ?? selected.updated_at}
                  >
                    {selected.status === 'sent' && selected.sent_at
                      ? `Sent ${timeLabel(selected.sent_at)}`
                      : `Updated ${timeLabel(selected.updated_at)}`}
                  </time>
                </div>
              </div>

              <div className="mt-4 space-y-3">
                <label className="block" htmlFor="email-to">
                  <span className="text-[11px] font-medium text-slate-400">To</span>
                  <input
                    className={fieldClass}
                    disabled={readOnly || busyAction !== null}
                    id="email-to"
                    maxLength={500}
                    onChange={(event) => {
                      setTo(event.target.value)
                      setEditorNotice(null)
                    }}
                    placeholder="client@example.com"
                    type="text"
                    value={to}
                  />
                  {!readOnly && !to.trim() && (
                    <span className="mt-1.5 block text-[10px] leading-relaxed text-slate-500">
                      No email address is set for this draft. If this is a
                      Researcher lead with no public email, open Researcher on the
                      Business page and use its contact form, phone or social page.
                      You can copy this message there.
                    </span>
                  )}
                </label>
                <label className="block" htmlFor="email-subject">
                  <span className="text-[11px] font-medium text-slate-400">Subject</span>
                  <input
                    className={fieldClass}
                    disabled={readOnly || busyAction !== null}
                    id="email-subject"
                    maxLength={300}
                    onChange={(event) => {
                      setSubject(event.target.value)
                      setEditorNotice(null)
                    }}
                    placeholder="Invoice follow-up"
                    type="text"
                    value={subject}
                  />
                </label>
                <label className="block" htmlFor="email-body">
                  <span className="text-[11px] font-medium text-slate-400">Body</span>
                  <textarea
                    className={`${fieldClass} min-h-[190px] resize-y leading-relaxed`}
                    disabled={readOnly || busyAction !== null}
                    id="email-body"
                    maxLength={20000}
                    onChange={(event) => {
                      setBody(event.target.value)
                      setEditorNotice(null)
                    }}
                    placeholder="Write the email body"
                    value={body}
                  />
                </label>
              </div>

              {selected.status === 'failed' && selected.error && !editorError && (
                <p
                  className="mt-3 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                  role="alert"
                >
                  Last attempt failed: {selected.error}
                </p>
              )}

              {(selected.provider_message_id ||
                selected.thread_id ||
                selected.status === 'sent') && (
                <dl
                  aria-label="Delivery log"
                  className="mt-3 grid gap-2 rounded-xl border border-line bg-ink/35 px-3.5 py-3 text-[11px] sm:grid-cols-2"
                >
                  <div>
                    <dt className="text-slate-500">Provider</dt>
                    <dd className="mt-0.5 text-slate-200">
                      {selected.provider || 'resend'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Provider message ID</dt>
                    <dd className="mt-0.5 break-all text-slate-200">
                      {selected.provider_message_id || 'Not returned'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Thread ID</dt>
                    <dd className="mt-0.5 break-all text-slate-200">
                      {selected.thread_id || 'Not returned'}
                    </dd>
                  </div>
                  {selected.in_reply_to && (
                    <div>
                      <dt className="text-slate-500">Reply to message</dt>
                      <dd className="mt-0.5 break-all text-slate-200">
                        {selected.in_reply_to}
                      </dd>
                    </div>
                  )}
                </dl>
              )}

              {editable && (
                <>
                  <div className="mt-4 rounded-xl border border-line bg-ink/35 p-3">
                    <label
                      className="text-[11px] font-medium text-slate-400"
                      htmlFor="email-change"
                    >
                      Tell Nexus what to change
                    </label>
                    <div className="mt-2 flex flex-col gap-2">
                      <input
                        className="w-full rounded-lg border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40 disabled:opacity-60"
                        disabled={busy}
                        id="email-change"
                        maxLength={1000}
                        onChange={(event) => setChange(event.target.value)}
                        placeholder="Shorter, less formal, mention the deadline Friday"
                        type="text"
                        value={change}
                      />
                      <div className="flex flex-col gap-2 sm:flex-row">
                        <button
                          className="w-full rounded-lg border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-300 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50 sm:w-auto"
                          disabled={busy || !change.trim()}
                          onClick={() => void handleRevise()}
                          type="button"
                        >
                          {busyAction === 'revise' ? 'Updating…' : 'Update draft'}
                        </button>
                        <button
                          className={quietButton}
                          disabled={busy}
                          onClick={() => void handleRegenerate()}
                          type="button"
                        >
                          {busyAction === 'regenerate' ? 'Regenerating…' : 'Regenerate'}
                        </button>
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 border-t border-line pt-4">
                    <p
                      className="text-[11px] leading-relaxed text-slate-500"
                      id="email-send-help"
                    >
                      Send for real sends this exact draft now through {senderName}. It
                      cannot be undone. Nexus can also send and reply automatically from
                      the shared mailbox.
                    </p>
                    <div className="mt-3 flex w-full flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
                      <button
                        className={`${quietButton} whitespace-nowrap`}
                        onClick={() => void copyDraft()}
                        type="button"
                      >
                        Copy draft
                      </button>
                      <button
                        className={`${quietButton} whitespace-nowrap`}
                        disabled={busy || !dirty}
                        onClick={() => void handleSaveDraft()}
                        type="button"
                      >
                        {saving ? 'Saving…' : 'Save draft'}
                      </button>
                      <button
                        className="w-full whitespace-nowrap rounded-lg border border-line px-3.5 py-2.5 text-xs font-medium text-slate-400 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50 sm:w-auto"
                        disabled={busyAction === 'send'}
                        onClick={() => {
                          setSelected(null)
                          setEditorError(null)
                          setEditorNotice(null)
                        }}
                        type="button"
                      >
                        Cancel
                      </button>
                      <button
                        aria-describedby={
                          configured
                            ? 'email-send-help'
                            : 'email-send-help email-send-blocked'
                        }
                        className="w-full whitespace-nowrap rounded-lg border border-teal/25 bg-teal/10 px-4 py-2.5 text-xs font-medium text-slate-100 transition hover:bg-teal/15 disabled:opacity-50 sm:ml-auto sm:w-auto"
                        disabled={!configured || busy}
                        onClick={() => void handleSend()}
                        type="button"
                      >
                        {busyAction === 'send' ? 'Sending…' : 'Send for real'}
                      </button>
                    </div>
                    {!configured && (
                      <p
                        className="mt-3 rounded-xl border border-line bg-ink/35 px-3 py-2 text-[11px] leading-relaxed text-slate-400"
                        id="email-send-blocked"
                      >
                        Sending is off because no sending account is set up yet. Ask the
                        owner to set AGENTMAIL_API_KEY, or use legacy Resend/SMTP settings.
                        Your draft and edits still work, and you can copy the draft out.{' '}
                        <a
                          className="text-slate-200 underline decoration-white/25 underline-offset-2 transition hover:decoration-white/50"
                          href="#email-settings"
                          onClick={focusSettings}
                        >
                          Open sending settings
                        </a>
                      </p>
                    )}
                    {dirty && !saving && (
                      <p className="mt-2 text-[10px] text-slate-600">Unsaved changes</p>
                    )}
                  </div>
                </>
              )}

              {readOnly && (
                <div className="mt-4 flex flex-col gap-2 border-t border-line pt-4 sm:flex-row sm:items-center">
                  <button
                    className={quietButton}
                    onClick={() => void copyDraft()}
                    type="button"
                  >
                    Copy draft
                  </button>
                  <button
                    className={quietButton}
                    onClick={() => {
                      setSelected(null)
                      setEditorError(null)
                      setEditorNotice(null)
                    }}
                    type="button"
                  >
                    Close
                  </button>
                </div>
              )}

              {editorError && (
                <p
                  className="mt-3 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
                  role="alert"
                >
                  {editorError}
                </p>
              )}
              {editorNotice && (
                <p className="mt-3 text-[11px] leading-relaxed text-slate-400" role="status">
                  {editorNotice}
                </p>
              )}
            </article>
          )}
        </div>

        <div className="min-w-0 space-y-5">
          <article
            aria-labelledby="email-list-title"
            className="rounded-2xl border border-line bg-card p-5"
          >
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-sm font-medium text-slate-200" id="email-list-title">
                Your emails
              </h2>
              <span className="rounded-md border border-line bg-ink/50 px-2 py-0.5 text-[10px] text-slate-500">
                {emails.length}
              </span>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
              Drafts, sent mail, Nexus automatic sends and failed attempts. Nothing is
              deleted automatically.
            </p>
            {listLoading ? (
              <p className="mt-4 text-[11px] text-slate-500">Loading your emails…</p>
            ) : emails.length === 0 ? (
              <p className="mt-4 rounded-xl border border-dashed border-line px-4 py-6 text-center text-[11px] leading-relaxed text-slate-500">
                No emails yet. Write an instruction above to make your first draft.
              </p>
            ) : (
              <ul className="mt-3 divide-y divide-line/70">
                {emails.map((item) => (
                  <li key={item.id}>
                    <button
                      aria-pressed={selected?.id === item.id}
                      className={`-mx-2 flex w-[calc(100%+16px)] flex-col gap-1 rounded-lg px-2 py-3 text-left transition ${
                        selected?.id === item.id
                          ? 'bg-white/[0.035] text-slate-100'
                          : 'text-slate-300 hover:bg-white/[0.02] hover:text-slate-100'
                      }`}
                      onClick={() => void selectEmail(item)}
                      type="button"
                    >
                      <span className="flex items-start justify-between gap-2">
                        <span className="min-w-0 truncate text-xs font-medium">
                          {item.subject || '(No subject)'}
                        </span>
                        <EmailStatusBadge status={item.status} />
                      </span>
                      <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                        <span className="min-w-0 truncate">
                          {item.to
                            ? `To: ${item.to}`
                            : 'No email address — use contact options in Researcher'}
                        </span>
                        {item.auto_sent && (
                          <span className="rounded-full border border-teal/20 bg-teal/[0.07] px-2 py-0.5 text-[10px] text-teal-100">
                            Nexus sent
                          </span>
                        )}
                        {item.company_name && (
                          <span className="rounded-full border border-line bg-ink/50 px-2 py-0.5 text-[10px] text-slate-400">
                            {item.company_name}
                          </span>
                        )}
                      </span>
                      <time
                        className="text-[10px] text-slate-600"
                        dateTime={
                          item.status === 'sent' && item.sent_at
                            ? item.sent_at
                            : item.updated_at
                        }
                      >
                        {timeLabel(
                          item.status === 'sent' && item.sent_at
                            ? item.sent_at
                            : item.updated_at,
                        )}
                      </time>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </article>

          <EmailSettingsPanel
            loading={settingsLoading}
            onRemoved={() => void handleSettingsRemoved()}
            onSaved={setSettings}
            settings={settings}
          />
        </div>
      </div>
    </section>
  )
}

export default EmailPage
