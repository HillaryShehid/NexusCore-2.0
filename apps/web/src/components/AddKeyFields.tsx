import { useId, type RefObject } from 'react'
import type { RouterProvider } from '../lib/api'
import { PROVIDER_KEY_PAGES } from '../lib/providerLinks'
import BrandMark from './BrandMark'
import KeyPageLink from './KeyPageLink'

type Props = {
  className?: string
  label: string
  onLabelChange: (value: string) => void
  provider: string
  providers: RouterProvider[]
  onProviderChange: (value: string) => void
  baseUrl: string
  onBaseUrlChange: (value: string) => void
  model: string
  onModelChange: (value: string) => void
  apiKey: string
  onApiKeyChange: (value: string) => void
  apiKeyRef?: RefObject<HTMLInputElement | null>
  showBaseUrl: boolean
  showModel: boolean
  customProviderHint?: string
}

/**
 * The single Add a key field set. The inline form and the Add a key dialog
 * both render this component, so the fields and their state never diverge.
 */
export default function AddKeyFields({
  className,
  label,
  onLabelChange,
  provider,
  providers,
  onProviderChange,
  baseUrl,
  onBaseUrlChange,
  model,
  onModelChange,
  apiKey,
  onApiKeyChange,
  apiKeyRef,
  showBaseUrl,
  showModel,
  customProviderHint,
}: Props) {
  const selectedKeyPage = PROVIDER_KEY_PAGES[provider] ?? null
  const selectedProvider = providers.find((item) => item.id === provider)
  const providerSelectId = useId()

  return (
    <div className={className ?? 'space-y-3'}>
      <label className="block">
        <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
          Owner / label
        </span>
        <input
          className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
          maxLength={60}
          onChange={(event) => onLabelChange(event.target.value)}
          placeholder="My Groq key"
          value={label}
        />
      </label>

      <div className="block">
        <label
          className="block text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500"
          htmlFor={providerSelectId}
        >
          Provider
        </label>
        <div className="relative mt-1.5">
          <span
            aria-hidden="true"
            className="pointer-events-none absolute left-3 top-1/2 flex -translate-y-1/2 items-center"
          >
            <BrandMark
              name={selectedProvider?.name ?? provider}
              slug={provider}
              size={16}
            />
          </span>
          <select
            className="w-full rounded-xl border border-line bg-ink/70 py-2 pl-9 pr-3 text-sm text-slate-200 outline-none focus:border-teal/40"
            id={providerSelectId}
            onChange={(event) => onProviderChange(event.target.value)}
            value={provider}
          >
            {providers.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {selectedKeyPage ? (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
          <span>Get a key from {selectedKeyPage.name}:</span>
          <KeyPageLink href={selectedKeyPage.keyUrl}>{selectedKeyPage.keyLabel}</KeyPageLink>
          {selectedKeyPage.signupUrl && selectedKeyPage.signupLabel ? (
            <KeyPageLink href={selectedKeyPage.signupUrl}>
              {selectedKeyPage.signupLabel}
            </KeyPageLink>
          ) : null}
        </p>
      ) : provider === 'custom' ? (
        <p className="text-[11px] text-slate-600">
          {customProviderHint ??
            "Get the key from your gateway's own dashboard, then paste it here."}
        </p>
      ) : null}

      {showBaseUrl && (
        <label className="block">
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
            Base URL
          </span>
          <input
            className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
            onChange={(event) => onBaseUrlChange(event.target.value)}
            placeholder="http://127.0.0.1:11434/v1"
            value={baseUrl}
          />
        </label>
      )}

      {showModel && (
        <label className="block">
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
            Model
          </span>
          <input
            className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
            onChange={(event) => onModelChange(event.target.value)}
            placeholder="llama3.1"
            value={model}
          />
        </label>
      )}

      <label className="block">
        <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
          API key
        </span>
        <input
          autoComplete="off"
          className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
          onChange={(event) => onApiKeyChange(event.target.value)}
          placeholder="Paste the key"
          ref={apiKeyRef}
          type="password"
          value={apiKey}
        />
      </label>
    </div>
  )
}
