import { useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  deleteEmailSettings,
  saveEmailSettings,
  type EmailAccountSettings,
} from '../lib/api'

type Props = {
  settings: EmailAccountSettings | null
  loading: boolean
  onSaved: (settings: EmailAccountSettings) => void
  onRemoved: () => void
}

const inputClass =
  'mt-1.5 w-full rounded-lg border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40'

/** The small Resend account panel. Keys are encrypted and only shown masked. */
export default function EmailSettingsPanel({
  settings,
  loading,
  onSaved,
  onRemoved,
}: Props) {
  const [apiKey, setApiKey] = useState('')
  const [fromEmail, setFromEmail] = useState(settings?.from_email ?? '')
  const [fromName, setFromName] = useState(settings?.from_name ?? '')
  const [saving, setSaving] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const configured = Boolean(settings?.configured)

  useEffect(() => {
    setFromEmail(settings?.from_email ?? '')
    setFromName(settings?.from_name ?? '')
  }, [settings?.from_email, settings?.from_name])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const saved = await saveEmailSettings({
        api_key: apiKey.trim() ? apiKey.trim() : null,
        from_email: fromEmail.trim(),
        from_name: fromName.trim(),
      })
      setApiKey('')
      onSaved(saved)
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

  async function remove() {
    if (removing) return
    setRemoving(true)
    setError(null)
    setNotice(null)
    try {
      await deleteEmailSettings()
      setApiKey('')
      setFromEmail('')
      setFromName('')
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
            Sending uses Resend. The key is encrypted with the same server secret as your
            provider keys and is never shown in full again.
          </p>
        </div>
        <span className="inline-flex shrink-0 items-center gap-1.5 pt-0.5 text-[10px] text-slate-500">
          <span
            aria-hidden="true"
            className={`h-1.5 w-1.5 rounded-full ${configured ? 'bg-teal' : 'bg-slate-600'}`}
          />
          {configured ? 'Resend ready' : 'Not set up'}
        </span>
      </div>

      {loading ? (
        <p className="mt-4 text-[11px] text-slate-500">Reading the sending account…</p>
      ) : (
        <form className="mt-4 space-y-3" onSubmit={submit}>
          <label className="block" htmlFor="email-resend-key">
            <span className="text-[11px] font-medium text-slate-400">Resend API key</span>
            <input
              autoComplete="off"
              className={inputClass}
              id="email-resend-key"
              onChange={(event) => {
                setApiKey(event.target.value)
                setNotice(null)
              }}
              placeholder={
                configured ? 'Leave blank to keep the saved key' : 're_… from Resend'
              }
              type="password"
              value={apiKey}
            />
          </label>
          <p className="text-[10px] leading-relaxed text-slate-500">
            {configured
              ? `Saved key: ${settings?.masked_key}. Paste a new key only to replace it.`
              : 'Find this in Resend under API Keys. Resend sends from a verified From address or domain.'}
          </p>

          <label className="block" htmlFor="email-from-email">
            <span className="text-[11px] font-medium text-slate-400">From email</span>
            <input
              className={inputClass}
              id="email-from-email"
              maxLength={254}
              onChange={(event) => {
                setFromEmail(event.target.value)
                setNotice(null)
              }}
              placeholder="you@yourdomain.com"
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
                setNotice(null)
              }}
              placeholder="Hilal"
              type="text"
              value={fromName}
            />
          </label>

          <div className="flex flex-col gap-2 pt-1 sm:flex-row sm:items-center">
            <button
              className="w-full rounded-lg border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-200 transition hover:border-teal/25 disabled:opacity-50 sm:w-auto"
              disabled={saving || removing || !fromEmail.trim()}
              type="submit"
            >
              {saving ? 'Saving…' : 'Save sending account'}
            </button>
            {configured && (
              <button
                className="w-full rounded-lg border border-line px-3 py-2.5 text-xs text-slate-400 transition hover:border-rose-400/30 hover:text-rose-200 disabled:opacity-50 sm:w-auto"
                disabled={saving || removing}
                onClick={() => void remove()}
                type="button"
              >
                {removing ? 'Removing…' : 'Remove sending account'}
              </button>
            )}
          </div>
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
    </article>
  )
}
