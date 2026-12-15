import type { FreeProviderEntry } from '../lib/providerLinks'
import BrandMark from './BrandMark'
import KeyPageLink from './KeyPageLink'

type Props = {
  providers: readonly FreeProviderEntry[]
  totalCount: number
  query: string
  onQueryChange: (value: string) => void
  onUseProvider: (entry: FreeProviderEntry) => void
}

/** The free-provider finder: a quiet link or a plain local note on every row. */
export default function FreeProvidersPanel({
  providers,
  totalCount,
  query,
  onQueryChange,
  onUseProvider,
}: Props) {
  return (
    <article
      aria-labelledby="free-providers-title"
      className="mt-8 scroll-mt-24 rounded-2xl border border-line bg-panel p-5"
      id="free-providers"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-medium text-slate-200" id="free-providers-title">
            Free providers found
          </h2>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-slate-500">
            Open a provider's own key page, then add the key to your pool. Local models run
            on your computer and need no signup page.
          </p>
        </div>
        <label className="block w-full sm:w-64">
          <span className="visually-hidden">Search free providers</span>
          <input
            className="w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
            id="free-provider-search"
            onChange={(event) => onQueryChange(event.target.value)}
            placeholder="Search free providers"
            type="search"
            value={query}
          />
        </label>
      </div>

      {providers.length === 0 ? (
        <p className="mt-4 rounded-xl border border-dashed border-line px-4 py-6 text-center text-xs leading-relaxed text-slate-500">
          No free provider matches “{query.trim()}”. Clear the search to see all{' '}
          {totalCount} providers.
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-line/70 rounded-xl border border-line">
          {providers.map((entry) => (
            <li
              className="flex flex-col gap-3 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:gap-6"
              key={entry.id}
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <BrandMark name={entry.name} slug={entry.id} size={18} />
                  <h3 className="text-xs font-medium text-slate-200">{entry.name}</h3>
                  {entry.keyUrl ? null : (
                    <span className="rounded-full border border-line px-2 py-0.5 text-[10px] text-slate-500">
                      Local
                    </span>
                  )}
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                  {entry.description}
                </p>
              </div>
              <div className="flex w-full flex-col items-stretch gap-2 sm:w-auto sm:shrink-0 sm:flex-row sm:items-center sm:gap-4">
                {entry.keyUrl ? (
                  <KeyPageLink
                    ariaLabel={`Get a key from ${entry.name}`}
                    className="self-start text-[11px] sm:self-auto"
                    href={entry.keyUrl}
                    tone="quiet"
                  >
                    Get a key
                  </KeyPageLink>
                ) : (
                  <p className="text-[11px] leading-relaxed text-slate-500">
                    {entry.noSignupNote}
                  </p>
                )}
                <button
                  aria-label={`Use this provider: ${entry.name}`}
                  className="w-full rounded-lg border border-line bg-ink/60 px-3.5 py-2.5 text-xs font-medium text-slate-300 transition hover:border-teal/25 hover:text-slate-200 sm:w-auto"
                  onClick={() => onUseProvider(entry)}
                  type="button"
                >
                  Use this provider
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </article>
  )
}
