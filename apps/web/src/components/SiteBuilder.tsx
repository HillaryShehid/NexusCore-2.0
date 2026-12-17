import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import PageHeaderIcon from './PageHeaderIcon'
import {
  ApiError,
  buildBuiltSite,
  builtSitePublicUrl,
  deleteBuiltSite,
  duplicateBuiltSite,
  getBuiltSite,
  listBuiltSites,
  publishBuiltSite,
  reviewBuiltSite,
  reviseBuiltSite,
  saveBuiltSite,
  unpublishBuiltSite,
  type BuiltSite,
  type BuiltSiteSummary,
} from '../lib/api'
import {
  extractEditableText,
  extractSections,
  replaceEditableText,
  type EditableTextBlock,
} from '../lib/siteHtml'
import { builderPage, websitesPage } from '../pages/destinations'
import { runSiteCheck, type SiteCheckResult } from '../lib/siteCheck'
import { runSiteReview } from '../lib/siteReview'
import '../styles/21-websites-builder.css'

type Device = 'desktop' | 'phone'
type BuildStage = 'writing' | 'rendering' | 'reviewing' | null
type ReviewSummary = {
  notes: string[]
  issues: string[]
  changed: boolean
  usedVision: boolean
}

function auditNeedsSecondPass(issues: string[] | undefined): boolean {
  if (!issues || issues.length === 0) return false
  return issues.some((line) =>
    /sideways scroll|overflow|hidden|invisible|console error|low contrast|missing alt|missing label|dead anchor|almost no rounded|no real visual|no motion|repeat the same layout|filler|purple|emoji|focus/i.test(
      line,
    ),
  )
}
type BusyAction =
  | 'save'
  | 'section'
  | 'different'
  | 'followup'
  | 'publish'
  | 'unpublish'
  | 'duplicate'
  | 'delete'
  | null

const PRESETS = [
  { id: 'product launch', label: 'Product launch' },
  { id: 'personal portfolio', label: 'Personal portfolio' },
  { id: 'restaurant', label: 'Restaurant' },
  { id: 'agency', label: 'Agency' },
] as const

const VIBES = [
  {
    id: 'editorial',
    label: 'Editorial',
    hint: 'Warm serif display, rounded art-led layouts, rich colour and motion.',
  },
  {
    id: 'award',
    label: '3D / award',
    hint: 'Showcase Three.js hero, rounded panels, kinetic scroll sections.',
  },
  {
    id: 'bold',
    label: 'Bold',
    hint: 'Poster type, saturated rounded shapes, marquee motion.'
  },
  {
    id: 'clean',
    label: 'Clean',
    hint: 'Soft Swiss grid, rounded cards, crafted art and quiet motion.',
  },
] as const

const BUILD_STEPS = [
  { id: 'writing', label: 'Plan and write' },
  { id: 'rendering', label: 'Render 1440 & 390' },
  { id: 'reviewing', label: 'Look, critique, fix' },
] as const

