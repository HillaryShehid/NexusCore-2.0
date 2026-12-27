import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  getPhoneBotStatus,
  linkPhoneNumber,
  listPlugins,
  setPluginEnabled,
  unlinkPhoneNumber,
  type PhoneBotStatus,
  type PluginInfo,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { pluginsPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function PluginsPage() {
  const [plugins, setPlugins] = useState<PluginInfo[]>([])
  const [phone, setPhone] = useState<PhoneBotStatus | null>(null)
  const [phoneInput, setPhoneInput] = useState('')
  const [loading, setLoading] = useState(true)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [phoneBusy, setPhoneBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [listed, phoneStatus] = await Promise.all([
        listPlugins(),
        getPhoneBotStatus().catch(() => null),
      ])
      setPlugins(listed.items ?? [])
      setPhone(phoneStatus)
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not load plugins.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function toggle(plugin: PluginInfo) {
    if (plugin.core) return
    setBusyId(plugin.id)
    setError(null)
    setNotice(null)
    try {
      const next = await setPluginEnabled(plugin.id, !plugin.enabled)
      setPlugins((current) =>
        current.map((item) => (item.id === next.id ? next : item)),
      )
      setNotice(`${next.label} is now ${next.enabled ? 'on' : 'off'}.`)
      if (next.id === 'phone_bot') {
        setPhone(await getPhoneBotStatus().catch(() => phone))
      }
    } catch (cause) {
      setError(message(cause, 'Could not change that plugin.'))
    } finally {
      setBusyId(null)
    }
  }

  async function submitPhone(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPhoneBusy(true)
    setError(null)
    setNotice(null)
    try {
      const next = await linkPhoneNumber(phoneInput.trim())
      setPhone(next)
      setPhoneInput('')
      setNotice(`Linked ${next.linked_number} to this account.`)
    } catch (cause) {
      setError(message(cause, 'Could not link that phone number.'))
    } finally {
      setPhoneBusy(false)
    }
  }

  async function removePhone() {
    setPhoneBusy(true)
    setError(null)
    try {
      setPhone(await unlinkPhoneNumber())
      setNotice('Phone number unlinked.')
    } catch (cause) {
      setError(message(cause, 'Could not unlink that phone number.'))
    } finally {
      setPhoneBusy(false)
    }
  }

  return (
    <section aria-labelledby="plugins-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={pluginsPage} />
        <p className="eyebrow">Tools</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="plugins-title">
            Plugins
          </h1>
          <span className="status-pill">Real skills on and off</span>
        </div>
        <p className="section-lede">
          Every switch below maps to a real Nexus feature that already exists. Turning a
          plugin off blocks its real API surface. Nexus is cloud only: it cannot see or
          control a phone screen, and the phone bot replies by SMS only when Twilio is
          connected on the server.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {notice && <p className="form-note mb-3">{notice}</p>}
      {loading && <p className="empty-state">Loading plugins…</p>}

      <div className="grid gap-3 md:grid-cols-2">
        {plugins.map((plugin) => (
          <article
            className="rounded-3xl border border-white/10 bg-white/[0.02] p-4"
            key={plugin.id}
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-sm font-semibold text-slate-100">{plugin.label}</h2>
                  {plugin.core && (
                    <span className="rounded-full border border-violet-400/30 bg-violet-400/10 px-2 py-0.5 text-[10px] text-violet-200">
                      Core · always on
                    </span>
                  )}
                  <span
                    className={
                      plugin.status.ready
                        ? 'rounded-full border border-teal/35 bg-teal/10 px-2 py-0.5 text-[10px] text-teal-200'
                        : 'rounded-full border border-amber-400/35 bg-amber-400/10 px-2 py-0.5 text-[10px] text-amber-200'
                    }
                  >
                    {plugin.status.ready ? 'Ready' : 'Needs setup'}
                  </span>
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                  {plugin.description}
                </p>
              </div>
              <button
                aria-pressed={plugin.enabled}
                className={
                  plugin.enabled
                    ? 'shrink-0 rounded-full border border-teal/45 bg-teal/15 px-3 py-1.5 text-[11px] font-semibold text-teal-100 shadow-[0_0_16px_rgba(45,212,191,0.16)] disabled:opacity-50'
                    : 'shrink-0 rounded-full border border-line bg-white/[0.02] px-3 py-1.5 text-[11px] font-semibold text-slate-400 disabled:opacity-50'
                }
                disabled={plugin.core || busyId === plugin.id}
                onClick={() => void toggle(plugin)}
                type="button"
              >
                {plugin.core ? 'Always on' : plugin.enabled ? 'On' : 'Off'}
              </button>
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {plugin.abilities.map((ability) => (
                <span
                  className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[10px] text-slate-400"
                  key={ability}
                >
                  {ability}
                </span>
              ))}
            </div>
            <p className="mt-2 text-[11px] text-slate-500">{plugin.status.detail}</p>
            {!plugin.status.ready && plugin.status.missing.length > 0 && (
              <p className="mt-1 text-[11px] text-amber-200/85">
                Missing on server: {plugin.status.missing.join(', ')}
              </p>
            )}
            <div className="mt-2">
              <Link
                className="text-[11px] font-semibold text-teal-300 hover:text-teal-200"
                to={plugin.surface}
              >
                Open surface →
              </Link>
            </div>
          </article>
        ))}
      </div>

      {phone && (
        <section
          aria-labelledby="phone-bot-title"
          className="panel mt-5 rounded-3xl border border-teal/20"
        >
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="phone-bot-title">
                Phone bot (SMS)
              </h2>
              <p className="mt-1 text-xs text-slate-400">{phone.limits}</p>
            </div>
            <span
              className={
                phone.sms.connected
                  ? 'rounded-full border border-teal/35 bg-teal/10 px-2.5 py-1 text-[11px] text-teal-200'
                  : 'rounded-full border border-amber-400/35 bg-amber-400/10 px-2.5 py-1 text-[11px] text-amber-200'
              }
            >
              {phone.sms.connected ? 'Twilio SMS connected' : 'Twilio SMS not connected'}
            </span>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div>
              <p className="text-xs font-semibold text-slate-200">Your linked phone</p>
              {phone.linked_number ? (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <span className="rounded-full border border-teal/25 bg-teal/[0.06] px-3 py-1.5 text-xs text-teal-100">
                    {phone.linked_number}
                  </span>
                  <button
                    className="button button-quiet"
                    disabled={phoneBusy}
                    onClick={() => void removePhone()}
                    type="button"
                  >
                    Unlink
                  </button>
                </div>
              ) : (
                <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={submitPhone}>
                  <label className="field min-w-[220px] flex-1" htmlFor="phone-bot-number">
                    <span>Phone number with country code</span>
                    <input
                      id="phone-bot-number"
                      maxLength={40}
                      onChange={(event) => setPhoneInput(event.target.value)}
                      placeholder="+1 416 555 0123"
                      value={phoneInput}
                    />
                  </label>
                  <button className="button button-primary" disabled={phoneBusy} type="submit">
                    {phoneBusy ? 'Linking…' : 'Link number'}
                  </button>
                </form>
              )}
              <p className="mt-2 text-[11px] text-slate-500">
                Only texts from this linked number get a reply. The phone bot plugin is{' '}
                {phone.plugin_enabled ? 'on' : 'off'}.
              </p>
            </div>
            <div>
              <p className="text-xs font-semibold text-slate-200">Twilio webhook URL</p>
              <code className="mt-2 block break-all rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-[11px] text-slate-300">
                {phone.webhook_url}
              </code>
              <p className="mt-2 text-[11px] text-slate-500">{phone.sms.message}</p>
              {!phone.sms.connected && phone.sms.missing.length > 0 && (
                <p className="mt-1 text-[11px] text-amber-200/85">
                  Add these server variables to turn on real SMS:{' '}
                  {phone.sms.missing.join(', ')}. Then point the Twilio number’s incoming
                  message webhook at the URL above.
                </p>
              )}
              <p className="mt-2 text-[11px] text-slate-500">
                Replies use the same stored memory as chat. Each phone conversation is
                saved as a real Nexus chat named “Phone bot”. Nexus does not control your
                phone and does not fake an on-screen agent.
              </p>
            </div>
          </div>
        </section>
      )}
    </section>
  )
}

export default PluginsPage
