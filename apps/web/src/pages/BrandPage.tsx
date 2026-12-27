import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  createBrandKit,
  getBrandKit,
  listBrandKits,
  type BrandKit,
  type BrandKitSummary,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { brandPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function BrandPage() {
  const [oneLiner, setOneLiner] = useState('')
  const [kits, setKits] = useState<BrandKitSummary[]>([])
  const [kit, setKit] = useState<BrandKit | null>(null)
  const [loading, setLoading] = useState(true)
  const [building, setBuilding] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const listed = await listBrandKits()
      setKits(listed.items ?? [])
    } catch (cause) {
      setError(message(cause, 'Could not load your brand kits.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function openKit(id: string) {
    setError(null)
    try {
      setKit(await getBrandKit(id))
    } catch (cause) {
      setError(message(cause, 'Could not open that brand kit.'))
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    const line = oneLiner.trim()
    if (line.length < 3) {
      setError('Write one sentence about the brand first.')
      return
    }
    setBuilding(true)
    try {
      const created = await createBrandKit(line)
      setKit(created)
      setOneLiner('')
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not build that brand kit.'))
    } finally {
      setBuilding(false)
    }
  }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(text)
      window.setTimeout(() => setCopied(null), 1600)
    } catch {
      setCopied(null)
    }
  }

  return (
    <section aria-labelledby="brand-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={brandPage} />
        <p className="eyebrow">Business</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="brand-title">
            Brand kit
          </h1>
          <span className="status-pill">One sentence → whole brand</span>
        </div>
        <p className="section-lede">
          Write one line like “a streetwear brand for gamers”. Nexus makes the name,
          tagline, logo image, social handle ideas, post ideas, product mockup images
          and a full site in the Builder, then saves it all as a reusable brand kit.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          <section className="panel" aria-labelledby="brand-new-title">
            <div className="panel-head">
              <h2 className="panel-title" id="brand-new-title">
                New brand from one sentence
              </h2>
              <span className="panel-tag">Model + Pollinations + Builder</span>
            </div>
            <form className="form-grid" onSubmit={submit}>
              <label className="field field-wide" htmlFor="brand-one-liner">
                <span>One sentence about the brand</span>
                <input
                  id="brand-one-liner"
                  maxLength={300}
                  onChange={(event) => setOneLiner(event.target.value)}
                  placeholder="a streetwear brand for gamers"
                  value={oneLiner}
                />
              </label>
              <div className="form-actions">
                <button className="button button-primary" disabled={building} type="submit">
                  {building ? 'Building the whole brand…' : 'Build brand kit'}
                </button>
              </div>
              {building && (
                <p className="form-note">
                  This can take up to a minute. Nexus writes the brand, makes the logo and
                  mockup images, then builds the site in the Builder.
                </p>
              )}
            </form>
          </section>

          {kit && (
            <section aria-labelledby="brand-kit-title" className="panel">
              <div className="panel-head">
                <div>
                  <h2 className="panel-title" id="brand-kit-title">
                    {kit.name}
                  </h2>
                  <p className="mt-1 text-xs text-slate-400">{kit.tagline}</p>
                </div>
                <span className="panel-tag">{when(kit.created_at)}</span>
              </div>

              <div className="grid gap-4 md:grid-cols-[180px_minmax(0,1fr)]">
                <div>
                  {kit.logo_url ? (
                    <img
                      alt={`${kit.name} logo concept`}
                      className="aspect-square w-full rounded-3xl border border-teal/20 bg-white/[0.03] object-cover shadow-[0_0_30px_rgba(45,212,191,0.12)]"
                      src={kit.logo_url}
                    />
                  ) : (
                    <div className="flex aspect-square items-center justify-center rounded-3xl border border-dashed border-white/15 p-3 text-center text-[11px] text-slate-500">
                      Logo image was not created. The error is listed below.
                    </div>
                  )}
                  <p className="mt-2 text-[11px] text-slate-500">
                    Logo concept from the real image pipeline.
                  </p>
                </div>
                <div className="space-y-4">
                  <div>
                    <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-teal-200/80">
                      Palette
                    </h3>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {kit.colors.map((color) => (
                        <span
                          className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-slate-300"
                          key={color}
                        >
                          <span
                            aria-hidden="true"
                            className="h-3 w-3 rounded-full border border-white/20"
                            style={{ background: color }}
                          />
                          {color}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div>
                    <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-violet-200/80">
                      Social handle ideas
                    </h3>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {kit.handle_ideas.map((handle) => (
                        <button
                          className="rounded-full border border-violet-400/20 bg-violet-400/[0.06] px-2.5 py-1 text-[11px] text-violet-100 transition hover:border-violet-300/45"
                          key={handle}
                          onClick={() => void copy(handle)}
                          title="Copy handle"
                          type="button"
                        >
                          {handle}
                          {copied === handle ? ' · copied' : ''}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              {kit.product_mockups.length > 0 && (
                <div className="mt-5">
                  <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-sky-200/80">
                    Product mockup images
                  </h3>
                  <div className="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {kit.product_mockups.map((mockup) => (
                      <figure
                        className="overflow-hidden rounded-2xl border border-white/10 bg-white/[0.02]"
                        key={mockup.name}
                      >
                        {mockup.url ? (
                          <img
                            alt={mockup.name}
                            className="aspect-square w-full object-cover"
                            src={mockup.url}
                          />
                        ) : (
                          <div className="flex aspect-square items-center justify-center p-3 text-center text-[11px] text-slate-500">
                            Image not created. Prompt is saved.
                          </div>
                        )}
                        <figcaption className="px-3 py-2 text-[11px] text-slate-400">
                          {mockup.name}
                        </figcaption>
                      </figure>
                    ))}
                  </div>
                </div>
              )}

              {kit.post_ideas.length > 0 && (
                <div className="mt-5">
                  <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-200/80">
                    Post ideas
                  </h3>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    {kit.post_ideas.map((post) => (
                      <article
                        className="rounded-2xl border border-white/10 bg-white/[0.02] p-3"
                        key={post.title}
                      >
                        <p className="text-xs font-semibold text-slate-100">{post.title}</p>
                        <p className="mt-1 text-xs leading-relaxed text-slate-400">{post.caption}</p>
                        {post.image_prompt && (
                          <p className="mt-1.5 text-[11px] text-slate-500">
                            Image idea: {post.image_prompt}
                          </p>
                        )}
                      </article>
                    ))}
                  </div>
                </div>
              )}

              <div className="mt-5 rounded-2xl border border-teal/20 bg-teal/[0.04] p-4">
                <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-teal-200/80">
                  Builder site
                </h3>
                {kit.site_id ? (
                  <p className="mt-2 text-xs text-slate-300">
                    Built and saved: <span className="font-semibold text-slate-100">{kit.site_title || 'Brand site'}</span>.{' '}
                    <Link className="font-semibold text-teal-300 hover:text-teal-200" to="/websites">
                      Open Websites →
                    </Link>
                  </p>
                ) : (
                  <p className="mt-2 text-xs text-amber-200/90">
                    The site was not saved: {kit.site_error || 'the Builder did not finish.'}{' '}
                    The brand kit is saved and you can build the site from its brief.
                  </p>
                )}
                <p className="mt-1 text-[11px] text-slate-500">
                  The site prompt was written by the brand model and built with the real Builder
                  (live 3D guide + design skill pack).
                </p>
              </div>

              {kit.image_errors.length > 0 && (
                <div className="mt-3 rounded-2xl border border-amber-400/25 bg-amber-400/[0.05] p-3">
                  <p className="text-[11px] font-semibold text-amber-200">
                    Image errors (no fake images were shown):
                  </p>
                  <ul className="mt-1 space-y-0.5 text-[11px] text-amber-100/85">
                    {kit.image_errors.map((item) => (
                      <li key={item}>· {item}</li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}
        </div>

        <aside className="panel" aria-labelledby="brand-history-title">
          <div className="panel-head">
            <h2 className="panel-title" id="brand-history-title">
              Saved brand kits
            </h2>
            <span className="panel-tag">{kits.length}</span>
          </div>
          {loading ? (
            <p className="empty-state">Loading brand kits…</p>
          ) : kits.length === 0 ? (
            <p className="empty-state">No brand kits yet. Write one sentence to make the first one.</p>
          ) : (
            <ul className="space-y-1.5">
              {kits.map((item) => (
                <li key={item.id}>
                  <button
                    className={
                      kit?.id === item.id
                        ? 'w-full rounded-xl border border-teal/40 bg-teal/10 px-3 py-2 text-left text-xs text-teal-100'
                        : 'w-full rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2 text-left text-xs text-slate-300 transition hover:border-teal/30'
                    }
                    onClick={() => void openKit(item.id)}
                    type="button"
                  >
                    <span className="block font-semibold">{item.name}</span>
                    <span className="mt-0.5 block text-[11px] text-slate-500">
                      {item.one_liner} · {when(item.created_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>
    </section>
  )
}

export default BrandPage
