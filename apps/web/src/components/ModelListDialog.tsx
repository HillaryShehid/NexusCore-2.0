import { useEffect, useRef } from 'react'
import type {
  RouterGrabberModels,
  RouterGrabState,
  RouterModelLists,
  RouterModelRow,
} from '../lib/api'
import { PROVIDER_KEY_PAGES } from '../lib/providerLinks'
import KeyPageLink from './KeyPageLink'

export type ModelListKind = 'keyless' | 'openrouter' | 'grab'

const TITLES: Record<ModelListKind, string> = {
  keyless: 'Keyless models',
  openrouter: 'Free OpenRouter models',
  grab: 'Key grabber',
}

type Props = {
  kind: ModelListKind
  data: RouterModelLists | null
  liveGrab: RouterGrabState | null
  loading: boolean
  error: string | null
  onClose: () => void
}

function countLabel(count: number): string {
  return `${count} model${count === 1 ? '' : 's'}`
}

function formatSynced(value: string | null): string | null {
  if (!value) {
    return null
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

function mergedGrab(
  data: RouterModelLists | null,
  liveGrab: RouterGrabState | null,
): RouterGrabberModels | null {
  if (!data) {
    return null
  }
  if (!liveGrab?.finished) {
    return data.grab
  }
  return {
    state: 'finished',
    watching_for: data.grab.watching_for,
    last_result: {
      finished: true,
      seconds: liveGrab.seconds,
      captured: liveGrab.captured,
      captured_keys:
        liveGrab.captured_keys ?? data.grab.last_result?.captured_keys ?? [],
      portals_opened: liveGrab.portals_opened ?? null,
      errors: liveGrab.errors,
    },
  }
}

function subtitleFor(
  kind: ModelListKind,
  data: RouterModelLists | null,
  grab: RouterGrabberModels | null,
  error: string | null,
): string {
  if (error) {
    return 'The list could not be read'
  }
  if (!data) {
    return 'Reading the saved lists…'
  }
  if (kind === 'keyless') {
    const state = data.keyless.state === 'ready' ? 'ready' : 'off'
    return `${data.keyless.provider_name} · ${state} · ${countLabel(data.keyless.models.length)}`
  }
  if (kind === 'openrouter') {
    if (!data.openrouter) {
      return 'No saved catalog yet'
    }
    const source =
      data.openrouter.source === 'live' ? 'found live' : 'from the saved catalog'
    const synced = formatSynced(data.openrouter.synced_at)
    return `${countLabel(data.openrouter.count)} · ${source}${synced ? ` · synced ${synced}` : ''}`
  }
  if (grab?.state === 'watching') {
    return 'Watching the clipboard now'
  }
  if (grab?.state === 'finished') {
    return 'The last run has finished'
  }
  return 'No run yet'
}

function ModelTable({ models, empty }: { models: RouterModelRow[]; empty: string }) {
  if (!models.length) {
    return (
      <p className="mt-3 rounded-xl border border-dashed border-line px-4 py-6 text-center text-xs leading-relaxed text-slate-500">
        {empty}
      </p>
    )
  }

  return (
    <div className="mt-3 overflow-hidden rounded-xl border border-line">
      <div className="max-h-[50vh] overflow-y-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="sticky top-0 bg-panel">
            <tr className="text-[9px] uppercase tracking-[0.14em] text-slate-600">
              <th className="px-3 py-2 font-medium" scope="col">
                Model ID
              </th>
              <th className="px-3 py-2 font-medium" scope="col">
                Provider
              </th>
              <th className="px-3 py-2 text-right font-medium" scope="col">
                Free
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line/70">
            {models.map((model) => (
              <tr className="align-top" key={`${model.provider}:${model.id}`}>
                <td className="px-3 py-2.5">
                  <span className="break-all font-mono text-[11px] text-slate-300">
                    {model.id}
                  </span>
                  {model.context_length ? (
                    <span className="mt-0.5 block text-[10px] text-slate-600">
                      {model.context_length.toLocaleString()} token context
                    </span>
                  ) : null}
                </td>
                <td className="px-3 py-2.5 text-slate-400">{model.provider_name}</td>
                <td className="px-3 py-2.5 text-right">
                  <span
                    className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] ${
                      model.free
                        ? 'border-teal/30 bg-teal/10 text-teal'
                        : 'border-amber-400/30 bg-amber-400/10 text-amber-300'
                    }`}
                  >
                    {model.free ? 'Free' : 'Paid'}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function ModelListDialog({
  kind,
  data,
  liveGrab,
  loading,
  error,
  onClose,
}: Props) {
  const panelRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const grab = mergedGrab(data, liveGrab)

  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    closeRef.current?.focus()

    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
        return
      }
      if (event.key !== 'Tab' || !panelRef.current) {
        return
      }
      const focusable = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      )
      if (!focusable.length) {
        event.preventDefault()
        panelRef.current.focus()
        return
      }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }

    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = previousOverflow
      previouslyFocused?.focus?.()
    }
  }, [onClose])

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
        aria-labelledby="model-list-title"
        aria-modal="true"
        className="w-full max-w-2xl rounded-2xl border border-line bg-panel shadow-2xl outline-none"
        ref={panelRef}
        role="dialog"
        tabIndex={-1}
      >
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
          <div>
            <h2 className="text-sm font-medium text-slate-100" id="model-list-title">
              {TITLES[kind]}
            </h2>
            <p className="mt-1 text-[11px] text-slate-500">
              {subtitleFor(kind, data, grab, error)}
            </p>
          </div>
          <button
            aria-label="Close model list"
            className="rounded-lg border border-line px-2.5 py-1.5 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-slate-200"
            onClick={onClose}
            ref={closeRef}
            type="button"
          >
            Close
          </button>
        </div>

        <div className="px-5 py-4">
          {loading && <p className="text-xs text-slate-500">Reading the model lists…</p>}
          {error && (
            <p className="rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] text-rose-200">
              {error}
            </p>
          )}

          {!loading && !error && data && kind === 'keyless' && (
            <>
              <p className="text-[11px] leading-relaxed text-slate-500">
                {data.keyless.models[0]?.note ??
                  'The keyless tier is off for this account. Nexus uses a key from the pool instead.'}
              </p>
              <p className="mt-3 rounded-xl border border-teal/20 bg-teal/[0.06] px-3 py-2 text-[11px] leading-relaxed text-slate-400">
                This tier needs no key. Nexus calls Pollinations without an account,
                so there is no key page to open.
              </p>
              <ModelTable
                empty="The keyless tier is off. Nexus uses a key from the pool instead."
                models={data.keyless.models}
              />
            </>
          )}

          {!loading && !error && data && kind === 'openrouter' && (
            <>
              <p className="text-[11px] leading-relaxed text-slate-500">
                These are the chat models in the saved catalog where prompt and completion
                cost nothing. Nexus uses this same list to route OpenRouter requests.
              </p>
              <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
                <span>Get your own free key:</span>
                <KeyPageLink href={PROVIDER_KEY_PAGES.openrouter.keyUrl}>
                  {PROVIDER_KEY_PAGES.openrouter.keyLabel}
                </KeyPageLink>
                {PROVIDER_KEY_PAGES.openrouter.signupUrl &&
                PROVIDER_KEY_PAGES.openrouter.signupLabel ? (
                  <KeyPageLink href={PROVIDER_KEY_PAGES.openrouter.signupUrl}>
                    {PROVIDER_KEY_PAGES.openrouter.signupLabel}
                  </KeyPageLink>
                ) : null}
              </p>
              {data.openrouter ? (
                <ModelTable
                  empty="The catalog is saved, but it has no OpenRouter model list yet. Nexus fills it from the public OpenRouter catalog when the backend starts."
                  models={data.openrouter.models}
                />
              ) : (
                <p className="mt-3 rounded-xl border border-dashed border-line px-4 py-6 text-center text-xs leading-relaxed text-slate-500">
                  No model catalog is saved on the backend yet. Nexus fills it from the
                  public OpenRouter catalog when the backend starts.
                </p>
              )}
            </>
          )}

          {!loading && !error && data && grab && kind === 'grab' && (
            <>
              <p className="text-[11px] leading-relaxed text-slate-500">
                The grabber opens these pages and accepts a copied key only after the
                provider checks it. It never saves a key before that check. Each page
                below opens in a new tab.
              </p>

              <h3 className="mt-4 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                Watching for
              </h3>
              {grab.watching_for.length ? (
                <ul className="mt-2 divide-y divide-line/70 rounded-xl border border-line">
                  {grab.watching_for.map((portal) => (
                    <li
                      className="flex flex-wrap items-start justify-between gap-2 px-3 py-2.5"
                      key={portal.provider}
                    >
                      <div className="min-w-0">
                        <p className="text-xs text-slate-300">{portal.name}</p>
                        <KeyPageLink
                          className="mt-0.5 block break-all font-mono text-[10px]"
                          href={portal.url}
                        >
                          {portal.url}
                        </KeyPageLink>
                      </div>
                      <span className="text-[10px] text-slate-500">
                        {portal.automatic
                          ? 'Copied key accepted'
                          : 'Open the page; add the key with the form'}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 rounded-xl border border-dashed border-line px-3 py-3 text-[11px] text-slate-500">
                  The grabber has no key pages saved.
                </p>
              )}

              <h3 className="mt-4 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                Last result
              </h3>
              {grab.last_result ? (
                <div className="mt-2 rounded-xl border border-line bg-ink/40 px-3 py-3 text-[11px] text-slate-300">
                  <p>
                    {grab.last_result.finished ? 'Finished' : 'Watching'} ·{' '}
                    {grab.last_result.seconds}s window · {grab.last_result.captured} key
                    {grab.last_result.captured === 1 ? '' : 's'} captured
                  </p>
                  {grab.last_result.portals_opened === false && (
                    <p className="mt-1 text-slate-500">
                      No browser opened on the backend machine. The clipboard watcher still
                      ran.
                    </p>
                  )}
                  {grab.last_result.captured_keys.length > 0 && (
                    <div className="mt-2">
                      <p className="text-[10px] uppercase tracking-[0.12em] text-slate-600">
                        Captured keys
                      </p>
                      <ul className="mt-1 divide-y divide-line/70 rounded-lg border border-line">
                        {grab.last_result.captured_keys.map((key) => (
                          <li
                            className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5"
                            key={`${key.provider}:${key.masked_key}`}
                          >
                            <span className="text-slate-400">{key.name}</span>
                            <span className="font-mono text-[10px] text-slate-500">
                              {key.masked_key}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {grab.last_result.errors.length > 0 && (
                    <ul className="mt-2 space-y-1 text-rose-200/90">
                      {grab.last_result.errors.map((item, index) => (
                        <li key={`${index}-${item}`}>{item}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : (
                <p className="mt-2 rounded-xl border border-dashed border-line px-3 py-3 text-[11px] text-slate-500">
                  No run yet. Use Auto-grab keys on this page to start one.
                </p>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
