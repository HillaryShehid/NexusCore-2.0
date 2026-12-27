import { useEffect, useState } from 'react'
import {
  ApiError,
  checkDesignSkill,
  getDesignSkill,
  listBuiltSites,
  type BuiltSiteSummary,
  type DesignSkillCheck,
  type DesignSkillPack,
} from '../lib/api'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

export default function DesignSkillPanel() {
  const [pack, setPack] = useState<DesignSkillPack | null>(null)
  const [sites, setSites] = useState<BuiltSiteSummary[]>([])
  const [siteId, setSiteId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<DesignSkillCheck | null>(null)

  useEffect(() => {
    let cancelled = false
    getDesignSkill()
      .then((next) => {
        if (!cancelled) setPack(next)
      })
      .catch((cause) => {
        if (!cancelled) setError(message(cause, 'Could not read the design skill pack.'))
      })
    listBuiltSites()
      .then((items) => {
        if (cancelled) return
        const ready = (Array.isArray(items) ? items : []).filter(
          (site) => site.status === 'ready',
        )
        setSites(ready)
        setSiteId((current) => current || ready[0]?.id || '')
      })
      .catch(() => {
        // The check below still works after a build.
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function runCheck() {
    if (!siteId) {
      setError('Build a site first, then run the check.')
      return
    }
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      setResult(await checkDesignSkill({ site_id: siteId }))
    } catch (cause) {
      setError(message(cause, 'Could not run the visual check.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      aria-labelledby="design-skill-title"
      className="panel mt-6 rounded-3xl border border-violet-400/20"
    >
      <div className="panel-head">
        <div>
          <h2 className="panel-title" id="design-skill-title">
            Design skill pack
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Every Builder build and review prompt carries these brand rules, motion
            snippets and ready-made blocks. The visual check runs after each build and
            fixes safe layout errors before you see the site.
          </p>
        </div>
        <span className="panel-tag">
          {pack ? `${pack.motion.length} motions · ${pack.blocks.length} blocks` : 'Loading…'}
        </span>
      </div>

      {error && (
        <p className="form-note form-note-error" role="alert">
          {error}
        </p>
      )}

      {pack && (
        <>
          <div className="mb-4 flex flex-wrap gap-2">
            {Object.entries(pack.brand.palette).map(([name, value]) => (
              <span
                className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-slate-300"
                key={name}
              >
                <span
                  aria-hidden="true"
                  className="h-3 w-3 rounded-full border border-white/20"
                  style={{ background: value }}
                />
                {name.replaceAll('_', ' ')} · {value}
              </span>
            ))}
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <div className="rounded-2xl border border-teal/15 bg-teal/[0.03] p-3.5">
              <h3 className="text-xs font-semibold uppercase tracking-[0.14em] text-teal-200/80">
                Brand rules
              </h3>
              <ul className="mt-2 space-y-1.5 text-xs leading-relaxed text-slate-400">
                {pack.brand.rules.map((rule) => (
                  <li key={rule}>· {rule}</li>
                ))}
              </ul>
            </div>
            <div className="rounded-2xl border border-violet-400/15 bg-violet-400/[0.03] p-3.5">
              <h3 className="text-xs font-semibold uppercase tracking-[0.14em] text-violet-200/80">
                Motion library
              </h3>
              <ul className="mt-2 space-y-1.5 text-xs text-slate-400">
                {pack.motion.map((motion) => (
                  <li key={motion.id}>
                    <span className="text-slate-200">{motion.name}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="rounded-2xl border border-sky-400/15 bg-sky-400/[0.03] p-3.5">
              <h3 className="text-xs font-semibold uppercase tracking-[0.14em] text-sky-200/80">
                Ready-made blocks
              </h3>
              <ul className="mt-2 space-y-1.5 text-xs text-slate-400">
                {pack.blocks.map((block) => (
                  <li key={block.id}>
                    <span className="text-slate-200">{block.name}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <div className="mt-4 rounded-2xl border border-white/10 bg-white/[0.02] p-3.5">
            <div className="flex flex-wrap items-end gap-3">
              <label className="field min-w-[220px] flex-1" htmlFor="design-check-site">
                <span>Saved build to check</span>
                <select
                  id="design-check-site"
                  onChange={(event) => setSiteId(event.target.value)}
                  value={siteId}
                >
                  {sites.length === 0 ? (
                    <option value="">No ready builds yet</option>
                  ) : (
                    sites.map((site) => (
                      <option key={site.id} value={site.id}>
                        {site.title}
                      </option>
                    ))
                  )}
                </select>
              </label>
              <button
                className="button button-primary"
                disabled={busy || !siteId}
                onClick={() => void runCheck()}
                type="button"
              >
                {busy ? 'Checking screenshots…' : 'Run screenshot check'}
              </button>
            </div>
            <p className="mt-2 text-[11px] text-slate-500">
              {pack.browser.available
                ? 'Headless Chromium is ready on the server. The check shoots 1440px and 390px screenshots, fixes safe errors and rechecks.'
                : `Screenshot loop is off on this server: ${pack.browser.reason} Static rules and safe CSS fixes still run on every build.`}
            </p>
            {result && (
              <div className="mt-3 space-y-1.5 text-xs text-slate-300" role="status">
                <p className="font-semibold text-slate-100">
                  {result.passed ? 'Check passed.' : `${result.remaining.length} item(s) still need attention.`}
                </p>
                <p className="text-slate-400">
                  {result.browser_available
                    ? `${result.rounds.length} check round(s) with ${result.screenshots.length} real screenshot(s).`
                    : 'No screenshots were taken because headless Chromium is not installed on this server.'}
                </p>
                {result.fixes_applied.length > 0 && (
                  <p>Safe fixes applied: {result.fixes_applied.join(', ')}.</p>
                )}
                {result.remaining.map((issue) => (
                  <p className="text-amber-200/90" key={issue.id}>
                    · {issue.message}
                  </p>
                ))}
                {result.changed && result.fixed_html && (
                  <p className="text-slate-500">
                    Fixed HTML is returned for this check. It is not saved over your build
                    here; use the check in the build flow to save it automatically.
                  </p>
                )}
              </div>
            )}
          </div>
        </>
      )}
    </section>
  )
}