function vibeLabel(value: string | null | undefined): string {
  return VIBES.find((item) => item.id === value)?.label ?? 'Editorial'
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function isAbort(cause: unknown): boolean {
  return (
    typeof cause === 'object' &&
    cause !== null &&
    'name' in cause &&
    (cause as { name?: unknown }).name === 'AbortError'
  )
}

function when(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function summaryOf(site: BuiltSite): BuiltSiteSummary {
  return {
    id: site.id,
    title: site.title,
    prompt: site.prompt,
    status: site.status,
    error: site.error,
    model: site.model,
    provider: site.provider,
    vibe: site.vibe ?? 'editorial',
    preset: site.preset ?? null,
    reviewed: site.reviewed ?? false,
    review_changed: site.review_changed ?? false,
    published: site.published,
    slug: site.slug,
    published_at: site.published_at,
    created_at: site.created_at,
    updated_at: site.updated_at,
  }
}

function thumbnailTone(site: BuiltSiteSummary): string {
  let hash = 0
  for (const char of `${site.id}${site.title}`) {
    hash = (hash * 31 + char.charCodeAt(0)) % 997
  }
  return ['jade', 'clay', 'slate', 'moss'][hash % 4]
}

function statusLabel(site: BuiltSiteSummary): string {
  if (site.status === 'failed') return 'Failed'
  if (site.published) return 'Published'
  return 'Ready'
}

type SiteBuilderProps = {
  mode: 'websites' | 'builder'
}

export default function SiteBuilder({ mode }: SiteBuilderProps) {
  const [sites, setSites] = useState<BuiltSiteSummary[]>([])
  const [listLoading, setListLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [selected, setSelected] = useState<BuiltSite | null>(null)
  const [savedHtml, setSavedHtml] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [openingId, setOpeningId] = useState<string | null>(null)
  const [prompt, setPrompt] = useState('')
  const [preset, setPreset] = useState<string | null>(null)
  const [vibe, setVibe] = useState<string>('editorial')
  const [building, setBuilding] = useState(false)
  const [buildStage, setBuildStage] = useState<BuildStage>(null)
  const [reviewSummary, setReviewSummary] = useState<ReviewSummary | null>(null)
  const [buildError, setBuildError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [device, setDevice] = useState<Device>('desktop')
  const [selectedSection, setSelectedSection] = useState('')
  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null)
  const [editValue, setEditValue] = useState('')
  const [editOpen, setEditOpen] = useState(false)
  const [busyAction, setBusyAction] = useState<BusyAction>(null)
  const [editorError, setEditorError] = useState<string | null>(null)
  const [followup, setFollowup] = useState('')
  const [checking, setChecking] = useState(false)
  const [checkResult, setCheckResult] = useState<SiteCheckResult | null>(null)
  const [checkError, setCheckError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const openTokenRef = useRef(0)
  const checkTokenRef = useRef(0)

  const editableBlocks = useMemo(
    () =>
      selected && selected.status === 'ready'
        ? extractEditableText(selected.html)
        : [],
    [selected],
  )
  const sectionChoices = useMemo(
    () =>
      selected && selected.status === 'ready' ? extractSections(selected.html) : [],
    [selected],
  )
  const sectionKey = sectionChoices.some((item) => item.key === selectedSection)
    ? selectedSection
    : (sectionChoices[0]?.key ?? '')
  const activeBlock = selectedBlockId
    ? editableBlocks.find((block) => block.id === selectedBlockId) ?? null
    : null
  const dirty =
    selected !== null &&
    selected.status === 'ready' &&
    selected.html !== savedHtml

  const upsertSummary = useCallback((site: BuiltSite) => {
    const summary = summaryOf(site)
    setSites((current) => {
      const rest = current.filter((item) => item.id !== site.id)
      return [summary, ...rest].sort((a, b) =>
        b.updated_at.localeCompare(a.updated_at),
      )
    })
  }, [])

  const showSite = useCallback(
    (site: BuiltSite) => {
      setSelected(site)
      setSavedHtml(site.html)
      setSelectedId(site.id)
      setSelectedBlockId(null)
      setEditValue('')
      setSelectedSection('')
      setEditorError(null)
      setDevice('desktop')
      setEditOpen(false)
      setNotice(null)
      setFollowup('')
      setCheckResult(null)
      setCheckError(null)
      setChecking(false)
      setReviewSummary(null)
      checkTokenRef.current += 1
    },
    [],
  )

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const rows = await listBuiltSites()
        if (cancelled) return
        setSites(rows)
        setLoadError(null)
        const preferred = rows.find((item) => item.status === 'ready') ?? rows[0]
        if (preferred) {
          try {
            const full = await getBuiltSite(preferred.id)
            if (!cancelled) showSite(full)
          } catch (cause) {
            if (!cancelled) {
              setLoadError(message(cause, 'Could not open your latest site.'))
            }
          }
        }
      } catch (cause) {
        if (!cancelled) {
          setLoadError(message(cause, 'Could not read your saved sites.'))
        }
      } finally {
        if (!cancelled) setListLoading(false)
      }
    })()
    return () => {
      cancelled = true
      abortRef.current?.abort()
    }
  }, [showSite])

  useEffect(() => {
    if (!editOpen) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setEditOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [editOpen])

  async function saveCurrent(silent = false): Promise<BuiltSite | null> {
    if (!selected || selected.status !== 'ready') return selected
    if (selected.html === savedHtml) return selected
    setBusyAction('save')
    setEditorError(null)
    try {
      const saved = await saveBuiltSite(selected.id, { html: selected.html })
      setSelected(saved)
      setSavedHtml(saved.html)
      upsertSummary(saved)
      if (!silent) setNotice('Saved. The preview and published page now use this version.')
      return saved
    } catch (cause) {
      setEditorError(message(cause, 'Could not save this site.'))
      return null
    } finally {
      setBusyAction(null)
    }
  }

  async function openSite(siteId: string) {
    if (openingId) return
    if (selected && selected.id !== siteId && dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
    }
    const token = ++openTokenRef.current
    setOpeningId(siteId)
    setLoadError(null)
    setBuildError(null)
    try {
      const site = await getBuiltSite(siteId)
      if (token !== openTokenRef.current) return
      showSite(site)
    } catch (cause) {
      if (token === openTokenRef.current) {
        setLoadError(message(cause, 'Could not open that site.'))
      }
    } finally {
      if (token === openTokenRef.current) setOpeningId(null)
    }
  }

  async function runCheckFor(html: string) {
    if (!html.trim()) return
    const token = ++checkTokenRef.current
    setChecking(true)
    setCheckError(null)
    try {
      const result = await runSiteCheck(html)
      if (token !== checkTokenRef.current) return
      setCheckResult(result)
    } catch (cause) {
      if (token !== checkTokenRef.current) return
      setCheckError(message(cause, 'Could not check this site in the browser.'))
    } finally {
      if (token === checkTokenRef.current) setChecking(false)
    }
  }

  function autoCheck(html: string) {
    if (import.meta.env.MODE === 'test') return
    void runCheckFor(html)
  }

  async function selfReviewSite(
    draft: BuiltSite,
    signal: AbortSignal,
  ): Promise<{
    site: BuiltSite
    review: ReviewSummary | null
    note: string | null
  }> {
    if (draft.status !== 'ready' || !draft.html.trim()) {
      return { site: draft, review: null, note: null }
    }
    setBuildStage('rendering')
    let capture: Awaited<ReturnType<typeof runSiteReview>> | null = null
    try {
      capture = await runSiteReview(draft.html, { signal })
    } catch {
      capture = null
    }
    if (signal.aborted) {
      return { site: draft, review: null, note: null }
    }
    setBuildStage('reviewing')
    try {
      const result = await reviewBuiltSite(
        draft.id,
        {
          audit: capture
            ? (capture.audit as unknown as Record<string, unknown>)
            : {},
          screenshot: capture?.screenshot ?? null,
        },
        signal,
      )
      let site = result.site
      let notes = [...result.notes]
      let issues = [...result.issues]
      let changed = result.changed
      let usedVision = result.used_vision

      // Re-audit the reviewed HTML. If real browser problems remain (phone
      // overflow, low contrast, hidden copy, missing focus, etc.), run one
      // more screenshot-guided fix pass before showing the site.
      if (capture && auditNeedsSecondPass(capture.audit.issues)) {
        try {
          const recapture = await runSiteReview(site.html, { signal })
          if (!signal.aborted && auditNeedsSecondPass(recapture.audit.issues)) {
            const second = await reviewBuiltSite(
              draft.id,
              {
                audit: recapture.audit as unknown as Record<string, unknown>,
                screenshot: recapture.screenshot ?? null,
              },
              signal,
            )
            site = second.site
            notes = Array.from(new Set([...notes, ...second.notes]))
            issues = Array.from(new Set([...issues, ...second.issues]))
            changed = changed || second.changed
            usedVision = usedVision || second.used_vision
          }
        } catch (cause) {
          if (isAbort(cause) || signal.aborted) {
            return { site: draft, review: null, note: null }
          }
          // Keep the first review result if the extra audit cannot run.
        }
      }

      return {
        site,
        review: {
          notes,
          issues,
          changed,
          usedVision,
        },
        note: notes[0] ?? null,
      }
    } catch (cause) {
      if (isAbort(cause) || signal.aborted) {
        return { site: draft, review: null, note: null }
      }
      return {
        site: draft,
        review: null,
        note: message(cause, 'Self-review could not run this time.'),
      }
    }
  }

  async function runBuild(promptText: string, presetValue: string | null) {
    const cleaned = promptText.replace(/\s+/g, ' ').trim()
    if (!cleaned || building) return
    if (selected && selected.status === 'ready' && dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
    }
    setBuildError(null)
    setNotice(null)
    setEditorError(null)
    setReviewSummary(null)
    setBuilding(true)
    setBuildStage('writing')
    const controller = new AbortController()
    abortRef.current = controller
    try {
      const created = await buildBuiltSite(
        { prompt: cleaned, preset: presetValue, vibe },
        controller.signal,
      )
      if (created.status !== 'ready') {
        if (abortRef.current === controller) abortRef.current = null
        setBuilding(false)
        setBuildStage(null)
        upsertSummary(created)
        showSite(created)
        setPrompt('')
        setPreset(null)
        if (controller.signal.aborted) {
          setNotice('The build had already finished, so it is saved below.')
        } else {
          setBuildError(created.error || 'Nexus could not build that site.')
        }
        return
      }

      const reviewed = await selfReviewSite(created, controller.signal)
      if (abortRef.current === controller) abortRef.current = null
      const finalSite = reviewed.site
      setBuilding(false)
      setBuildStage(null)
      upsertSummary(created)
      upsertSummary(finalSite)
      showSite(finalSite)
      setPrompt('')
      setPreset(null)
      if (controller.signal.aborted) {
        setNotice('The build had already finished, so it is saved below.')
        autoCheck(finalSite.html)
        return
      }
      if (reviewed.review) {
        setReviewSummary(reviewed.review)
        setNotice(
          reviewed.review.changed
            ? 'Site built, reviewed at 1440px and 390px, and polished.'
            : 'Site built and reviewed at 1440px and 390px.',
        )
      } else if (reviewed.note) {
        setNotice(`Site built. ${reviewed.note}`)
      } else {
        setNotice('Site built. Edit the text or ask for a change, then save.')
      }
      autoCheck(finalSite.html)
    } catch (cause) {
      if (abortRef.current === controller) abortRef.current = null
      setBuilding(false)
      setBuildStage(null)
      if (isAbort(cause) || controller.signal.aborted) {
        setNotice('Build cancelled.')
        return
      }
      setBuildError(message(cause, 'Nexus could not build that site.'))
    }
  }

  function submitBuild(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void runBuild(prompt, preset)
  }

  function cancelBuild() {
    abortRef.current?.abort()
  }

  function chooseBlock(block: EditableTextBlock) {
    setSelectedBlockId(block.id)
    setEditValue(block.text)
  }

  function updateBlockText(value: string) {
    if (!selected || selected.status !== 'ready' || !selectedBlockId) return
    setEditValue(value)
    const nextHtml = replaceEditableText(selected.html, selectedBlockId, value)
    if (nextHtml !== selected.html) {
      setSelected({ ...selected, html: nextHtml })
      checkTokenRef.current += 1
      setChecking(false)
      setCheckError(null)
      setCheckResult(null)
      setNotice(null)
    }
  }

  async function handleSave() {
    if (!selected || selected.status !== 'ready' || busyAction) return
    await saveCurrent(false)
  }

  async function handleRevise(reviseMode: 'section' | 'different' | 'followup') {
    if (!selected || selected.status !== 'ready' || busyAction || building) return
    let latest = selected
    if (dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
      latest = saved
    }
    if (reviseMode === 'section' && !sectionKey) {
      setEditorError('Choose a section to regenerate first.')
      return
    }
    const instruction = followup.replace(/\s+/g, ' ').trim()
    if (reviseMode === 'followup' && !instruction) {
      setEditorError('Describe the change you want first.')
      return
    }
    setBusyAction(reviseMode)
    setEditorError(null)
    setNotice(null)
    try {
      const updated = await reviseBuiltSite(
        latest.id,
        reviseMode === 'section'
          ? { mode: 'section', section: sectionKey }
          : reviseMode === 'followup'
            ? { mode: 'followup', instruction }
            : { mode: 'different' },
      )
      let finalSite = updated
      let review: ReviewSummary | null = null
      let reviewNote: string | null = null
      if (updated.status === 'ready') {
        setBuilding(true)
        const controller = new AbortController()
        abortRef.current = controller
        try {
          const reviewed = await selfReviewSite(updated, controller.signal)
          finalSite = reviewed.site
          review = reviewed.review
          reviewNote = reviewed.note
        } finally {
          if (abortRef.current === controller) abortRef.current = null
          setBuilding(false)
          setBuildStage(null)
        }
      }
      showSite(finalSite)
      upsertSummary(finalSite)
      if (review) setReviewSummary(review)
      if (reviseMode === 'followup') {
        setNotice(
          review?.changed
            ? `Applied “${instruction}” and polished it after review.`
            : `Applied “${instruction}”. The preview shows the new version.`,
        )
      } else if (reviseMode === 'section') {
        setNotice(
          review?.changed
            ? `Regenerated “${sectionKey}” and polished it after review.`
            : `Regenerated “${sectionKey}”. Other sections are unchanged.`,
        )
      } else {
        setNotice(
          review?.changed
            ? 'A fresh version is ready and polished after review. Save or publish it when you like it.'
            : reviewNote
              ? `A fresh version is ready. ${reviewNote}`
              : 'A fresh version is ready. Save or publish it when you like it.',
        )
      }
      autoCheck(finalSite.html)
    } catch (cause) {
      setEditorError(
        message(
          cause,
          reviseMode === 'section'
            ? 'Nexus could not regenerate that section.'
            : reviseMode === 'followup'
              ? 'Nexus could not apply that change.'
              : 'Nexus could not make a new version.',
        ),
      )
    } finally {
      setBuilding(false)
      setBuildStage(null)
      setBusyAction(null)
    }
  }

  function submitFollowup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void handleRevise('followup')
  }

  async function handlePublishToggle() {
    if (!selected || selected.status !== 'ready' || busyAction || building) return
    let latest = selected
    if (dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
      latest = saved
    }
    const action = latest.published ? 'unpublish' : 'publish'
    setBusyAction(action)
    setEditorError(null)
    setNotice(null)
    try {
      const updated = latest.published
        ? await unpublishBuiltSite(latest.id)
        : await publishBuiltSite(latest.id)
      setSelected(updated)
      setSavedHtml(updated.html)
      upsertSummary(updated)
      setNotice(
        updated.published
          ? 'Site published. The public link is ready to share.'
          : 'Site unpublished. The public link no longer works.',
      )
    } catch (cause) {
      setEditorError(
        message(
          cause,
          latest.published
            ? 'Could not unpublish this site.'
            : 'Could not publish this site.',
        ),
      )
    } finally {
      setBusyAction(null)
    }
  }

  async function copyPublicLink() {
    if (!selected?.slug) return
    const url = builtSitePublicUrl(selected.slug)
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard is not available.')
      }
      await navigator.clipboard.writeText(url)
      setNotice('Public link copied.')
    } catch {
      setNotice('Clipboard is not available here. Select the link and copy it.')
    }
  }

  async function duplicateSite(site: BuiltSiteSummary) {
    if (busyAction || building) return
    if (selected && selected.status === 'ready' && dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
    }
    setBusyAction('duplicate')
    setEditorError(null)
    setNotice(null)
    try {
      const copy = await duplicateBuiltSite(site.id)
      upsertSummary(copy)
      showSite(copy)
      setNotice(`Created “${copy.title}”.`)
    } catch (cause) {
      setEditorError(message(cause, 'Could not duplicate that site.'))
    } finally {
      setBusyAction(null)
    }
  }

  async function removeSite(site: BuiltSiteSummary) {
    if (busyAction || building) return
    if (!window.confirm(`Delete “${site.title}”? This cannot be undone.`)) return
    setBusyAction('delete')
    setEditorError(null)
    setNotice(null)
    try {
      await deleteBuiltSite(site.id)
      setSites((current) => current.filter((item) => item.id !== site.id))
      if (selected?.id === site.id) {
        setSelected(null)
        setSavedHtml('')
        setSelectedId(null)
        setSelectedBlockId(null)
        setEditValue('')
        setEditOpen(false)
      }
      setNotice(`Removed “${site.title}”.`)
    } catch (cause) {
      setEditorError(message(cause, 'Could not delete that site.'))
    } finally {
      setBusyAction(null)
    }
  }

  const publicUrl =
    selected?.published && selected.slug ? builtSitePublicUrl(selected.slug) : null
  const isBuilder = mode === 'builder'
  const titleId = isBuilder ? 'builder-title' : 'websites-title'

  return (
    <section aria-labelledby={titleId} className="section-page wb-page">
      <header className="section-hero">
        <PageHeaderIcon page={isBuilder ? builderPage : websitesPage} />
        <p className="eyebrow">Build</p>
        <div className="section-title-row">
          <h1 className="section-heading" id={titleId}>
            {isBuilder ? 'Builder' : 'Websites'}
          </h1>
          <span className="status-pill">
            {isBuilder
              ? 'Real site build · live preview · publish'
              : 'Live preview · saved to your account'}
          </span>
        </div>
        <p className="section-lede">
          {isBuilder
            ? 'Describe a website in plain words. Nexus builds the real HTML, CSS and JavaScript site through NexusRoute, shows it in a live preview, and lets you ask for changes. Check it, save it, and publish a public link.'
            : 'Describe a website in plain words. Nexus writes a complete page with real copy and styling through NexusRoute. Preview it, edit the text, make a section different, then publish a public link when it feels right.'}
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-labelledby="wb-build-title" className="panel wb-prompt-panel">
        <div className="panel-head">
          <div>
            <p className="eyebrow">New site</p>
            <h2 className="panel-title" id="wb-build-title">
              What should Nexus build?
            </h2>
          </div>
          <span className="panel-tag">Real HTML, CSS and JavaScript site</span>
        </div>
        <form onSubmit={submitBuild}>
          <fieldset className="wb-presets wb-vibes">
            <legend>Design vibe</legend>
            <div className="wb-preset-row wb-vibe-row">
              {VIBES.map((item) => (
                <button
                  aria-pressed={vibe === item.id}
                  className="wb-preset wb-vibe"
                  key={item.id}
                  onClick={() => setVibe(item.id)}
                  title={item.hint}
                  type="button"
                >
                  {item.label}
                </button>
              ))}
            </div>
            <p className="wb-vibe-hint">
              {VIBES.find((item) => item.id === vibe)?.hint}
            </p>
          </fieldset>
          <fieldset className="wb-presets">
            <legend>Optional taste</legend>
            <div className="wb-preset-row">
              {PRESETS.map((item) => (
                <button
                  aria-pressed={preset === item.id}
                  className="wb-preset"
                  key={item.id}
                  onClick={() => setPreset((current) => (current === item.id ? null : item.id))}
                  type="button"
                >
                  {item.label}
                </button>
              ))}
            </div>
          </fieldset>
          <label className="field wb-prompt-field" htmlFor="wb-prompt">
            <span>Describe the website</span>
            <textarea
              id="wb-prompt"
              maxLength={4000}
              onChange={(event) => setPrompt(event.target.value)}
              placeholder="A warm landing page for a neighborhood coffee roastery with a hero, this week's menu, wholesale pricing and visit details."
              rows={4}
              value={prompt}
            />
          </label>
          <div className="wb-prompt-foot">
            <p className="wb-hint">
              Nexus picks real type, one accent, custom section layouts and art.
              After writing, it renders at 1440px and 390px, looks at the screenshots
              and fixes weak spots before showing the result.
            </p>
            <div className="wb-prompt-actions">
              {building && (
                <button className="wb-btn wb-btn-quiet" onClick={cancelBuild} type="button">
                  Cancel
                </button>
              )}
              <button
                className="wb-btn wb-btn-primary"
                disabled={building || !prompt.trim()}
                type="submit"
              >
                {building ? 'Building…' : 'Build site'}
              </button>
            </div>
          </div>
        </form>
        {buildError && (
          <p className="wb-inline-error" role="alert">
            {buildError}
          </p>
        )}
        {notice && (
          <p className="wb-notice" role="status">
            {notice}
          </p>
        )}
      </section>

      <div className="wb-workbench">
        <div className="wb-stage">
          {building ? (
            <section
              aria-labelledby="wb-loading-title"
              aria-live="polite"
              className="panel wb-preview-panel wb-loading-panel"
            >
              <div className="wb-preview-title-wrap">
                <p className="eyebrow">Building</p>
                <h2 className="panel-title" id="wb-loading-title">
                  {buildStage === 'rendering'
                    ? 'Rendering at 1440 and 390…'
                    : buildStage === 'reviewing'
                      ? 'Reviewing screenshots and fixing weak spots…'
                      : 'Writing your site…'}
                </h2>
                <p className="wb-meta">
                  {buildStage === 'rendering'
                    ? 'Nexus renders the real site in hidden 1440px and 390px browsers and takes screenshots.'
                    : buildStage === 'reviewing'
                      ? 'Nexus looks at the screenshots and browser audit, then polishes layout, type and copy.'
                      : 'Nexus is planning the layout, copy, type and art through NexusRoute.'}
                </p>
                <ol aria-label="Build stages" className="wb-build-steps">
                  {BUILD_STEPS.map((step, index) => {
                    const activeIndex =
                      buildStage === 'rendering' ? 1 : buildStage === 'reviewing' ? 2 : 0
                    const state =
                      index < activeIndex ? 'is-done' : index === activeIndex ? 'is-active' : ''
                    return (
                      <li className={state} key={step.id}>
                        <span>{index < activeIndex ? 'Done' : index + 1}</span>
                        {step.label}
                      </li>
                    )
                  })}
                </ol>
              </div>
              <div aria-hidden="true" className="wb-skeleton">
                <span className="wb-skeleton-bar" />
                <span className="wb-skeleton-hero" />
                <span className="wb-skeleton-row">
                  <i />
                  <i />
                  <i />
                </span>
              </div>
              <div className="wb-loading-foot">
                <p className="wb-hint">You can cancel this build and keep your saved sites.</p>
                <button className="wb-btn wb-btn-quiet" onClick={cancelBuild} type="button">
                  Cancel build
                </button>
              </div>
            </section>
          ) : selected && selected.status === 'failed' ? (
            <section
              aria-labelledby="wb-failed-title"
              className="panel wb-preview-panel wb-error-panel"
            >
              <div className="wb-preview-title-wrap">
                <p className="eyebrow">Build failed</p>
                <h2 className="panel-title" id="wb-failed-title">
                  {selected.title}
                </h2>
                <p className="wb-meta">
                  Saved {when(selected.updated_at)}
                  {selected.provider || selected.model
                    ? ` · ${[selected.provider, selected.model].filter(Boolean).join(' / ')}`
                    : ''}
                </p>
              </div>
              <p className="wb-inline-error" role="alert">
                {selected.error || 'Nexus could not finish this site.'}
              </p>
              <p className="wb-hint">
                There is no preview for a failed build. The prompt is kept so you can
                try again after checking NexusRoute.
              </p>
              <blockquote className="wb-failed-prompt">{selected.prompt}</blockquote>
              <div className="wb-action-row">
                <button
                  className="wb-btn wb-btn-primary"
                  disabled={busyAction !== null || building}
                  onClick={() => void runBuild(selected.prompt, null)}
                  type="button"
                >
                  Try again
                </button>
                <button
                  className="wb-btn wb-btn-quiet"
                  disabled={busyAction !== null}
                  onClick={() => void removeSite(summaryOf(selected))}
                  type="button"
                >
                  Delete
                </button>
              </div>
            </section>
          ) : selected ? (
            <section
              aria-labelledby="wb-preview-title"
              className="panel wb-preview-panel"
            >
              <div className="wb-preview-head">
                <div className="wb-preview-title-wrap">
                  <p className="eyebrow">Live preview</p>
                  <h2 className="panel-title" id="wb-preview-title">
                    {selected.title}
                  </h2>
                  <p className="wb-meta">
                    Updated {when(selected.updated_at)}
                    {selected.provider || selected.model
                      ? ` · ${[selected.provider, selected.model].filter(Boolean).join(' / ')}`
                      : ''}
                  </p>
                </div>
                <div className="wb-tools">
                  <div
                    aria-label="Preview size"
                    className="wb-segment"
                    role="group"
                  >
                    <button
                      aria-pressed={device === 'desktop'}
                      className="wb-segment-button"
                      onClick={() => setDevice('desktop')}
                      type="button"
                    >
                      Desktop
                    </button>
                    <button
                      aria-pressed={device === 'phone'}
                      className="wb-segment-button"
                      onClick={() => setDevice('phone')}
                      type="button"
                    >
                      Phone
                    </button>
                  </div>
                  <button
                    className="wb-btn wb-btn-quiet"
                    disabled={checking || busyAction !== null || building}
                    onClick={() => void runCheckFor(selected.html)}
                    type="button"
                  >
                    {checking ? 'Checking…' : 'Check site'}
                  </button>
                  <button
                    className="wb-btn wb-btn-quiet wb-edit-toggle"
                    onClick={() => setEditOpen(true)}
                    type="button"
                  >
                    Edit text
                  </button>
                </div>
              </div>

              <div className="wb-action-row">
                <label className="wb-section-select" htmlFor="wb-section">
                  <span>Section</span>
                  <select
                    disabled={sectionChoices.length === 0 || busyAction !== null || building}
                    id="wb-section"
                    onChange={(event) => setSelectedSection(event.target.value)}
                    value={sectionKey}
                  >
                    {sectionChoices.length === 0 && (
                      <option value="">No sections found</option>
                    )}
                    {sectionChoices.map((item) => (
                      <option key={item.key} value={item.key}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  className="wb-btn wb-btn-quiet"
                  disabled={
                    sectionChoices.length === 0 || busyAction !== null || building
                  }
                  onClick={() => void handleRevise('section')}
                  type="button"
                >
                  {busyAction === 'section' ? 'Redoing section…' : 'Regenerate section'}
                </button>
                <button
                  className="wb-btn wb-btn-quiet"
                  disabled={busyAction !== null || building}
                  onClick={() => void handleRevise('different')}
                  type="button"
                >
                  {busyAction === 'different' ? 'Making a new version…' : 'Make it different'}
                </button>
                <button
                  className="wb-btn wb-btn-primary wb-save-button"
                  disabled={!dirty || busyAction !== null || building}
                  onClick={() => void handleSave()}
                  type="button"
                >
                  {busyAction === 'save' ? 'Saving…' : 'Save changes'}
                </button>
              </div>

              <form className="wb-followup" onSubmit={submitFollowup}>
                <label htmlFor="wb-followup">
                  <span>Ask for a change</span>
                  <input
                    disabled={busyAction !== null || building}
                    id="wb-followup"
                    maxLength={1000}
                    onChange={(event) => setFollowup(event.target.value)}
                    placeholder="Make the hero bigger, change colors to warm teal"
                    value={followup}
                  />
                </label>
                <button
                  className="wb-btn wb-btn-primary"
                  disabled={!followup.trim() || busyAction !== null || building}
                  type="submit"
                >
                  {busyAction === 'followup' ? 'Applying…' : 'Apply change'}
                </button>
              </form>

              {checkError && (
                <p className="wb-inline-error" role="alert">
                  {checkError}
                </p>
              )}
              {reviewSummary && (
                <div
                  className={`wb-review${reviewSummary.changed ? ' is-polished' : ''}`}
                  role="status"
                >
                  <div className="wb-check-head">
                    <strong>
                      {reviewSummary.changed
                        ? 'Self-review polished this site'
                        : 'Self-review found no big fixes'}
                    </strong>
                    <span>
                      {reviewSummary.usedVision
                        ? 'Screenshots 1440 + 390'
                        : 'Browser audit 1440 + 390'}
                    </span>
                  </div>
                  {reviewSummary.notes.map((line) => (
                    <p key={line}>{line}</p>
                  ))}
                  {reviewSummary.issues.length > 0 && (
                    <details>
                      <summary>
                        {reviewSummary.issues.length} thing
                        {reviewSummary.issues.length === 1 ? '' : 's'} checked
                      </summary>
                      <ul>
                        {reviewSummary.issues.slice(0, 8).map((line) => (
                          <li key={line}>{line}</li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              )}
              {checkResult && (
                <div
                  className={`wb-check${checkResult.passed ? ' is-passed' : ' is-failed'}`}
                  role="status"
                >
                  <div className="wb-check-head">
                    <strong>{checkResult.passed ? 'Check passed' : 'Check needs work'}</strong>
                    <span>Desktop 1440px · Phone 390px</span>
                  </div>
                  <ul>
                    {checkResult.checks.map((item) => (
                      <li className={item.passed ? 'is-ok' : 'is-bad'} key={item.id}>
                        <span>{item.passed ? 'Pass' : 'Fix'}</span>
                        <div>
                          <strong>{item.label}</strong>
                          <small>{item.detail}</small>
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {isBuilder && (
                <div className="wb-plan">
                  <p className="eyebrow">Plan behind this build</p>
                  <dl>
                    <div>
                      <dt>Brief</dt>
                      <dd>{selected.prompt}</dd>
                    </div>
                    <div>
                      <dt>Vibe</dt>
                      <dd>{vibeLabel(selected.vibe ?? 'editorial')}</dd>
                    </div>
                    <div>
                      <dt>Model</dt>
                      <dd>
                        {[selected.provider, selected.model].filter(Boolean).join(' / ') ||
                          'NexusRoute'}
                      </dd>
                    </div>
                    <div>
                      <dt>Sections</dt>
                      <dd>{sectionChoices.length}</dd>
                    </div>
                    <div>
                      <dt>Review</dt>
                      <dd>
                        {reviewSummary
                          ? reviewSummary.changed
                            ? 'Polished after review'
                            : 'Reviewed, no fixes needed'
                          : selected.reviewed
                            ? selected.review_changed
                              ? 'Polished after review'
                              : 'Reviewed, no fixes needed'
                            : 'Not reviewed yet'}
                      </dd>
                    </div>
                    <div>
                      <dt>Check</dt>
                      <dd>
                        {checkResult
                          ? checkResult.passed
                            ? 'Passed at 1440px and 390px'
                            : 'Needs work'
                          : 'Not checked yet'}
                      </dd>
                    </div>
                  </dl>
                </div>
              )}

              <div className={`wb-frame wb-frame-${device}`} data-device={device}>
                <div aria-hidden="true" className="wb-frame-bar">
                  <span />
                  <span />
                  <span />
                  <em>{device === 'phone' ? 'Phone' : 'Desktop'}</em>
                </div>
                <div className="wb-frame-viewport">
                  <iframe
                    className="wb-frame-iframe"
                    referrerPolicy="no-referrer"
                    sandbox="allow-scripts"
                    srcDoc={selected.html}
                    title={`Preview of ${selected.title}`}
                  />
                </div>
              </div>

              {publicUrl ? (
                <div className="wb-published-row">
                  <div className="wb-published-copy">
                    <p className="wb-published-label">Published link</p>
                    <a
                      className="wb-public-link"
                      href={publicUrl}
                      rel="noreferrer"
                      target="_blank"
                    >
                      {publicUrl}
                    </a>
                  </div>
                  <div className="wb-published-actions">
                    <button
                      className="wb-btn wb-btn-quiet"
                      onClick={() => void copyPublicLink()}
                      type="button"
                    >
                      Copy link
                    </button>
                    <button
                      className="wb-btn wb-btn-quiet"
                      disabled={busyAction !== null || building}
                      onClick={() => void handlePublishToggle()}
                      type="button"
                    >
                      {busyAction === 'unpublish' ? 'Unpublishing…' : 'Unpublish'}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="wb-publish-row">
                  <p className="wb-hint">
                    Publish gives you a public link on this server. It needs no sign-in
                    and runs in a sandbox so its scripts cannot touch NexusCore.
                  </p>
                  <button
                    className="wb-btn wb-btn-quiet"
                    disabled={busyAction !== null || building}
                    onClick={() => void handlePublishToggle()}
                    type="button"
                  >
                    {busyAction === 'publish' ? 'Publishing…' : 'Publish'}
                  </button>
                </div>
              )}

              {dirty && (
                <p className="wb-unsaved" role="status">
                  Unsaved text changes
                </p>
              )}
              {editorError && (
                <p className="wb-inline-error" role="alert">
                  {editorError}
                </p>
              )}
            </section>
          ) : (
            <section className="panel wb-empty-panel">
              <p className="eyebrow">Live preview</p>
              <h2 className="panel-title">Your site opens here</h2>
              <p className="wb-hint">
                Describe the website above and choose Build site, or open one of your
                saved sites below. The preview runs in a sandbox, so generated code
                cannot reach your account or this page.
              </p>
            </section>
          )}
        </div>

        {selected && selected.status === 'ready' && (
          <>
            {editOpen && (
              <div
                aria-hidden="true"
                className="wb-sheet-backdrop"
                onClick={() => setEditOpen(false)}
              />
            )}
            <aside
              aria-label="Site text editor"
              className={`panel wb-edit-panel${editOpen ? ' is-open' : ''}`}
            >
              <div className="wb-edit-head">
                <div>
                  <p className="eyebrow">Edit text</p>
                  <h2 className="panel-title">Site copy</h2>
                </div>
                <button
                  className="wb-btn wb-btn-quiet wb-edit-close"
                  onClick={() => setEditOpen(false)}
                  type="button"
                >
                  Close
                </button>
              </div>
              <p className="wb-hint">
                Choose a heading or paragraph, then edit it here. The preview updates
                as you type. Nothing is saved until you choose Save changes.
              </p>
              {editableBlocks.length === 0 ? (
                <p className="wb-empty">No headings or paragraphs were found in this page.</p>
              ) : (
                <div className="wb-edit-layout">
                  <ul aria-label="Text blocks" className="wb-block-list">
                    {editableBlocks.map((block) => (
                      <li key={block.id}>
                        <button
                          aria-pressed={block.id === selectedBlockId}
                          className="wb-block"
                          onClick={() => chooseBlock(block)}
                          type="button"
                        >
                          <span className="wb-block-kind">{block.label}</span>
                          <span className="wb-block-text">
                            {block.text || 'Empty text'}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                  {activeBlock ? (
                    <div className="wb-block-editor">
                      <label htmlFor="wb-edit-text">
                        <span>Edit {activeBlock.label.toLowerCase()}</span>
                        <textarea
                          id="wb-edit-text"
                          maxLength={4000}
                          onChange={(event) => updateBlockText(event.target.value)}
                          rows={5}
                          value={editValue}
                        />
                      </label>
                      <p className="wb-hint">
                        This changes only the selected text in the page.
                      </p>
                    </div>
                  ) : (
                    <p className="wb-empty">Choose a text block to edit it.</p>
                  )}
                </div>
              )}
            </aside>
          </>
        )}
      </div>

      <section aria-labelledby="wb-sites-title" className="panel wb-sites-panel">
        <div className="panel-head">
          <div>
            <p className="eyebrow">Saved</p>
            <h2 className="panel-title" id="wb-sites-title">
              {isBuilder ? 'Your built sites' : 'Your sites'}
            </h2>
          </div>
          <span className="panel-tag">
            {listLoading ? 'Loading…' : `${sites.length} saved`}
          </span>
        </div>
        {listLoading ? (
          <p className="wb-empty">Reading your saved sites…</p>
        ) : sites.length === 0 ? (
          <p className="wb-empty-panel">
            No sites yet. Describe the first one above and choose Build site. Failed
            builds stay here as error cards so you can try them again.
          </p>
        ) : (
          <div className="wb-site-grid">
            {sites.map((site) => (
              <article
                aria-label={site.title}
                className={`wb-site-card${selectedId === site.id ? ' is-active' : ''}${
                  site.status === 'failed' ? ' is-failed' : ''
                }`}
                key={site.id}
              >
                {site.status === 'failed' ? (
                  <div aria-hidden="true" className="wb-thumb wb-thumb-failed">
                    <span className="wb-thumb-error">Build failed</span>
                  </div>
                ) : (
                  <div
                    aria-hidden="true"
                    className="wb-thumb"
                    data-tone={thumbnailTone(site)}
                  >
                    <span className="wb-thumb-nav" />
                    <span className="wb-thumb-hero" />
                    <span className="wb-thumb-cols">
                      <i />
                      <i />
                      <i />
                    </span>
                  </div>
                )}
                <div className="wb-site-copy">
                  <div className="wb-site-head">
                    <h3>{site.title}</h3>
                    <span
                      className={`wb-pill${
                        site.status === 'failed'
                          ? ' is-failed'
                          : site.published
                            ? ' is-published'
                            : ''
                      }`}
                    >
                      {statusLabel(site)}
                    </span>
                  </div>
                  <p className="wb-site-prompt">{site.prompt}</p>
                  <p className="wb-site-meta">
                    Updated {when(site.updated_at)}
                    {site.status === 'ready'
                      ? ` · ${[site.provider, site.model].filter(Boolean).join(' / ') || 'model'}`
                      : ''}
                  </p>
                  {site.status === 'failed' && (
                    <p className="wb-site-error">
                      {site.error || 'Nexus could not finish this site.'}
                    </p>
                  )}
                  <div className="wb-site-actions">
                    {site.status === 'ready' ? (
                      <button
                        aria-label={`Open ${site.title}`}
                        className="wb-btn wb-btn-quiet"
                        disabled={openingId === site.id || building}
                        onClick={() => void openSite(site.id)}
                        type="button"
                      >
                        {openingId === site.id ? 'Opening…' : 'Open'}
                      </button>
                    ) : (
                      <button
                        aria-label={`Try ${site.title} again`}
                        className="wb-btn wb-btn-quiet"
                        disabled={busyAction !== null || building}
                        onClick={() => void runBuild(site.prompt, null)}
                        type="button"
                      >
                        Try again
                      </button>
                    )}
                    <button
                      aria-label={`Duplicate ${site.title}`}
                      className="wb-btn wb-btn-quiet"
                      disabled={busyAction !== null || building}
                      onClick={() => void duplicateSite(site)}
                      type="button"
                    >
                      Duplicate
                    </button>
                    <button
                      aria-label={`Delete ${site.title}`}
                      className="wb-btn wb-btn-danger"
                      disabled={busyAction !== null || building}
                      onClick={() => void removeSite(site)}
                      type="button"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </section>
  )
}

