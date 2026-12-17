import { useLayoutEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  deleteEmailSettings,
  saveEmailSettings,
  testEmailSmtpConnection,
  type EmailAccountSettings,
  type EmailProvider,
} from '../lib/api'
import BrandMark from './BrandMark'
import Icon from './Icon'

type Props = {
  settings: EmailAccountSettings | null
  loading: boolean
  onSaved: (settings: EmailAccountSettings) => void
  onRemoved: () => void
}

const inputClass =
  'mt-1.5 w-full rounded-lg border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40'

const secondaryButton =
  'w-full rounded-lg border border-line px-3 py-2.5 text-xs text-slate-400 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50 sm:w-auto'

const GMAIL_HELP =
  'For Gmail use smtp.gmail.com, port 465, your full Gmail address as username, and a 16-character Google app password — not your normal password.'

/** The small sending account panel. Secrets are encrypted and only shown masked. */
export default function EmailSettingsPanel({
  settings,
  loading,
  onSaved,
  onRemoved,
}: Props) {
  const [provider, setProvider] = useState<EmailProvider>(settings?.provider ?? 'resend')
  const [apiKey, setApiKey] = useState('')
  const [host, setHost] = useState(settings?.provider === 'smtp' ? settings.host : '')
  const [port, setPort] = useState(
    String(settings?.provider === 'smtp' ? settings.port : 465),
  )
  const [username, setUsername] = useState(
    settings?.provider === 'smtp' ? settings.username : '',
  )
  const [password, setPassword] = useState('')
  const [tls, setTls] = useState(settings?.provider === 'smtp' ? settings.tls : true)
  const [fromEmail, setFromEmail] = useState(settings?.from_email ?? '')
  const [fromName, setFromName] = useState(settings?.from_name ?? '')
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(
    null,
  )
  const shared = Boolean(settings?.shared) || settings?.provider === 'agentmail'
  // The legacy form edits one per-user Resend/SMTP row. When the shared
  // AgentMail mailbox is active, an old row is shown read-only for migration.
  const legacy = settings?.legacy ?? null
  const configured = shared
    ? Boolean(settings?.legacy_configured)
    : Boolean(settings?.configured)
  const savedProvider = shared
    ? legacy?.provider === 'smtp'
      ? 'smtp'
      : 'resend'
    : settings?.provider === 'smtp'
      ? 'smtp'
      : 'resend'

  useLayoutEffect(() => {
    const nextProvider = settings?.provider === 'smtp' ? 'smtp' : 'resend'
    setProvider(nextProvider)
    setFromEmail(shared ? '' : (settings?.from_email ?? ''))
    setFromName(shared ? '' : (settings?.from_name ?? ''))
    if (nextProvider === 'smtp' && !shared) {
      setHost(settings?.host ?? '')
      setPort(String(settings?.port ?? 465))
      setUsername(settings?.username ?? '')
      setTls(settings?.tls ?? true)
    }
    setTestResult(null)
  }, [settings, shared])

  const savedSmtp =
    !shared && settings?.provider === 'smtp' && Boolean(settings?.password_set)
  const sameSmtpLogin =
    savedSmtp &&
    host.trim().toLowerCase() === settings?.host &&
    username.trim() === settings?.username
  const canReusePassword = Boolean(sameSmtpLogin)
  const portNumber = Number(port.trim())
  const portValid = Number.isInteger(portNumber) && portNumber >= 1 && portNumber <= 65535
  const smtpCredentialsReady =
    Boolean(host.trim()) &&
    portValid &&
    Boolean(username.trim()) &&
    (Boolean(password.trim()) || canReusePassword)
  const canSave =
    provider === 'resend'
      ? Boolean(fromEmail.trim()) &&
        (Boolean(apiKey.trim()) || (configured && savedProvider === 'resend'))
      : Boolean(fromEmail.trim()) && smtpCredentialsReady

  function resetTest() {
    setTestResult(null)
    setError(null)
    setNotice(null)
  }

  function selectProvider(next: EmailProvider) {
    setProvider(next)
    resetTest()
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || testing) return
    if (provider === 'smtp' && !smtpCredentialsReady) {
      setError(
        !portValid
          ? 'Enter a port between 1 and 65535.'
          : !password.trim() && !canReusePassword
            ? 'Paste the SMTP password or app password.'
            : 'Fill in the SMTP host, port and username.',
      )
      return
    }
    setSaving(true)
    setError(null)
    setNotice(null)
    setTestResult(null)
    try {
      if (provider === 'smtp') {
        const saved = await saveEmailSettings({
          provider: 'smtp',
          host: host.trim(),
          port: portNumber,
          username: username.trim(),
          password: password.trim() ? password.trim() : null,
          tls,
          from_email: fromEmail.trim(),
          from_name: fromName.trim(),
        })
        setPassword('')
        onSaved(saved)
      } else {
        const saved = await saveEmailSettings({
          provider: 'resend',
          api_key: apiKey.trim() ? apiKey.trim() : null,
          from_email: fromEmail.trim(),
          from_name: fromName.trim(),
        })
        setApiKey('')
        onSaved(saved)
      }
      setNotice('Sending account saved.')
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'The sending account could not be saved.',
      )
    } finally {
      setSaving(false)
    }
  }

  async function testConnection() {
    if (testing || saving || removing || provider !== 'smtp') return
    if (!portValid) {
      setTestResult({ ok: false, message: 'Enter a port between 1 and 65535.' })
      return
    }
    if (
      !host.trim() ||
      !username.trim() ||
      (!password.trim() && !canReusePassword)
    ) {
      setTestResult({
        ok: false,
        message: 'Fill in the SMTP host, port, username and password before testing.',
      })
      return
    }
    setTesting(true)
    setError(null)
    setNotice(null)
    setTestResult(null)
    try {
      const result = await testEmailSmtpConnection({
        host: host.trim(),
        port: portNumber,
        username: username.trim(),
        password: password.trim() ? password.trim() : null,
        tls,
      })
      setTestResult({ ok: true, message: result.message })
    } catch (cause) {
      setTestResult({
        ok: false,
        message:
          cause instanceof ApiError
            ? cause.message
            : 'Could not test the SMTP connection.',
      })
    } finally {
      setTesting(false)
    }
  }

  async function remove() {
    if (removing) return
    setRemoving(true)
    setError(null)
    setNotice(null)
    setTestResult(null)
    try {
      await deleteEmailSettings()
      setApiKey('')
      setPassword('')
      setHost('')
      setPort('465')
      setUsername('')
      setTls(true)
      setFromEmail('')
      setFromName('')
      setProvider('resend')
      onRemoved()
      setNotice('Sending account removed. Drafts still work.')
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'The sending account could not be removed.',
      )
    } finally {
      setRemoving(false)
    }
  }

  return (
    <article
      aria-labelledby="email-settings-title"
      className="scroll-mt-24 rounded-2xl border border-line bg-card p-5"
      id="email-settings"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-medium text-slate-200" id="email-settings-title">
            Sending account
          </h2>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
            {shared
              ? 'The shared AgentMail mailbox is active for sending and receiving. Old per-user Resend or SMTP details stay readable below for migration, and are not required.'
              : 'Send with Resend or your own SMTP server. Credentials are encrypted with the same server secret as your provider keys and are never shown in full again.'}
          </p>
        </div>
        <span className="inline-flex shrink-0 items-center gap-1.5 pt-0.5 text-[10px] text-slate-500">
          <span
            aria-hidden="true"
            className={`h-1.5 w-1.5 rounded-full ${shared || configured ? 'bg-teal' : 'bg-slate-600'}`}
          />
          {shared
            ? 'AgentMail shared'
            : configured
              ? settings?.provider === 'smtp'
                ? 'SMTP ready'
                : 'Resend ready'
              : 'Not set up'}
        </span>
      </div>

      {loading ? (
        <p className="mt-4 text-[11px] text-slate-500">Reading the sending account…</p>
      ) : shared ? (
        <div className="mt-4 space-y-3" data-testid="legacy-email-settings">
          {configured ? (
            <>
              <dl className="grid gap-2 rounded-xl border border-line bg-ink/35 px-3.5 py-3 text-[11px] sm:grid-cols-2">
                <div>
                  <dt className="text-slate-500">Old sending method</dt>
                  <dd className="mt-0.5 text-slate-200">
                    {savedProvider === 'smtp' ? 'SMTP' : 'Resend'}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Old from address</dt>
                  <dd className="mt-0.5 break-words text-slate-200">
                    {legacy?.from_name
                      ? `${legacy.from_name} <${legacy.from_email}>`
                      : legacy?.from_email || 'Saved'}
                  </dd>
                </div>
                {legacy?.masked_key && (
                  <div>
                    <dt className="text-slate-500">Old saved key</dt>
                    <dd className="mt-0.5 text-slate-300">{legacy.masked_key}</dd>
                  </div>
                )}
                {legacy?.updated_at && (
                  <div>
                    <dt className="text-slate-500">Saved</dt>
                    <dd className="mt-0.5 text-slate-300">{legacy.updated_at}</dd>
                  </div>
                )}
              </dl>
              <p className="text-[11px] leading-relaxed text-slate-500">
                This old per-user account is read-only. Shared AgentMail handles
                all sending and receiving now, so it is not required and cannot be
                changed or removed here.
              </p>
            </>
          ) : (
            <p className="rounded-xl border border-line bg-ink/35 px-3.5 py-3 text-[11px] leading-relaxed text-slate-500">
              No old per-user sending account is saved. Shared AgentMail handles
              all sending and receiving for every Nexus account.
            </p>
          )}
        </div>
      ) : (
        <form className="mt-4 space-y-3" onSubmit={submit}>
          <div>
            <span
              className="text-[11px] font-medium text-slate-400"
              id="email-provider-label"
            >
              Sending method
            </span>
            <div
              aria-labelledby="email-provider-label"
              className="mt-1.5 grid grid-cols-2 gap-1 rounded-xl border border-line bg-ink/50 p-1"
              role="group"
            >
              <button
                aria-pressed={provider === 'resend'}
                className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
                  provider === 'resend'
                    ? 'bg-white/[0.06] text-slate-100'
                    : 'text-slate-500 hover:text-slate-300'
                }`}
                onClick={() => selectProvider('resend')}
                type="button"
              >
                <BrandMark name="Resend" slug="resend" size={16} />
                Resend
              </button>
              <button
                aria-pressed={provider === 'smtp'}
                className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
                  provider === 'smtp'
                    ? 'bg-white/[0.06] text-slate-100'
                    : 'text-slate-500 hover:text-slate-300'
                }`}
                onClick={() => selectProvider('smtp')}
                type="button"
              >
                <Icon className="text-slate-500" name="server" size={16} />
                SMTP
              </button>
            </div>
            {configured && savedProvider !== provider && (
              <p className="mt-1.5 text-[10px] leading-relaxed text-slate-500">
                {savedProvider === 'smtp' ? 'SMTP' : 'Resend'} is the saved legacy
                sending account. Saving this option will replace it.
              </p>
            )}
          </div>

          {provider === 'resend' ? (
            <>
              <label className="block" htmlFor="email-resend-key">
                <span className="text-[11px] font-medium text-slate-400">
                  Resend API key
                </span>
                <input
                  autoComplete="off"
                  className={inputClass}
                  id="email-resend-key"
                  onChange={(event) => {
                    setApiKey(event.target.value)
                    resetTest()
                  }}
                  placeholder={
                    configured && savedProvider === 'resend'
                      ? 'Leave blank to keep the saved key'
                      : 're_… from Resend'
                  }
                  type="password"
                  value={apiKey}
                />
              </label>
              <p className="text-[10px] leading-relaxed text-slate-500">
                {configured && savedProvider === 'resend'
                  ? `Saved key: ${settings?.masked_key}. Paste a new key only to replace it.`
                  : 'Find this in Resend under API Keys. Resend sends from a verified From address or domain.'}
              </p>
            </>
          ) : (
            <>
              <div className="grid grid-cols-[minmax(0,1fr)_92px] gap-2">
                <label className="block" htmlFor="email-smtp-host">
                  <span className="text-[11px] font-medium text-slate-400">Host</span>
                  <input
                    autoComplete="off"
                    className={inputClass}
                    id="email-smtp-host"
                    maxLength={255}
                    onChange={(event) => {
                      setHost(event.target.value)
                      resetTest()
                    }}
                    placeholder="smtp.example.com"
                    type="text"
                    value={host}
                  />
                </label>
                <label className="block" htmlFor="email-smtp-port">
                  <span className="text-[11px] font-medium text-slate-400">Port</span>
                  <input
                    className={inputClass}
                    id="email-smtp-port"
                    inputMode="numeric"
                    max={65535}
                    min={1}
                    onChange={(event) => {
                      setPort(event.target.value)
                      resetTest()
                    }}
                    type="number"
                    value={port}
                  />
                </label>
              </div>

              <label className="block" htmlFor="email-smtp-username">
                <span className="text-[11px] font-medium text-slate-400">Username</span>
                <input
                  autoComplete="username"
                  className={inputClass}
                  id="email-smtp-username"
                  maxLength={320}
                  onChange={(event) => {
                    setUsername(event.target.value)
                    resetTest()
                  }}
                  placeholder="you@example.com"
                  type="text"
                  value={username}
                />
              </label>

              <label className="block" htmlFor="email-smtp-password">
                <span className="text-[11px] font-medium text-slate-400">Password</span>
                <input
                  autoComplete="new-password"
                  className={inputClass}
                  id="email-smtp-password"
                  maxLength={4096}
                  onChange={(event) => {
                    setPassword(event.target.value)
                    resetTest()
                  }}
                  placeholder={
                    canReusePassword
                      ? 'Leave blank to keep the saved password'
                      : 'SMTP password or app password'
                  }
                  type="password"
                  value={password}
                />
              </label>
              <p className="text-[10px] leading-relaxed text-slate-500">
                {savedSmtp && settings?.password_set
                  ? canReusePassword
                    ? `Saved password: ${settings.masked_password}. Paste a new one only to replace it.`
                    : 'The saved password is hidden. Paste it again after changing the host or username.'
                  : 'The password is encrypted and never shown again.'}
              </p>

              <div className="flex items-start justify-between gap-3 rounded-xl border border-line bg-ink/35 px-3 py-2.5">
                <div>
                  <label
                    className="block cursor-pointer text-[11px] font-medium text-slate-400"
                    htmlFor="email-smtp-tls"
                  >
                    Use TLS
                  </label>
                  <p
                    className="mt-0.5 text-[10px] leading-relaxed text-slate-500"
                    id="email-smtp-tls-hint"
                  >
                    On: port 465 uses implicit TLS; port 587 uses STARTTLS. Turn it off
                    only if your mail server does not support TLS.
                  </p>
                </div>
                <input
                  aria-describedby="email-smtp-tls-hint"
                  checked={tls}
                  className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer accent-teal"
                  id="email-smtp-tls"
                  onChange={(event) => {
                    setTls(event.target.checked)
                    resetTest()
                  }}
                  type="checkbox"
                />
              </div>
            </>
          )}

          <label className="block" htmlFor="email-from-email">
            <span className="text-[11px] font-medium text-slate-400">From email</span>
            <input
              className={inputClass}
              id="email-from-email"
              maxLength={254}
              onChange={(event) => {
                setFromEmail(event.target.value)
                resetTest()
              }}
              placeholder={provider === 'smtp' ? 'you@example.com' : 'you@yourdomain.com'}
              type="email"
              value={fromEmail}
            />
          </label>

          <label className="block" htmlFor="email-from-name">
            <span className="text-[11px] font-medium text-slate-400">
              From name (optional)
            </span>
            <input
              className={inputClass}
              id="email-from-name"
              maxLength={80}
              onChange={(event) => {
                setFromName(event.target.value)
                resetTest()
              }}
              placeholder="Hilal"
              type="text"
              value={fromName}
            />
          </label>

          <div className="flex flex-col gap-2 pt-1 sm:flex-row sm:flex-wrap sm:items-center">
            {provider === 'smtp' && (
              <button
                className="w-full rounded-lg border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-200 transition hover:border-teal/25 disabled:opacity-50 sm:w-auto"
                disabled={saving || removing || testing || !smtpCredentialsReady}
                onClick={() => void testConnection()}
                type="button"
              >
                {testing ? 'Testing…' : 'Test connection'}
              </button>
            )}
            <button
              className="w-full rounded-lg border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-200 transition hover:border-teal/25 disabled:opacity-50 sm:w-auto"
              disabled={saving || removing || testing || !canSave}
              type="submit"
            >
              {saving ? 'Saving…' : 'Save sending account'}
            </button>
            {configured && (
              <button
                className={`${secondaryButton} hover:border-rose-400/30 hover:text-rose-200`}
                disabled={saving || removing || testing}
                onClick={() => void remove()}
                type="button"
              >
                {removing ? 'Removing…' : 'Remove sending account'}
              </button>
            )}
          </div>
          {testResult && (
            <p
              className={
                testResult.ok
                  ? 'text-[11px] leading-relaxed text-slate-300'
                  : 'rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200'
              }
              role={testResult.ok ? 'status' : 'alert'}
            >
              {testResult.message}
            </p>
          )}
          {notice && (
            <p className="text-[11px] leading-relaxed text-slate-400" role="status">
              {notice}
            </p>
          )}
          {error && (
            <p
              className="rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] leading-relaxed text-rose-200"
              role="alert"
            >
              {error}
            </p>
          )}
        </form>
      )}

      {provider === 'smtp' && (
        <p className="mt-4 flex items-start gap-2 border-t border-line pt-3 text-[10px] leading-relaxed text-slate-500">
          <BrandMark className="mt-0.5" name="Gmail" slug="gmail" size={16} />
          <span>{GMAIL_HELP}</span>
        </p>
      )}
    </article>
  )
}
