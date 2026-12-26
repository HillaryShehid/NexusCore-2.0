import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import BrowserActionsPanel from './BrowserActionsPanel'
import CloneWorkersPanel from './CloneWorkersPanel'
import RunsLessonsPanel from './RunsLessonsPanel'
import LocalAiPanel from './LocalAiPanel'
import SelfImprovementPanel from './SelfImprovementPanel'
import CostGuardPrompt from './CostGuardPrompt'
import JobsPanel from './JobsPanel'
import SiteLessonsList from './SiteLessonsList'
import SiteReviewPanel from './SiteReviewPanel'
import PageHeaderIcon from './PageHeaderIcon'
import {
  ApiError,
  addBuiltSiteWatch,
  buildBuiltSite,
  builtSitePublicUrl,
  checkBuiltSiteWatches,
  chooseSiteMergeConflict,
  connectBuiltSiteDomain,
  dismissSiteMerge,
  deleteBuiltSite,
  deleteBuiltSiteWatch,
  disconnectBuiltSiteDomain,
  duplicateBuiltSite,
  fixBuiltSiteChecklist,
  generateBuiltSiteImage,
  getBuiltSite,
  getBuiltSiteDomainStatus,
  getRouterPicker,
  listBuiltSites,
  publishBuiltSite,
  reviewBuiltSite,
  reviseBuiltSite,
  saveBuiltSite,
  unpublishBuiltSite,
  updateBuiltSiteWatch,
  updateBuiltSiteWorkerName,
  type BuiltSite,
  type BuiltSiteSummary,
  type RouterPicker,
  type RouterPickerModel,
  type SiteDomainResult,
  type SiteDomainStatus,
  type SiteWatch,
} from '../lib/api'
import {
  extractEditableText,
  extractSections,
  replaceEditableText,
  type EditableTextBlock,
} from '../lib/siteHtml'
import { useAuth } from '../lib/auth'
import { setOrbWork } from '../lib/orbState'
import { builderPage, websitesPage } from '../pages/destinations'
import { runSiteCheck, type SiteCheckResult } from '../lib/siteCheck'
import { runSiteReview } from '../lib/siteReview'
import '../styles/21-websites-builder.css'

type Device = 'desktop' | 'phone'
type BuildKind = 'site' | 'app'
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
    /sideways scroll|overflow|hidden|invisible|console error|low contrast|missing alt|missing label|dead anchor|dead button|dead form|dead link|did not change state|no working buttons|no button changed|no form submission|tabs did not|no working controls|interactive control|almost no rounded|no real visual|no motion|repeat the same layout|filler|purple|emoji|focus|teal primary|svg icon/i.test(
      line,
    ),
  )
}
type BusyAction =
  | 'save'
  | 'section'
  | 'image'
  | 'different'
  | 'followup'
  | 'publish'
  | 'unpublish'
  | 'rename'
  | 'duplicate'
  | 'delete'
  | 'checklist'
  | null

const PRESETS = [
  { id: 'product launch', label: 'Product launch' },
  { id: 'personal portfolio', label: 'Personal portfolio' },
  { id: 'restaurant', label: 'Restaurant' },
  { id: 'agency', label: 'Agency' },
] as const

const APP_PRESETS = [
  { id: 'quote calculator', label: 'Quote calculator' },
  { id: 'booking form', label: 'Booking form' },
  { id: 'task board', label: 'Task board' },
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'client portal', label: 'Client portal' },
  { id: 'inventory tracker', label: 'Inventory' },
] as const

const APP_WORD_PATTERN =
  /\b(?:apps?|web\s*apps?|applications?|tools?|dashboards?|portals?|calculators?|trackers?|planners?|inventory|kanban|task\s+boards?|booking\s+systems?|schedulers?|crm)\b/i
const FORM_WORD_PATTERN = /\bforms?\b/i
const SITE_WORD_PATTERN =
  /\b(?:websites?|web\s+sites?|landing\s+pages?|web\s+pages?|homepages?|portfolios?|brochures?)\b/i

function promptLooksLikeApp(value: string): boolean {
  return (
    APP_WORD_PATTERN.test(value) ||
    (FORM_WORD_PATTERN.test(value) && !SITE_WORD_PATTERN.test(value))
  )
}

const VIBES = [
  {
    id: 'editorial',
    label: 'Editorial',
    hint: 'Mood note only. The live 3D guide always leads: object, studio light, scroll camera.',
  },
  {
    id: 'award',
    label: '3D / award',
    hint: 'Mood note only. Every site is a live 3D object built from code and checked against the guide.',
  },
  {
    id: 'bold',
    label: 'Bold',
    hint: 'Mood note only. Bold type and rounded shapes still follow the live 3D guide.'
  },
  {
    id: 'clean',
    label: 'Clean',
    hint: 'Mood note only. Quiet spacing and rounded shapes still follow the live 3D guide.',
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
    kind: site.kind ?? 'site',
    vibe: site.vibe ?? 'editorial',
    preset: site.preset ?? null,
    reviewed: site.reviewed ?? false,
    review_changed: site.review_changed ?? false,
    published: site.published,
    slug: site.slug,
    published_at: site.published_at,
    publish_provider: site.publish_provider ?? '',
    worker_name: site.worker_name ?? '',
    worker_url: site.worker_url ?? '',
    publish_status: site.publish_status ?? '',
    publish_error: site.publish_error ?? null,
    last_published_at: site.last_published_at ?? null,
    custom_domain: site.custom_domain ?? '',
    domain_status: site.domain_status ?? '',
    domain_zone_id: site.domain_zone_id ?? '',
    domain_zone_name: site.domain_zone_name ?? '',
    domain_worker_domain_id: site.domain_worker_domain_id ?? '',
    domain_error: site.domain_error ?? null,
    domain_checked_at: site.domain_checked_at ?? null,
    domain_connected_at: site.domain_connected_at ?? null,
    domain_dns_records: site.domain_dns_records ?? [],
    watch_count: site.watch_count ?? site.watches?.length ?? 0,
    sale_watch_last_checked_at: site.sale_watch_last_checked_at ?? null,
    sale_watch_error: site.sale_watch_error ?? null,
    sale_watch_last_note: site.sale_watch_last_note ?? '',
    sale_watch_last_changed_at: site.sale_watch_last_changed_at ?? null,
    draft: site.draft ?? false,
    source_quote_id: site.source_quote_id ?? null,
    source_lead_id: site.source_lead_id ?? null,
    source_thread_id: site.source_thread_id ?? null,
    created_at: site.created_at,
    updated_at: site.updated_at,
  }
}

function primaryPublicUrl(site: BuiltSite | BuiltSiteSummary): string | null {
  if (!site.published) return null
  if (site.worker_url && site.publish_status === 'live') return site.worker_url
  if (site.slug) return builtSitePublicUrl(site.slug)
  return null
}

function domainStatusLabel(status: SiteDomainStatus): string {
  switch (status) {
    case 'live':
      return 'Live'
    case 'pending_dns':
      return 'Waiting for DNS'
    case 'failed':
      return 'Needs attention'
    case 'unpublished':
      return 'Paused'
    default:
      return 'Not connected'
  }
}

function deriveDomainInfo(site: BuiltSite): SiteDomainResult | null {
  const domain = site.custom_domain || ''
  if (!domain) return null
  const rawStatus = site.domain_status || 'pending_dns'
  const status: SiteDomainStatus =
    rawStatus === 'live' ||
    rawStatus === 'pending_dns' ||
    rawStatus === 'failed' ||
    rawStatus === 'unpublished'
      ? rawStatus
      : 'pending_dns'
  const workerHost = site.worker_name
    ? `${site.worker_name}.hilalinventions.workers.dev`
    : ''
  const stored = site.domain_dns_records ?? []
  const nameservers = stored
    .filter((record) => record.type.toUpperCase() === 'NS')
    .map((record) => record.target)
    .filter(Boolean)
  const records =
    stored.length > 0
      ? stored
      : status === 'pending_dns' && workerHost && !site.domain_zone_id
        ? [
            {
              type: 'CNAME',
              name: domain,
              target: workerHost,
              proxied: null,
              note: "Add this at the customer's domain registrar. Use @ if the registrar asks for the root name.",
            },
          ]
        : []
  const target = records[0]?.target ?? workerHost
  const pending = status === 'pending_dns' || status === 'failed'
  return {
    site_id: site.id,
    domain,
    status,
    connected: status === 'live',
    live_url: status === 'live' ? `https://${domain}` : null,
    worker_url:
      site.worker_url ?? (workerHost ? `https://${workerHost}` : null),
    zone_in_account: Boolean(site.domain_zone_id),
    dns_records: records,
    nameservers,
    instructions:
      pending && nameservers.length > 0
        ? `At the domain registrar, change the nameservers for ${domain} to: ${nameservers.join(', ')}. Press Check again after saving them.`
        : pending && target
          ? `At the domain registrar, add a CNAME record: name ${domain}, target ${target}. Cloudflare Workers custom domains need Cloudflare DNS, so if the CNAME does not load with HTTPS, add this domain in the Cloudflare dashboard for this account, then switch the registrar nameservers to the Cloudflare nameservers assigned there. Press Check again after either step; Nexus will attach the Worker custom domain automatically once the zone is active.`
          : null,
    customer_message:
      pending && nameservers.length > 0
        ? `To connect ${domain} to your website, change the nameservers at your domain registrar to ${nameservers.join(', ')}. Tell me when it is saved.`
        : pending && target
          ? `To connect ${domain} to your website, add this CNAME record at your domain registrar: ${domain} -> ${target}. If it does not load, I can send the two Cloudflare nameservers to use instead. Tell me when it is saved.`
          : null,
    message:
      status === 'live'
        ? 'Domain is connected.'
        : status === 'pending_dns'
          ? nameservers.length > 0
            ? 'Cloudflare has the zone, but its nameservers are not active yet. Update the registrar to the nameservers below, then press Check again.'
            : 'DNS is not pointing to your Worker yet. Add the record below, then press Check again.'
          : status === 'failed'
            ? site.domain_error || 'Cloudflare could not connect this domain yet.'
            : 'Publish the site again to bring this domain back online.',
    error: site.domain_error ?? null,
    checked_at: site.domain_checked_at ?? null,
  }
}

function publishFeedback(
  updated: BuiltSite,
  republished: boolean,
  kind: BuildKind = 'site',
): { notice: string; error: string | null } {
  const noun = kind === 'app' ? 'App' : 'Site'
  if (updated.publish_status === 'failed') {
    return {
      notice:
        'Published to the Render fallback link. Cloudflare Workers did not accept the deploy.',
      error:
        updated.publish_error ||
        `Cloudflare could not publish this ${kind} to Workers. The Render fallback link still works.`,
    }
  }
  if (updated.publish_provider === 'cloudflare_worker' && updated.worker_url) {
    return {
      notice: republished
        ? `${noun} republished. The Worker now serves the latest version.`
        : `${noun} published to Cloudflare Workers. The Worker link is live.`,
      error: null,
    }
  }
  return {
    notice: republished
      ? `${noun} republished. The public link now serves the latest version.`
      : `${noun} published. The public link is ready to share.`,
    error: null,
  }
}

function thumbnailTone(site: BuiltSiteSummary): string {
  let hash = 0
  for (const char of `${site.id}${site.title}`) {
    hash = (hash * 31 + char.charCodeAt(0)) % 997
  }
  return ['jade', 'clay', 'slate', 'moss'][hash % 4]
}

function draftSourceLabel(site: BuiltSiteSummary | BuiltSite): string {
  return site.source_lead_id ? 'Draft from Researcher' : 'Draft from quote'
}

function lockKindLabel(kind: string): string {
  if (kind === 'review') return 'A review pass'
  if (kind === 'rebuild') return 'A rebuild'
  return 'A revise job'
}

function lockEndsAt(value: string | null | undefined): string {
  if (!value) return 'a few minutes'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'a few minutes'
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function statusLabel(site: BuiltSiteSummary): string {
  if (site.draft) return draftSourceLabel(site)
  if (site.status === 'failed') return 'Failed'
  if (site.published) {
    return site.publish_status === 'failed' ? 'Fallback live' : 'Published'
  }
  return 'Ready'
}

type SiteBuilderProps = {
  mode: 'websites' | 'builder'
}

export default function SiteBuilder({ mode }: SiteBuilderProps) {
  const auth = useAuth()
  const isOwner = Boolean(auth.session.user?.is_admin || auth.session.user?.local)
  const [lessonsVersion, setLessonsVersion] = useState(0)
  const [sites, setSites] = useState<BuiltSiteSummary[]>([])
  const [listLoading, setListLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [selected, setSelected] = useState<BuiltSite | null>(null)
  const [savedHtml, setSavedHtml] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [openingId, setOpeningId] = useState<string | null>(null)
  const [prompt, setPrompt] = useState('')
  const [kind, setKind] = useState<BuildKind>('site')
  const [preset, setPreset] = useState<string | null>(null)
  const [vibe, setVibe] = useState<string>('editorial')
  const [picker, setPicker] = useState<RouterPicker | null>(null)
  const [pickerError, setPickerError] = useState<string | null>(null)
  const [selectedModel, setSelectedModel] = useState('')
  const [showAllModels, setShowAllModels] = useState(false)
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
  const [mergeBusy, setMergeBusy] = useState<string | null>(null)
  const [editorError, setEditorError] = useState<string | null>(null)
  const [costPrompt, setCostPrompt] = useState<{
    message: string
    action: 'publish' | 'republish' | 'domain'
    domain?: string
  } | null>(null)
  const [followup, setFollowup] = useState('')
  const [checking, setChecking] = useState(false)
  const [checkResult, setCheckResult] = useState<SiteCheckResult | null>(null)
  const [checkError, setCheckError] = useState<string | null>(null)
  const [checklistError, setChecklistError] = useState<string | null>(null)
  const [checklistBusy, setChecklistBusy] = useState(false)
  const [workerNameInput, setWorkerNameInput] = useState('')
  const [domainPanelOpen, setDomainPanelOpen] = useState(false)
  const [domainInput, setDomainInput] = useState('')
  const [domainBusy, setDomainBusy] = useState<'connect' | 'check' | 'remove' | null>(null)
  const [domainResult, setDomainResult] = useState<SiteDomainResult | null>(null)
  const [domainError, setDomainError] = useState<string | null>(null)
  const [watchNameInput, setWatchNameInput] = useState('')
  const [watchUrlInput, setWatchUrlInput] = useState('')
  const [watchBusy, setWatchBusy] = useState<'add' | 'edit' | 'remove' | 'check' | null>(null)
  const [watchError, setWatchError] = useState<string | null>(null)
  const [editingWatchId, setEditingWatchId] = useState<string | null>(null)
  const [editWatchName, setEditWatchName] = useState('')
  const [editWatchUrl, setEditWatchUrl] = useState('')
  const abortRef = useRef<AbortController | null>(null)
  const openTokenRef = useRef(0)
  const checkTokenRef = useRef(0)
  const kindTouchedRef = useRef(false)

  // Publish the real build and edit work to the shared orb store.
  useEffect(() => {
    if (building) {
      setOrbWork(
        'builder',
        buildStage === 'rendering'
          ? 'Reviewing the build'
          : buildStage === 'reviewing'
            ? 'Polishing the build'
            : 'Building a page',
      )
      return () => setOrbWork('builder', null)
    }
    if (busyAction) {
      setOrbWork('builder', 'Updating the page')
      return () => setOrbWork('builder', null)
    }
    setOrbWork('builder', null)
    return undefined
  }, [building, buildStage, busyAction])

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
      setChecklistError(null)
      setChecklistBusy(false)
      setReviewSummary(null)
      setWorkerNameInput(site.worker_name ?? '')
      setDomainPanelOpen(false)
      setDomainInput('')
      setDomainBusy(null)
      setDomainResult(null)
      setDomainError(null)
      setWatchNameInput('')
      setWatchUrlInput('')
      setWatchBusy(null)
      setWatchError(null)
      setEditingWatchId(null)
      setEditWatchName('')
      setEditWatchUrl('')
      checkTokenRef.current += 1
    },
    [],
  )

  const applyWatchSite = useCallback(
    (updated: BuiltSite) => {
      setSelected(updated)
      setSavedHtml(updated.html)
      setWorkerNameInput(updated.worker_name ?? '')
      upsertSummary(updated)
    },
    [upsertSummary],
  )

  const applyDomainResult = useCallback((result: SiteDomainResult) => {
    setDomainResult(result.status === 'none' ? null : result)
    const patch = {
      custom_domain: result.domain ?? '',
      domain_status: result.status === 'none' ? '' : result.status,
      domain_dns_records: result.dns_records,
      domain_error: result.error,
      domain_checked_at: result.checked_at,
      domain_connected_at: result.connected
        ? (result.checked_at ?? new Date().toISOString())
        : null,
    }
    setSelected((current) =>
      current && current.id === result.site_id ? { ...current, ...patch } : current,
    )
    setSites((current) =>
      current.map((item) =>
        item.id === result.site_id ? { ...item, ...patch } : item,
      ),
    )
  }, [])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const rows = await listBuiltSites()
        if (cancelled) return
        setSites(rows)
        setLoadError(null)
        const requestedId = new URLSearchParams(window.location.search).get('site')
        const preferred =
          (requestedId ? rows.find((item) => item.id === requestedId) : undefined) ??
          rows.find((item) => item.status === 'ready') ??
          rows[0]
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

  const loadPicker = useCallback(async () => {
    try {
      setPicker(await getRouterPicker())
      setPickerError(null)
    } catch (cause) {
      setPickerError(message(cause, 'Could not read the connected models.'))
    }
  }, [])

  useEffect(() => {
    void loadPicker()
  }, [loadPicker])

  async function saveCurrent(silent = false): Promise<BuiltSite | null> {
    if (!selected || selected.status !== 'ready') return selected
    if (selected.html === savedHtml) return selected
    const priorBusy = busyAction
    setBusyAction('save')
    setEditorError(null)
    try {
      const saved = await saveBuiltSite(selected.id, { html: selected.html })
      if (saved.lock?.active) {
        // The hand version stays in the editor. The server kept it as a
        // pending change beside the generated version; nothing is overwritten.
        const handHtml = selected.html
        setSelected({ ...saved, html: handHtml })
        setSavedHtml(saved.html)
        upsertSummary(saved)
        if (!silent) {
          setNotice(
            'Saved as a pending hand edit. It will merge when the running job ends, and your version is kept.',
          )
        }
        return { ...saved, html: handHtml }
      }
      setSelected(saved)
      setSavedHtml(saved.html)
      upsertSummary(saved)
      if (!silent) setNotice('Saved. The preview and published page now use this version.')
      return saved
    } catch (cause) {
      setEditorError(message(cause, 'Could not save this site.'))
      return null
    } finally {
      setBusyAction(priorBusy)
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

  async function runCheckFor(html: string, kindValue: BuildKind = 'site') {
    if (!html.trim()) return
    const token = ++checkTokenRef.current
    setChecking(true)
    setCheckError(null)
    try {
      const result =
        kindValue === 'app'
          ? await runSiteCheck(html, { kind: 'app' })
          : await runSiteCheck(html)
      if (token !== checkTokenRef.current) return
      setCheckResult(result)
    } catch (cause) {
      if (token !== checkTokenRef.current) return
      setCheckError(
        message(
          cause,
          kindValue === 'app'
            ? 'Could not check this app in the browser.'
            : 'Could not check this site in the browser.',
        ),
      )
    } finally {
      if (token === checkTokenRef.current) setChecking(false)
    }
  }

  function autoCheck(html: string, kindValue: BuildKind = 'site') {
    if (import.meta.env.MODE === 'test') return
    void runCheckFor(html, kindValue)
  }

  function handlePromptChange(value: string) {
    setPrompt(value)
    if (!kindTouchedRef.current) {
      setKind(promptLooksLikeApp(value) ? 'app' : 'site')
    }
  }

  function chooseKind(next: BuildKind) {
    kindTouchedRef.current = true
    setKind(next)
    setPreset(null)
  }

  async function selfReviewSite(
    draft: BuiltSite,
    signal: AbortSignal,
    requestedModel: string | null = null,
  ): Promise<{
    site: BuiltSite
    review: ReviewSummary | null
    note: string | null
  }> {
    if (draft.status !== 'ready' || !draft.html.trim()) {
      return { site: draft, review: null, note: null }
    }
    setBuildStage('rendering')
    const draftKind: BuildKind = draft.kind === 'app' ? 'app' : 'site'
    let capture: Awaited<ReturnType<typeof runSiteReview>> | null = null
    try {
      capture = await runSiteReview(
        draft.html,
        draftKind === 'app' ? { signal, kind: 'app' } : { signal },
      )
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
          model: requestedModel,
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
          const recapture = await runSiteReview(
            site.html,
            site.kind === 'app' ? { signal, kind: 'app' } : { signal },
          )
          if (!signal.aborted && auditNeedsSecondPass(recapture.audit.issues)) {
            const second = await reviewBuiltSite(
              draft.id,
              {
                audit: recapture.audit as unknown as Record<string, unknown>,
                screenshot: recapture.screenshot ?? null,
                model: requestedModel,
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

  async function runBuild(promptText: string, presetValue: string | null, draftId?: string) {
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
    const draftSite = draftId
      ? ((selected?.id === draftId ? selected : null) ??
        sites.find((item) => item.id === draftId) ??
        null)
      : null
    const sourceQuoteId = draftSite?.source_quote_id ?? null
    const sourceLeadId = draftSite?.source_lead_id ?? null
    const sourceThreadId = draftSite?.source_thread_id ?? null
    const buildKind: BuildKind = draftSite
      ? draftSite.kind === 'app'
        ? 'app'
        : 'site'
      : kind
    try {
      const created = await buildBuiltSite(
        {
          prompt: cleaned,
          kind: buildKind,
          preset: presetValue,
          vibe,
          ...(selectedModel ? { model: selectedModel } : {}),
          ...(sourceQuoteId ? { source_quote_id: sourceQuoteId } : {}),
          ...(sourceLeadId ? { source_lead_id: sourceLeadId } : {}),
          ...(sourceThreadId ? { source_thread_id: sourceThreadId } : {}),
        },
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
        kindTouchedRef.current = false
        if (controller.signal.aborted) {
          setNotice('The build had already finished, so it is saved below.')
        } else {
          setBuildError(
            created.error ||
              `Nexus could not build that ${buildKind === 'app' ? 'app' : 'site'}.`,
          )
        }
        return
      }

      const reviewed = await selfReviewSite(
        created,
        controller.signal,
        selectedModel || null,
      )
      if (abortRef.current === controller) abortRef.current = null
      const finalSite = reviewed.site
      setBuilding(false)
      setBuildStage(null)
      upsertSummary(created)
      upsertSummary(finalSite)
      showSite(finalSite)
      if (draftId) {
        try {
          await deleteBuiltSite(draftId)
          setSites((current) => current.filter((item) => item.id !== draftId))
        } catch {
          // The finished site is saved; a leftover draft can be deleted by hand.
        }
      }
      setPrompt('')
      setPreset(null)
      kindTouchedRef.current = false
      const builtNoun = finalSite.kind === 'app' ? 'App' : 'Site'
      if (controller.signal.aborted) {
        setNotice('The build had already finished, so it is saved below.')
        autoCheck(finalSite.html, finalSite.kind === 'app' ? 'app' : 'site')
        return
      }
      if (reviewed.review) {
        setReviewSummary(reviewed.review)
        setNotice(
          reviewed.review.changed
            ? `${builtNoun} built, reviewed at 1440px and 390px, and polished.`
            : `${builtNoun} built and reviewed at 1440px and 390px.`,
        )
      } else if (reviewed.note) {
        setNotice(`${builtNoun} built. ${reviewed.note}`)
      } else {
        setNotice(
          `${builtNoun} built. Edit the text or ask for a change, then save.`,
        )
      }
      autoCheck(finalSite.html, finalSite.kind === 'app' ? 'app' : 'site')
    } catch (cause) {
      if (abortRef.current === controller) abortRef.current = null
      setBuilding(false)
      setBuildStage(null)
      if (isAbort(cause) || controller.signal.aborted) {
        setNotice('Build cancelled.')
        return
      }
      setBuildError(
        message(
          cause,
          `Nexus could not build that ${buildKind === 'app' ? 'app' : 'site'}.`,
        ),
      )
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
    if (!selected || selected.status !== 'ready') return
    if (busyAction && busyAction !== 'save' && !selected.lock?.active) return
    await saveCurrent(false)
  }

  async function handleConflictChoice(blockId: string, choice: 'hand' | 'generated') {
    if (!selected) return
    setMergeBusy(`${blockId}-${choice}`)
    setEditorError(null)
    try {
      const updated = await chooseSiteMergeConflict(selected.id, {
        block_id: blockId,
        choice,
      })
      setSelected(updated)
      setSavedHtml(updated.html)
      upsertSummary(updated)
      setNotice(
        choice === 'hand'
          ? 'Kept your hand edit for that block.'
          : 'Used the generated text for that block.',
      )
    } catch (cause) {
      setEditorError(message(cause, 'Could not save that conflict choice.'))
    } finally {
      setMergeBusy(null)
    }
  }

  async function handleDismissMerge() {
    if (!selected) return
    setMergeBusy('dismiss')
    setEditorError(null)
    try {
      const updated = await dismissSiteMerge(selected.id)
      setSelected(updated)
      setSavedHtml(updated.html)
      upsertSummary(updated)
    } catch (cause) {
      setEditorError(message(cause, 'Could not close the merge summary.'))
    } finally {
      setMergeBusy(null)
    }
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
    // Show the lock right away; the server confirms it and the real expiry.
    setSelected((current) =>
      current && current.id === latest.id
        ? {
            ...current,
            lock: current.lock ?? {
              active: true,
              kind: 'revise',
              actor: 'You',
              started_at: new Date().toISOString(),
              expires_at: new Date(Date.now() + 10 * 60 * 1000).toISOString(),
            },
          }
        : current,
    )
    try {
      const updated = await reviseBuiltSite(
        latest.id,
        reviseMode === 'section'
          ? { mode: 'section', section: sectionKey, model: selectedModel || null }
          : reviseMode === 'followup'
            ? { mode: 'followup', instruction, model: selectedModel || null }
            : { mode: 'different', model: selectedModel || null },
      )
      let finalSite = updated
      let review: ReviewSummary | null = null
      let reviewNote: string | null = null
      if (updated.status === 'ready') {
        setBuilding(true)
        const controller = new AbortController()
        abortRef.current = controller
        try {
          const reviewed = await selfReviewSite(
            updated,
            controller.signal,
            selectedModel || null,
          )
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
            : reviewNote
              ? `Applied “${instruction}”. ${reviewNote}`
              : `Applied “${instruction}”. The preview shows the new version.`,
        )
      } else if (reviseMode === 'section') {
        setNotice(
          review?.changed
            ? `Regenerated “${sectionKey}” and polished it after review.`
            : reviewNote
              ? `Regenerated “${sectionKey}”. ${reviewNote}`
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
      autoCheck(finalSite.html, finalSite.kind === 'app' ? 'app' : 'site')
    } catch (cause) {
      setSelected((current) =>
        current && current.id === latest.id ? { ...current, lock: null } : current,
      )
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

  async function handleGenerateImage() {
    if (!selected || selected.status !== 'ready' || busyAction || building) return
    if (selected.kind === 'app') return
    let latest = selected
    if (dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
      latest = saved
    }
    const section = sectionKey || 'hero'
    setBusyAction('image')
    setEditorError(null)
    setNotice(null)
    try {
      const result = await generateBuiltSiteImage(latest.id, {
        section,
        insert: true,
      })
      showSite(result.site)
      upsertSummary(result.site)
      setNotice(
        `Generated a real photo for the ${section} section. ${result.count} of ${result.limit} images used.`,
      )
      autoCheck(result.site.html, 'site')
    } catch (cause) {
      setEditorError(
        message(cause, 'Nexus could not generate an image for this section.'),
      )
    } finally {
      setBusyAction(null)
    }
  }

  async function handleFixChecklist() {
    if (!selected || selected.status !== 'ready' || busyAction || building || checklistBusy) {
      return
    }
    setChecklistBusy(true)
    setBusyAction('checklist')
    setChecklistError(null)
    setNotice(null)
    try {
      const result = await fixBuiltSiteChecklist(selected.id)
      setSelected(result.site)
      setSavedHtml(result.site.html)
      setWorkerNameInput(result.site.worker_name ?? '')
      upsertSummary(result.site)
      const remaining = result.remaining_required.length + result.remaining_recommended.length
      if (result.fixed_ids.length > 0) {
        setNotice(
          `Fixed ${result.fixed_ids.length} safe checklist gap${result.fixed_ids.length === 1 ? '' : 's'}.` +
            (remaining > 0
              ? ` ${remaining} gap${remaining === 1 ? '' : 's'} still need your OK.`
              : ' This build now passes every checklist point.'),
        )
      } else {
        setNotice(
          remaining > 0
            ? 'No safe gap could be fixed automatically. The remaining gaps need your OK.'
            : 'No safe gaps to fix. The checklist already passes.',
        )
      }
    } catch (cause) {
      setChecklistError(message(cause, 'Nexus could not fix the checklist gaps.'))
    } finally {
      setChecklistBusy(false)
      setBusyAction(null)
    }
  }

  async function handlePublishToggle(approveCost: boolean = false) {
    if (!selected || selected.status !== 'ready' || busyAction || building) return
    let latest = selected
    if (dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
      latest = saved
    }
    if (!latest.published && !latest.owner_approved) {
      setEditorError(
        'Waiting for your OK. The owner must approve this site before it can publish.',
      )
      return
    }
    const action = latest.published ? 'unpublish' : 'publish'
    setBusyAction(action)
    setEditorError(null)
    setNotice(null)
    setCostPrompt(null)
    try {
      const updated = latest.published
        ? await unpublishBuiltSite(latest.id)
        : await publishBuiltSite(latest.id, approveCost)
      setSelected(updated)
      setSavedHtml(updated.html)
      setWorkerNameInput(updated.worker_name ?? '')
      setDomainResult(null)
      upsertSummary(updated)
      if (latest.published) {
        setNotice(
          `${latest.kind === 'app' ? 'App' : 'Site'} unpublished. The public link no longer works.`,
        )
      } else {
        const feedback = publishFeedback(
          updated,
          false,
          updated.kind === 'app' ? 'app' : 'site',
        )
        setNotice(
          updated.cost?.line ? `${feedback.notice} ${updated.cost.line}.` : feedback.notice,
        )
        setEditorError(feedback.error)
      }
    } catch (cause) {
      if (!approveCost && !latest.published && cause instanceof ApiError && cause.code === 'cost_guard') {
        setEditorError(null)
        setCostPrompt({ message: cause.message, action: 'publish' })
        return
      }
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

  async function handleRepublish(approveCost: boolean = false) {
    if (!selected || selected.status !== 'ready' || busyAction || building) return
    let latest = selected
    if (dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
      latest = saved
    }
    if (!latest.owner_approved) {
      setEditorError(
        'Waiting for your OK. The owner must approve this site before it can republish it.',
      )
      return
    }
    setBusyAction('publish')
    setEditorError(null)
    setNotice(null)
    setCostPrompt(null)
    try {
      const updated = await publishBuiltSite(latest.id, approveCost)
      setSelected(updated)
      setSavedHtml(updated.html)
      setWorkerNameInput(updated.worker_name ?? '')
      setDomainResult(null)
      upsertSummary(updated)
      const feedback = publishFeedback(
        updated,
        true,
        updated.kind === 'app' ? 'app' : 'site',
      )
      setNotice(
        updated.cost?.line ? `${feedback.notice} ${updated.cost.line}.` : feedback.notice,
      )
      setEditorError(feedback.error)
    } catch (cause) {
      if (!approveCost && cause instanceof ApiError && cause.code === 'cost_guard') {
        setEditorError(null)
        setCostPrompt({ message: cause.message, action: 'republish' })
        return
      }
      setEditorError(message(cause, 'Could not republish this site.'))
    } finally {
      setBusyAction(null)
    }
  }

  async function copyText(value: string, label: string) {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard is not available.')
      }
      await navigator.clipboard.writeText(value)
      setNotice(`${label} copied.`)
    } catch {
      setNotice(
        `Clipboard is not available here. Select the ${label.toLowerCase()} and copy it.`,
      )
    }
  }

  async function copyPublicLink() {
    if (!selected) return
    const url = primaryPublicUrl(selected)
    if (!url) return
    await copyText(url, 'Public link')
  }

  async function handleSaveWorkerName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || selected.status !== 'ready' || busyAction || building) return
    let latest = selected
    if (dirty) {
      const saved = await saveCurrent(true)
      if (!saved) return
      latest = saved
    }
    const name = workerNameInput.trim().toLowerCase()
    if (!name) {
      setEditorError('Enter a worker name first.')
      return
    }
    setBusyAction('rename')
    setEditorError(null)
    setNotice(null)
    try {
      const updated = await updateBuiltSiteWorkerName(latest.id, name)
      setSelected(updated)
      setSavedHtml(updated.html)
      setWorkerNameInput(updated.worker_name ?? '')
      setDomainResult(null)
      upsertSummary(updated)
      setNotice(
        updated.published && updated.publish_provider === 'cloudflare_worker'
          ? 'Worker name saved. The live Worker and custom domain were updated.'
          : 'Worker name saved. It will be used next time you publish.',
      )
    } catch (cause) {
      setEditorError(message(cause, 'Could not save that worker name.'))
    } finally {
      setBusyAction(null)
    }
  }

  async function handleConnectDomain(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || selected.status !== 'ready' || busyAction || building || domainBusy) {
      return
    }
    const domain = domainInput.trim()
    if (!domain) {
      setDomainError('Enter a customer domain, like shopname.ca.')
      return
    }
    await connectDomain(domain, false)
  }

  async function connectDomain(domain: string, approveCost: boolean = false) {
    if (!selected || selected.status !== 'ready' || busyAction || building || domainBusy) {
      return
    }
    setDomainBusy('connect')
    setDomainError(null)
    setEditorError(null)
    setNotice(null)
    setCostPrompt(null)
    try {
      const result = await connectBuiltSiteDomain(selected.id, domain, approveCost)
      applyDomainResult(result)
      setDomainInput('')
      setDomainPanelOpen(true)
      const baseNotice =
        result.status === 'live'
          ? `Domain ${result.domain ?? domain} is live.`
          : result.message || 'Add the DNS record below, then press Check again.'
      setNotice(
        result.cost?.line ? `${baseNotice} ${result.cost.line}.` : baseNotice,
      )
    } catch (cause) {
      if (!approveCost && cause instanceof ApiError && cause.code === 'cost_guard') {
        setDomainError(null)
        setCostPrompt({ message: cause.message, action: 'domain', domain })
        return
      }
      setDomainError(message(cause, 'Could not connect that domain.'))
    } finally {
      setDomainBusy(null)
    }
  }

  async function handleCheckDomain() {
    if (!selected || domainBusy) return
    setDomainBusy('check')
    setDomainError(null)
    setNotice(null)
    try {
      const result = await getBuiltSiteDomainStatus(selected.id)
      applyDomainResult(result)
      setNotice(
        result.status === 'live'
          ? `Domain ${result.domain ?? selected.custom_domain} is live.`
          : result.message || 'Still waiting for DNS. Add the record and try again.',
      )
    } catch (cause) {
      setDomainError(message(cause, 'Could not check that domain.'))
    } finally {
      setDomainBusy(null)
    }
  }

  async function handleRemoveDomain() {
    if (!selected || domainBusy) return
    const domain = selected.custom_domain || 'this custom domain'
    if (!window.confirm(`Remove the custom domain ${domain}?`)) return
    setDomainBusy('remove')
    setDomainError(null)
    setNotice(null)
    try {
      const result = await disconnectBuiltSiteDomain(selected.id)
      applyDomainResult(result)
      setDomainPanelOpen(false)
      setNotice('Custom domain removed.')
    } catch (cause) {
      setDomainError(message(cause, 'Could not remove that domain.'))
    } finally {
      setDomainBusy(null)
    }
  }

  async function saveBeforeWatch(): Promise<BuiltSite | null> {
    if (!selected || selected.status !== 'ready') return null
    if (!dirty) return selected
    return await saveCurrent(true)
  }

  async function handleAddWatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || selected.status !== 'ready' || watchBusy || busyAction || building) {
      return
    }
    const url = watchUrlInput.trim()
    if (!url) {
      setWatchError('Add a product URL first.')
      return
    }
    const latest = await saveBeforeWatch()
    if (!latest) return
    setWatchBusy('add')
    setWatchError(null)
    setNotice(null)
    try {
      const updated = await addBuiltSiteWatch(latest.id, {
        name: watchNameInput.trim() || undefined,
        url,
      })
      applyWatchSite(updated)
      setWatchNameInput('')
      setWatchUrlInput('')
      setNotice('Product added to sale watch.')
    } catch (cause) {
      setWatchError(message(cause, 'Could not add that product.'))
    } finally {
      setWatchBusy(null)
    }
  }

  function startEditWatch(watch: SiteWatch) {
    setEditingWatchId(watch.id)
    setEditWatchName(watch.name)
    setEditWatchUrl(watch.url)
    setWatchError(null)
  }

  function cancelEditWatch() {
    setEditingWatchId(null)
    setEditWatchName('')
    setEditWatchUrl('')
    setWatchError(null)
  }

  async function handleSaveWatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (
      !selected ||
      selected.status !== 'ready' ||
      !editingWatchId ||
      watchBusy ||
      busyAction ||
      building
    ) {
      return
    }
    const url = editWatchUrl.trim()
    if (!url) {
      setWatchError('Add a product URL first.')
      return
    }
    const latest = await saveBeforeWatch()
    if (!latest) return
    setWatchBusy('edit')
    setWatchError(null)
    setNotice(null)
    try {
      const updated = await updateBuiltSiteWatch(latest.id, editingWatchId, {
        name: editWatchName.trim() || undefined,
        url,
      })
      applyWatchSite(updated)
      setEditingWatchId(null)
      setEditWatchName('')
      setEditWatchUrl('')
      setNotice('Watched product updated.')
    } catch (cause) {
      setWatchError(message(cause, 'Could not update that product.'))
    } finally {
      setWatchBusy(null)
    }
  }

  async function handleRemoveWatch(watch: SiteWatch) {
    if (!selected || watchBusy || busyAction || building) return
    if (!window.confirm(`Remove ${watch.name} from sale watch?`)) return
    const latest = await saveBeforeWatch()
    if (!latest) return
    setWatchBusy('remove')
    setWatchError(null)
    setNotice(null)
    try {
      const updated = await deleteBuiltSiteWatch(latest.id, watch.id)
      applyWatchSite(updated)
      if (editingWatchId === watch.id) {
        setEditingWatchId(null)
        setEditWatchName('')
        setEditWatchUrl('')
      }
      setNotice('Watched product removed.')
    } catch (cause) {
      setWatchError(message(cause, 'Could not remove that product.'))
    } finally {
      setWatchBusy(null)
    }
  }

  async function handleCheckWatches() {
    if (!selected || selected.status !== 'ready' || watchBusy || busyAction || building) {
      return
    }
    const latest = await saveBeforeWatch()
    if (!latest) return
    setWatchBusy('check')
    setWatchError(null)
    setNotice(null)
    try {
      const result = await checkBuiltSiteWatches(latest.id)
      applyWatchSite(result.site)
      setNotice(result.message)
    } catch (cause) {
      setWatchError(message(cause, 'Could not check watched products.'))
    } finally {
      setWatchBusy(null)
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

  const renderUrl =
    selected?.published && selected.slug ? builtSitePublicUrl(selected.slug) : null
  const workerLiveUrl =
    selected?.published && selected.worker_url && selected.publish_status === 'live'
      ? selected.worker_url
      : null
  const primaryUrl = workerLiveUrl ?? renderUrl
  const domainLiveUrl =
    selected?.published && selected.custom_domain && selected.domain_status === 'live'
      ? `https://${selected.custom_domain}`
      : null
  const domainInfo = selected
    ? domainResult && domainResult.site_id === selected.id
      ? domainResult.domain
        ? domainResult
        : null
      : deriveDomainInfo(selected)
    : null
  const watches = selected?.watches ?? []
  const watchChanges = selected?.watch_changes ?? []
  const isBuilder = mode === 'builder'
  const titleId = isBuilder ? 'builder-title' : 'websites-title'
  const pickerProviders = picker?.providers ?? []
  const activePickerProvider =
    pickerProviders.find((provider) =>
      provider.models.some((item) => item.id === selectedModel),
    ) ??
    pickerProviders.find((provider) => provider.id === 'freellmapi') ??
    pickerProviders[0] ??
    null
  const activePickerModels: RouterPickerModel[] =
    activePickerProvider?.models ?? picker?.models ?? []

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
              ? 'Real site and app build · live preview · publish'
              : 'Live preview · saved to your account'}
          </span>
        </div>
        <p className="section-lede">
          {isBuilder
            ? 'Describe a website or app in plain words. Nexus builds the real HTML, CSS and JavaScript through NexusRoute, shows it in a live preview, tests the main controls, and lets you ask for changes. Check it, save it, and publish a public link.'
            : 'Describe a website or app in plain words. Nexus writes a complete page or working app with real copy and styling through NexusRoute. Preview it, edit the text, make a section different, then publish a public link when it feels right.'}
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
            <p className="eyebrow">New site or app</p>
            <h2 className="panel-title" id="wb-build-title">
              What should Nexus build?
            </h2>
          </div>
          <span className="panel-tag">Real HTML, CSS and JavaScript</span>
        </div>
        <form onSubmit={submitBuild}>
          <fieldset className="wb-presets wb-kind-picker">
            <legend>Build type</legend>
            <div className="wb-preset-row">
              <button
                aria-pressed={kind === 'site'}
                className="wb-preset wb-kind-option"
                onClick={() => chooseKind('site')}
                type="button"
              >
                Site
              </button>
              <button
                aria-pressed={kind === 'app'}
                className="wb-preset wb-kind-option"
                onClick={() => chooseKind('app')}
                type="button"
              >
                App
              </button>
            </div>
            <p className="wb-vibe-hint">
              {kind === 'app'
                ? 'A working single-page app: calculator, form, board, dashboard or portal. App prompts switch this picker automatically.'
                : 'A live 3D site built from code, directed by the scroll and checked against your guide. Prompts about an app, tool, dashboard, form or portal switch this picker automatically.'}
            </p>
          </fieldset>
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
            <legend>{kind === 'app' ? 'App type' : 'Optional starting point'}</legend>
            <div className="wb-preset-row">
              {(kind === 'app' ? APP_PRESETS : PRESETS).map((item) => (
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
            {kind === 'site' && (
              <p className="wb-vibe-hint">
                Only a loose starting point. Nexus replaces it with original live 3D code and
                checks every build against the guide before it can be done or published.
              </p>
            )}
          </fieldset>
          <fieldset className="wb-presets wb-model-picker">
            <legend>Coding model</legend>
            <div className="wb-model-row">
              <select
                aria-label="Coding model"
                onChange={(event) => setSelectedModel(event.target.value)}
                value={selectedModel}
              >
                <option value="">Auto — best coding model for the task</option>
                {pickerProviders.map((provider) => (
                  <optgroup
                    key={provider.id}
                    label={`${provider.name} (${provider.model_count})`}
                  >
                    {provider.models.map((item) => (
                      <option key={`${provider.id}:${item.id}`} value={item.id}>
                        {item.id}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
              <button
                aria-expanded={showAllModels}
                className="wb-btn wb-btn-quiet"
                onClick={() => setShowAllModels((current) => !current)}
                type="button"
              >
                {showAllModels
                  ? 'Hide all models'
                  : `Show all ${activePickerProvider?.model_count ?? picker?.total_models ?? 0} models from ${activePickerProvider?.name ?? 'this key'}`}
              </button>
            </div>
            {pickerError && <p className="wb-hint">{pickerError}</p>}
            {!picker && !pickerError && (
              <p className="wb-hint">Reading connected models…</p>
            )}
            {picker && !picker.total_models && (
              <p className="wb-hint">
                Connect a provider in NexusRoute to pick a model. Auto still routes through
                the best connected model.
              </p>
            )}
            {showAllModels && activePickerModels.length > 0 && (
              <div
                aria-label={`All models from ${activePickerProvider?.name ?? 'this key'}`}
                className="wb-model-all"
              >
                {activePickerModels.map((item) => (
                  <button
                    aria-pressed={selectedModel === item.id}
                    className={`wb-model-option${selectedModel === item.id ? ' is-active' : ''}`}
                    key={`${item.provider}:${item.id}`}
                    onClick={() => setSelectedModel(item.id)}
                    type="button"
                  >
                    {item.id}
                  </button>
                ))}
              </div>
            )}
            <p className="wb-hint">
              Auto picks the best connected coding model for each step. Choose a model to
              force it for the build, review and changes.
            </p>
          </fieldset>
          <label className="field wb-prompt-field" htmlFor="wb-prompt">
            <span>{kind === 'app' ? 'Describe the app' : 'Describe the website'}</span>
            <textarea
              id="wb-prompt"
              maxLength={4000}
              onChange={(event) => handlePromptChange(event.target.value)}
              placeholder={
                kind === 'app'
                  ? 'A quote calculator for a Toronto moving company with itemised pricing, a booking form for a dog groomer, or a task board for a small studio.'
                  : "A warm landing page for a neighborhood coffee roastery with a hero, this week's menu, wholesale pricing and visit details."
              }
              rows={4}
              value={prompt}
            />
          </label>
          <div className="wb-prompt-foot">
            <p className="wb-hint">
              {kind === 'app'
                ? 'Nexus builds a working app with real controls, sample data and saved state. After writing, it renders at 1440px and 390px, clicks the main controls, looks at the screenshots and fixes weak spots before showing the result.'
                : 'Nexus picks real type, one accent, custom section layouts and art. After writing, it renders at 1440px and 390px, looks at the screenshots and fixes weak spots before showing the result.'}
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
                {building
                  ? 'Building…'
                  : kind === 'app'
                    ? 'Build app'
                    : 'Build site'}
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

      {isBuilder && <JobsPanel scope="builder" />}
      {isBuilder && <BrowserActionsPanel isOwner={isOwner} />}

      {isBuilder && isOwner && <CloneWorkersPanel />}
      {isBuilder && isOwner && <RunsLessonsPanel />}
      {isBuilder && isOwner && <LocalAiPanel />}
      {isBuilder && isOwner && <SelfImprovementPanel />}

      {isBuilder && isOwner && <SiteLessonsList refreshKey={lessonsVersion} />}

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
                      ? kind === 'app'
                        ? 'Reviewing screenshots and testing controls…'
                        : 'Reviewing screenshots and fixing weak spots…'
                      : kind === 'app'
                        ? 'Writing your app…'
                        : 'Writing your site…'}
                </h2>
                <p className="wb-meta">
                  {buildStage === 'rendering'
                    ? `Nexus renders the real ${kind === 'app' ? 'app' : 'site'} in hidden 1440px and 390px browsers and takes screenshots.`
                    : buildStage === 'reviewing'
                      ? kind === 'app'
                        ? 'Nexus clicks the main buttons, tabs and forms, looks at the screenshots and browser audit, then fixes dead controls and weak spots.'
                        : 'Nexus looks at the screenshots and browser audit, then polishes layout, type and copy.'
                      : `Nexus is planning the ${kind === 'app' ? 'app layout, working controls, sample data and styles' : 'layout, copy, type and art'} through NexusRoute.`}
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
                <p className="eyebrow">
                  {selected.draft ? draftSourceLabel(selected) : 'Build failed'}
                </p>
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
                {selected.draft
                  ? selected.source_lead_id
                    ? selected.kind === 'app'
                      ? 'Nexus started this app draft from a Researcher lead. Build it to finish the app, then review and publish it.'
                      : 'Nexus started this draft from a Researcher lead. Build it to finish the site, then review and publish it.'
                    : selected.kind === 'app'
                      ? 'Nexus started this app draft from a quote request. Build it to finish the app, then review and publish it.'
                      : 'Nexus started this draft from a quote request. Build it to finish the site, then review and publish it.'
                  : 'There is no preview for a failed build. The prompt is kept so you can try again after checking NexusRoute.'}
              </p>
              {(selected.source_quote_id ||
                selected.source_lead_id ||
                selected.source_thread_id) && (
                <p className="wb-hint">
                  {selected.source_quote_id && (
                    <a
                      className="inline-link"
                      href={`/business#quote-${selected.source_quote_id}`}
                    >
                      Open quote
                    </a>
                  )}
                  {selected.source_quote_id &&
                  (selected.source_lead_id || selected.source_thread_id)
                    ? ' · '
                    : ''}
                  {selected.source_lead_id && (
                    <a
                      className="inline-link"
                      href={`/business#lead-${selected.source_lead_id}`}
                    >
                      Open Researcher lead
                    </a>
                  )}
                  {selected.source_lead_id && selected.source_thread_id ? ' · ' : ''}
                  {selected.source_thread_id && (
                    <a
                      className="inline-link"
                      href={`/email?thread=${encodeURIComponent(selected.source_thread_id)}`}
                    >
                      Open email thread
                    </a>
                  )}
                </p>
              )}
              <blockquote className="wb-failed-prompt">{selected.prompt}</blockquote>
              <div className="wb-action-row">
                <button
                  className="wb-btn wb-btn-primary"
                  disabled={busyAction !== null || building}
                  onClick={() =>
                    void runBuild(selected.prompt, null, selected.draft ? selected.id : undefined)
                  }
                  type="button"
                >
                  {selected.draft
                    ? selected.kind === 'app'
                      ? 'Build this app'
                      : 'Build this site'
                    : 'Try again'}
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
              {(selected.lock?.active || selected.merge) && (
                <div
                  className={`wb-work-lock${selected.lock?.active ? '' : ' is-merge'}`}
                  role="status"
                >
                  {selected.lock?.active && (
                    <>
                      <div className="wb-work-lock-head">
                        <strong>{lockKindLabel(selected.lock.kind)} is running on this site</strong>
                        <span className="wb-work-pill">Locked</span>
                      </div>
                      <p>
                        Started by {selected.lock.actor}. The lock ends on its own at{' '}
                        {lockEndsAt(selected.lock.expires_at)} if the job dies. Hand edits are
                        still allowed: a save is kept as a pending change and shown beside the
                        generated version, never overwritten silently.
                      </p>
                      {selected.pending_edit && (
                        <div className="wb-pending-compare">
                          <p>
                            Pending hand edit saved {selected.pending_edit.saved_at
                              ? `at ${new Date(selected.pending_edit.saved_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
                              : 'now'}
                            . Your version is on the left; the generated version is on the right.
                          </p>
                          {(() => {
                            const handBlocks = extractEditableText(selected.pending_edit.html)
                            const generated = new Map(
                              extractEditableText(selected.html).map((block) => [block.id, block]),
                            )
                            const changed = handBlocks.filter(
                              (block) => block.text !== (generated.get(block.id)?.text ?? ''),
                            )
                            if (changed.length === 0) {
                              return (
                                <p>Your pending edit is saved. No block differs from the generated version yet.</p>
                              )
                            }
                            return changed.slice(0, 8).map((block) => (
                              <div className="wb-pending-row" key={block.id}>
                                <strong>{block.label}</strong>
                                <div className="wb-pending-pair">
                                  <div className="wb-pending-side is-hand">
                                    <small>Your hand edit</small>
                                    {block.text || 'Empty'}
                                  </div>
                                  <div className="wb-pending-side is-generated">
                                    <small>Generated version</small>
                                    {generated.get(block.id)?.text || 'Empty'}
                                  </div>
                                </div>
                              </div>
                            ))
                          })()}
                        </div>
                      )}
                    </>
                  )}
                  {selected.merge && (
                    <>
                      <div className="wb-work-lock-head">
                        <strong>The job ended and the site was merged</strong>
                        <span className="wb-work-pill">Merge result</span>
                      </div>
                      <p>{selected.merge.note}</p>
                      {selected.merge.merged.length > 0 && (
                        <ul className="wb-merge-list">
                          {selected.merge.merged.slice(0, 20).map((item, index) => (
                            <li key={`${item.block_id}-${index}`}>
                              <strong>{item.label || item.block_id}</strong>
                              <span>{item.reason}</span>
                              <span>{item.text.slice(0, 140)}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                      {selected.merge.conflicts.map((conflict) => (
                        <div className="wb-conflict-card" key={conflict.block_id}>
                          <strong>{conflict.label || conflict.block_id} has a conflict</strong>
                          <small>
                            Both sides changed this block. Your hand edit is kept unless you pick
                            the generated version.
                          </small>
                          <div className="wb-pending-pair">
                            <div className="wb-pending-side is-hand">
                              <small>
                                Your hand edit{conflict.chosen === 'hand' ? ' · selected' : ''}
                              </small>
                              {conflict.hand || 'Empty'}
                            </div>
                            <div className="wb-pending-side is-generated">
                              <small>
                                Generated{conflict.chosen === 'generated' ? ' · selected' : ''}
                              </small>
                              {conflict.generated || 'Empty'}
                            </div>
                          </div>
                          <div className="wb-conflict-actions">
                            <button
                              className={`wb-btn wb-btn-quiet${conflict.chosen === 'hand' ? ' is-chosen' : ''}`}
                              disabled={mergeBusy !== null}
                              onClick={() => void handleConflictChoice(conflict.block_id, 'hand')}
                              type="button"
                            >
                              {mergeBusy === `${conflict.block_id}-hand`
                                ? 'Saving…'
                                : 'Keep my edit'}
                            </button>
                            <button
                              className={`wb-btn wb-btn-quiet${conflict.chosen === 'generated' ? ' is-chosen' : ''}`}
                              disabled={mergeBusy !== null}
                              onClick={() => void handleConflictChoice(conflict.block_id, 'generated')}
                              type="button"
                            >
                              {mergeBusy === `${conflict.block_id}-generated`
                                ? 'Saving…'
                                : 'Use generated'}
                            </button>
                          </div>
                        </div>
                      ))}
                      <div className="wb-work-merge-foot">
                        <span>
                          {selected.merge.conflicts.length > 0
                            ? 'Pick a side for each conflict above.'
                            : 'No conflicts. Every hand edit is safe.'}
                        </span>
                        <button
                          className="wb-btn wb-btn-quiet"
                          disabled={mergeBusy !== null}
                          onClick={() => void handleDismissMerge()}
                          type="button"
                        >
                          {mergeBusy === 'dismiss' ? 'Closing…' : 'Dismiss summary'}
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}
              <div className="wb-preview-head">
                <div className="wb-preview-title-wrap">
                  <p className="eyebrow">Live preview</p>
                  <div className="wb-preview-title-line">
                    <h2 className="panel-title" id="wb-preview-title">
                      {selected.title}
                    </h2>
                    <span
                      className={`wb-kind-badge${selected.kind === 'app' ? ' is-app' : ''}`}
                    >
                      {selected.kind === 'app' ? 'App' : 'Site'}
                    </span>
                  </div>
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
                    onClick={() =>
                      void runCheckFor(
                        selected.html,
                        selected.kind === 'app' ? 'app' : 'site',
                      )
                    }
                    type="button"
                  >
                    {checking
                      ? 'Checking…'
                      : selected.kind === 'app'
                        ? 'Check app'
                        : 'Check site'}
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
                {selected.kind !== 'app' && (
                  <button
                    className="wb-btn wb-btn-quiet"
                    disabled={
                      busyAction !== null || building || selected.status !== 'ready'
                    }
                    onClick={() => void handleGenerateImage()}
                    title="Create a real photo and place it in the selected section"
                    type="button"
                  >
                    {busyAction === 'image' ? 'Generating image…' : 'Generate image'}
                  </button>
                )}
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
                  disabled={
                    !dirty ||
                    building ||
                    (busyAction !== null && busyAction !== 'save' && !selected.lock?.active)
                  }
                  title={
                    selected.lock?.active
                      ? 'Save your hand edit as a pending change while the job runs'
                      : undefined
                  }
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
                    placeholder={
                      selected.kind === 'app'
                        ? 'Add a filter for open tasks, change the accent to teal, add a summary card'
                        : 'Make the hero photo warmer, change colors to rust and cream'
                    }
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
                        ? selected.kind === 'app'
                          ? 'Self-review polished this app'
                          : 'Self-review polished this site'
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

              {selected.checklist && (
                <section
                  aria-labelledby="wb-checklist-title"
                  className={`wb-legal${selected.checklist.launch_ready ? ' is-ready' : ' is-blocked'}`}
                >
                  <div className="wb-check-head">
                    <div>
                      <p className="eyebrow">Legal launch checklist</p>
                      <h3 id="wb-checklist-title">
                        {selected.checklist.launch_ready
                          ? 'Launch-ready'
                          : `${selected.checklist.required_failed.length} required gap${
                              selected.checklist.required_failed.length === 1 ? '' : 's'
                            }`}
                      </h3>
                    </div>
                    <span>
                      {selected.checklist.points.filter((point) => point.passed).length} of{' '}
                      {selected.checklist.total} passed
                    </span>
                  </div>
                  <p className="wb-hint">
                    Required points must pass before this {selected.kind === 'app' ? 'app' : 'site'}{' '}
                    can be marked launch-ready or published. Risky changes need your OK.
                  </p>
                  {selected.checklist.auto_fixable_ids.length > 0 && (
                    <div className="wb-legal-actions">
                      <button
                        className="wb-btn wb-btn-primary"
                        disabled={busyAction !== null || building || checklistBusy}
                        onClick={() => void handleFixChecklist()}
                        type="button"
                      >
                        {checklistBusy ? 'Fixing safe gaps…' : 'Fix safe gaps'}
                      </button>
                      <span>
                        Safe fixes only: legal pages, identity, credits, focus style and the AI note.
                        Other gaps need your OK.
                      </span>
                    </div>
                  )}
                  {checklistError && (
                    <p className="wb-inline-error" role="alert">
                      {checklistError}
                    </p>
                  )}
                  <ul className="wb-legal-list">
                    {selected.checklist.points.map((point) => (
                      <li className={point.passed ? 'is-ok' : 'is-bad'} key={point.id}>
                        <span>{point.passed ? 'Pass' : 'Fix'}</span>
                        <div>
                          <strong>
                            {point.id}. {point.title}{' '}
                            <em className={point.severity === 'required' ? 'is-required' : 'is-recommended'}>
                              {point.severity === 'required' ? 'Required' : 'Recommended'}
                            </em>
                          </strong>
                          <small>{point.reason}</small>
                          {!point.passed && (
                            <details>
                              <summary>
                                {point.auto_fixable
                                  ? 'Safe to fix automatically'
                                  : 'Needs your OK'}
                                {' · '}What must be present
                              </summary>
                              <p>{point.why}</p>
                              <p>{point.must_contain}</p>
                            </details>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                </section>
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
                      <dt>Type</dt>
                      <dd>{selected.kind === 'app' ? 'App' : 'Site'}</dd>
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
                      <dt>{selected.kind === 'app' ? 'Views' : 'Sections'}</dt>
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

              {selected.status === 'ready' && (
                <SiteReviewPanel
                  owner={isOwner}
                  site={selected}
                  onApproved={(updated) => {
                    setSelected(updated)
                    setSavedHtml(updated.html)
                    setWorkerNameInput(updated.worker_name ?? '')
                    setDomainResult(null)
                    upsertSummary(updated)
                    setEditorError(null)
                    setNotice(
                      updated.published
                        ? 'Site approved and published.'
                        : 'Site approved.',
                    )
                  }}
                  onRejected={(result) => {
                    setSelected(result.site)
                    setSavedHtml(result.site.html)
                    upsertSummary(result.site)
                    setLessonsVersion((value) => value + 1)
                    setEditorError(null)
                    setNotice('Site rejected. The lesson was saved.')
                  }}
                />
              )}

              {primaryUrl ? (
                <div className="wb-published-row">
                  <div className="wb-published-copy">
                    <p className="wb-published-label">
                      {workerLiveUrl
                        ? selected.kind === 'app'
                          ? 'Live Worker app'
                          : 'Live Worker site'
                        : 'Published link (Render fallback)'}
                    </p>
                    <a
                      className="wb-public-link"
                      href={primaryUrl}
                      rel="noreferrer"
                      target="_blank"
                    >
                      {primaryUrl}
                    </a>
                    {workerLiveUrl && renderUrl && (
                      <p className="wb-published-fallback">
                        Render fallback:{' '}
                        <a href={renderUrl} rel="noreferrer" target="_blank">
                          {renderUrl}
                        </a>
                      </p>
                    )}
                    {domainLiveUrl && (
                      <p className="wb-published-domain">
                        Custom domain:{' '}
                        <a href={domainLiveUrl} rel="noreferrer" target="_blank">
                          {domainLiveUrl}
                        </a>
                      </p>
                    )}
                    {selected.publish_status === 'failed' && (
                      <p className="wb-inline-error" role="alert">
                        {selected.publish_error ||
                          `Cloudflare could not publish this ${selected.kind === 'app' ? 'app' : 'site'} to Workers. The Render fallback link still works.`}
                      </p>
                    )}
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
                      disabled={
                        busyAction !== null || building || !selected.owner_approved
                      }
                      onClick={() => void handleRepublish()}
                      type="button"
                    >
                      {busyAction === 'publish' ? 'Republishing…' : 'Republish'}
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
                    Publish gives you a public link on this server and, when Cloudflare is
                    configured, its own Worker at &lt;worker-name&gt;.hilalinventions.workers.dev.
                    It needs no sign-in and runs in a sandbox so its scripts cannot touch
                    NexusCore.{selected.kind === 'app' ? ' Published apps keep their saved state in the browser on their own Worker.' : ''}
                    The owner must approve the site, and the live 3D guide check must pass,
                    before it can publish.
                  </p>
                  <div className="wb-publish-actions">
                    {!selected.owner_approved && (
                      <p className="wb-waiting" role="status">
                        Waiting for your OK
                      </p>
                    )}
                    <button
                      className="wb-btn wb-btn-quiet"
                      disabled={
                        busyAction !== null || building || !selected.owner_approved
                      }
                      onClick={() => void handlePublishToggle()}
                      type="button"
                    >
                      {busyAction === 'publish' ? 'Publishing…' : 'Publish'}
                    </button>
                  </div>
                </div>
              )}

              <form className="wb-worker-form" onSubmit={handleSaveWorkerName}>
                <label htmlFor="wb-worker-name">
                  <span>Worker name</span>
                  <div className="wb-worker-input-row">
                    <input
                      autoComplete="off"
                      disabled={busyAction !== null || building}
                      id="wb-worker-name"
                      maxLength={63}
                      onChange={(event) => setWorkerNameInput(event.target.value)}
                      placeholder="auto from site name"
                      spellCheck={false}
                      value={workerNameInput}
                    />
                    <span className="wb-worker-suffix">.hilalinventions.workers.dev</span>
                  </div>
                </label>
                <button
                  className="wb-btn wb-btn-quiet"
                  disabled={
                    busyAction !== null ||
                    building ||
                    !workerNameInput.trim() ||
                    workerNameInput.trim().toLowerCase() === (selected.worker_name ?? '')
                  }
                  type="submit"
                >
                  {busyAction === 'rename' ? 'Saving name…' : 'Save name'}
                </button>
                <p className="wb-hint">
                  Lowercase letters, numbers and hyphens. This is the{' '}
                  {selected.kind === 'app' ? "app's" : "site's"} own Worker address.
                  Changing it on a live {selected.kind === 'app' ? 'app' : 'site'} moves the
                  Worker and custom domain.
                </p>
              </form>

              {selected.published &&
                selected.publish_provider === 'cloudflare_worker' &&
                selected.publish_status === 'live' && (
                  <div className="wb-domain-block">
                    <div className="wb-domain-head">
                      <div>
                        <p className="wb-published-label">Custom domain</p>
                        <p className="wb-hint">
                          Connect a customer domain like shopname.ca. Cloudflare zones
                          attach automatically; other domains get exact DNS records to add.
                        </p>
                      </div>
                      {!domainInfo && !domainPanelOpen && (
                        <button
                          className="wb-btn wb-btn-quiet"
                          disabled={domainBusy !== null || busyAction !== null || building}
                          onClick={() => {
                            setDomainPanelOpen(true)
                            setDomainError(null)
                          }}
                          type="button"
                        >
                          Connect domain
                        </button>
                      )}
                    </div>
                    {domainPanelOpen && !domainInfo && (
                      <form className="wb-domain-form" onSubmit={handleConnectDomain}>
                        <label htmlFor="wb-domain-input">
                          <span>Customer domain</span>
                          <input
                            autoComplete="off"
                            disabled={domainBusy !== null}
                            id="wb-domain-input"
                            maxLength={253}
                            onChange={(event) => setDomainInput(event.target.value)}
                            placeholder="shopname.ca"
                            spellCheck={false}
                            value={domainInput}
                          />
                        </label>
                        <div className="wb-domain-actions">
                          <button
                            className="wb-btn wb-btn-primary"
                            disabled={domainBusy !== null || !domainInput.trim()}
                            type="submit"
                          >
                            {domainBusy === 'connect' ? 'Connecting…' : 'Connect domain'}
                          </button>
                          <button
                            className="wb-btn wb-btn-quiet"
                            disabled={domainBusy !== null}
                            onClick={() => {
                              setDomainPanelOpen(false)
                              setDomainError(null)
                            }}
                            type="button"
                          >
                            Cancel
                          </button>
                        </div>
                      </form>
                    )}
                    {domainError && (
                      <p className="wb-inline-error" role="alert">
                        {domainError}
                      </p>
                    )}
                    {domainInfo && (
                      <div className={`wb-domain-card is-${domainInfo.status}`}>
                        <div className="wb-domain-summary">
                          <div className="wb-domain-title-row">
                            <strong>{domainInfo.domain}</strong>
                            <span className={`wb-domain-pill is-${domainInfo.status}`}>
                              {domainStatusLabel(domainInfo.status)}
                            </span>
                          </div>
                          {domainInfo.live_url && (
                            <a
                              className="wb-public-link"
                              href={domainInfo.live_url}
                              rel="noreferrer"
                              target="_blank"
                            >
                              {domainInfo.live_url}
                            </a>
                          )}
                          {domainInfo.message && (
                            <p className="wb-hint">{domainInfo.message}</p>
                          )}
                          {domainInfo.error && (
                            <p className="wb-inline-error" role="alert">
                              {domainInfo.error}
                            </p>
                          )}
                        </div>
                        {domainInfo.status !== 'live' &&
                          domainInfo.dns_records.length > 0 && (
                            <div className="wb-dns-box">
                              <p className="wb-dns-title">DNS record to add at the registrar</p>
                              {domainInfo.dns_records.map((record, index) => (
                                <div
                                  className="wb-dns-record"
                                  key={`${record.type}-${record.name}-${index}`}
                                >
                                  <div className="wb-dns-field">
                                    <span>Type</span>
                                    <code>{record.type}</code>
                                    <button
                                      className="wb-btn wb-btn-quiet"
                                      onClick={() => void copyText(record.type, 'Record type')}
                                      type="button"
                                    >
                                      Copy
                                    </button>
                                  </div>
                                  <div className="wb-dns-field">
                                    <span>Name</span>
                                    <code>{record.name}</code>
                                    <button
                                      className="wb-btn wb-btn-quiet"
                                      onClick={() => void copyText(record.name, 'Record name')}
                                      type="button"
                                    >
                                      Copy
                                    </button>
                                  </div>
                                  <div className="wb-dns-field">
                                    <span>Target</span>
                                    <code>{record.target}</code>
                                    <button
                                      className="wb-btn wb-btn-quiet"
                                      onClick={() => void copyText(record.target, 'Record target')}
                                      type="button"
                                    >
                                      Copy
                                    </button>
                                  </div>
                                  {record.note && (
                                    <p className="wb-hint">{record.note}</p>
                                  )}
                                </div>
                              ))}
                              <button
                                className="wb-btn wb-btn-quiet"
                                onClick={() =>
                                  void copyText(
                                    domainInfo.dns_records
                                      .map(
                                        (record) =>
                                          `${record.type} ${record.name} ${record.target}`,
                                      )
                                      .join('\n'),
                                    'DNS record',
                                  )
                                }
                                type="button"
                              >
                                Copy record
                              </button>
                            </div>
                          )}
                        {domainInfo.nameservers.length > 0 && (
                          <div className="wb-dns-box">
                            <p className="wb-dns-title">Cloudflare nameservers</p>
                            <code className="wb-nameservers">
                              {domainInfo.nameservers.join(', ')}
                            </code>
                            <button
                              className="wb-btn wb-btn-quiet"
                              onClick={() =>
                                void copyText(
                                  domainInfo.nameservers.join(', '),
                                  'Nameservers',
                                )
                              }
                              type="button"
                            >
                              Copy nameservers
                            </button>
                          </div>
                        )}
                        {domainInfo.instructions && (
                          <p className="wb-hint">{domainInfo.instructions}</p>
                        )}
                        {domainInfo.customer_message && (
                          <div className="wb-customer-message">
                            <p className="wb-dns-title">Text the customer</p>
                            <p>{domainInfo.customer_message}</p>
                            <button
                              className="wb-btn wb-btn-quiet"
                              onClick={() =>
                                void copyText(
                                  domainInfo.customer_message ?? '',
                                  'Customer message',
                                )
                              }
                              type="button"
                            >
                              Copy message
                            </button>
                          </div>
                        )}
                        <div className="wb-domain-actions">
                          {domainInfo.status !== 'live' && (
                            <button
                              className="wb-btn wb-btn-primary"
                              disabled={
                                domainBusy !== null || busyAction !== null || building
                              }
                              onClick={() => void handleCheckDomain()}
                              type="button"
                            >
                              {domainBusy === 'check' ? 'Checking…' : 'Check again'}
                            </button>
                          )}
                          <button
                            className="wb-btn wb-btn-quiet"
                            disabled={domainBusy !== null || busyAction !== null || building}
                            onClick={() => void handleRemoveDomain()}
                            type="button"
                          >
                            {domainBusy === 'remove' ? 'Removing…' : 'Remove domain'}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              {selected.published &&
                selected.publish_provider === 'cloudflare_worker' &&
                selected.publish_status === 'failed' && (
                  <p className="wb-hint">
                    Cloudflare did not accept the last Worker deploy. Fix the error above
                    and press Republish before connecting a custom domain.
                  </p>
                )}
              {selected.published && selected.publish_provider !== 'cloudflare_worker' && (
                <p className="wb-hint">
                  Cloudflare Workers is not configured on the server, so this site uses the
                  Render fallback link. Set CLOUDFLARE_API_TOKEN to publish per-site Workers
                  and connect domains.
                </p>
              )}

              {selected.kind !== 'app' && (
              <div className="wb-watch-block">
                <div className="wb-watch-head">
                  <div className="wb-watch-title-wrap">
                    <span aria-hidden="true" className="wb-watch-icon">
                      <svg fill="none" viewBox="0 0 24 24">
                        <path
                          d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12Z"
                          stroke="currentColor"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          strokeWidth="1.6"
                        />
                        <circle cx="12" cy="12" r="2.7" stroke="currentColor" strokeWidth="1.6" />
                      </svg>
                    </span>
                    <div>
                      <p className="wb-published-label">Sale watch</p>
                      <p className="wb-hint">
                        Nexus checks these product pages and updates this site when a price
                        drops or a sale starts or ends.
                      </p>
                    </div>
                  </div>
                  <button
                    className="wb-btn wb-btn-quiet"
                    disabled={
                      watchBusy !== null ||
                      busyAction !== null ||
                      building ||
                      watches.length === 0
                    }
                    onClick={() => void handleCheckWatches()}
                    type="button"
                  >
                    <svg aria-hidden="true" fill="none" viewBox="0 0 24 24">
                      <path
                        d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"
                        stroke="currentColor"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth="1.7"
                      />
                    </svg>
                    {watchBusy === 'check' ? 'Checking…' : 'Check now'}
                  </button>
                </div>
                {selected.sale_watch_error && (
                  <p className="wb-inline-error" role="alert">
                    {selected.sale_watch_error}
                  </p>
                )}
                {watchError && (
                  <p className="wb-inline-error" role="alert">
                    {watchError}
                  </p>
                )}
                <form className="wb-watch-form" onSubmit={handleAddWatch}>
                  <label htmlFor="wb-watch-name">
                    <span>Product name</span>
                    <input
                      autoComplete="off"
                      disabled={watchBusy !== null || busyAction !== null || building}
                      id="wb-watch-name"
                      maxLength={120}
                      onChange={(event) => setWatchNameInput(event.target.value)}
                      placeholder="Holiday coffee bundle"
                      value={watchNameInput}
                    />
                  </label>
                  <label htmlFor="wb-watch-url">
                    <span>Product URL</span>
                    <input
                      autoComplete="off"
                      disabled={watchBusy !== null || busyAction !== null || building}
                      id="wb-watch-url"
                      maxLength={2048}
                      onChange={(event) => setWatchUrlInput(event.target.value)}
                      placeholder="https://shop.example.com/holiday-bundle"
                      spellCheck={false}
                      value={watchUrlInput}
                    />
                  </label>
                  <button
                    className="wb-btn wb-btn-primary"
                    disabled={
                      watchBusy !== null ||
                      busyAction !== null ||
                      building ||
                      !watchUrlInput.trim()
                    }
                    type="submit"
                  >
                    {watchBusy === 'add' ? 'Adding…' : 'Add watch'}
                  </button>
                </form>
                {watches.length === 0 ? (
                  <p className="wb-hint wb-watch-empty">
                    No products watched yet. Add a product URL and Nexus will check it
                    on the schedule or when you press Check now.
                  </p>
                ) : (
                  <ul className="wb-watch-list">
                    {watches.map((watch) => (
                      <li className="wb-watch-card" key={watch.id}>
                        {editingWatchId === watch.id ? (
                          <form className="wb-watch-edit" onSubmit={handleSaveWatch}>
                            <label htmlFor={`wb-watch-edit-name-${watch.id}`}>
                              <span>Edit product name</span>
                              <input
                                autoComplete="off"
                                disabled={watchBusy !== null}
                                id={`wb-watch-edit-name-${watch.id}`}
                                maxLength={120}
                                onChange={(event) => setEditWatchName(event.target.value)}
                                value={editWatchName}
                              />
                            </label>
                            <label htmlFor={`wb-watch-edit-url-${watch.id}`}>
                              <span>Edit product URL</span>
                              <input
                                autoComplete="off"
                                disabled={watchBusy !== null}
                                id={`wb-watch-edit-url-${watch.id}`}
                                maxLength={2048}
                                onChange={(event) => setEditWatchUrl(event.target.value)}
                                spellCheck={false}
                                value={editWatchUrl}
                              />
                            </label>
                            <div className="wb-watch-actions">
                              <button
                                className="wb-btn wb-btn-primary"
                                disabled={watchBusy !== null || !editWatchUrl.trim()}
                                type="submit"
                              >
                                {watchBusy === 'edit' ? 'Saving…' : 'Save watch'}
                              </button>
                              <button
                                className="wb-btn wb-btn-quiet"
                                disabled={watchBusy !== null}
                                onClick={cancelEditWatch}
                                type="button"
                              >
                                Cancel
                              </button>
                            </div>
                          </form>
                        ) : (
                          <>
                            <div className="wb-watch-card-head">
                              <div className="wb-watch-card-title">
                                <strong>{watch.name}</strong>
                                <a href={watch.url} rel="noreferrer" target="_blank">
                                  {watch.url}
                                </a>
                              </div>
                              <div className="wb-watch-card-tools">
                                <button
                                  aria-label={`Edit ${watch.name}`}
                                  className="wb-btn wb-btn-quiet"
                                  disabled={watchBusy !== null || busyAction !== null || building}
                                  onClick={() => startEditWatch(watch)}
                                  type="button"
                                >
                                  <svg aria-hidden="true" fill="none" viewBox="0 0 24 24">
                                    <path
                                      d="m4 20 4.2-1 10.6-10.6a2 2 0 0 0 0-2.8l-.4-.4a2 2 0 0 0-2.8 0L5 15.8 4 20Z"
                                      stroke="currentColor"
                                      strokeLinejoin="round"
                                      strokeWidth="1.6"
                                    />
                                  </svg>
                                  Edit
                                </button>
                                <button
                                  aria-label={`Remove ${watch.name}`}
                                  className="wb-btn wb-btn-quiet wb-btn-danger"
                                  disabled={watchBusy !== null || busyAction !== null || building}
                                  onClick={() => void handleRemoveWatch(watch)}
                                  type="button"
                                >
                                  <svg aria-hidden="true" fill="none" viewBox="0 0 24 24">
                                    <path
                                      d="M4 7h16M9 7V4.8h6V7m-8 0 .8 12.2h8.4L17 7M10 11v5m4-5v5"
                                      stroke="currentColor"
                                      strokeLinecap="round"
                                      strokeLinejoin="round"
                                      strokeWidth="1.6"
                                    />
                                  </svg>
                                  {watchBusy === 'remove' ? 'Removing…' : 'Remove'}
                                </button>
                              </div>
                            </div>
                            <div className="wb-watch-card-meta">
                              <span className="wb-watch-price">
                                {watch.price_text || 'No price yet'}
                              </span>
                              {watch.on_sale && <span className="wb-watch-sale">On sale</span>}
                              <span className="wb-watch-checked">
                                {watch.last_checked_at
                                  ? `Checked ${when(watch.last_checked_at)}`
                                  : 'Not checked yet'}
                              </span>
                            </div>
                            {watch.last_error && (
                              <p className="wb-watch-error" role="alert">
                                {watch.last_error}
                              </p>
                            )}
                          </>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
                {watchChanges.length > 0 && (
                  <div className="wb-watch-history">
                    <p className="wb-dns-title">Recent changes</p>
                    <ul>
                      {watchChanges.slice(0, 8).map((change) => (
                        <li
                          className={change.status === 'failed' ? 'is-failed' : ''}
                          key={change.id}
                        >
                          <div className="wb-watch-history-head">
                            <span className={`wb-watch-history-pill is-${change.status}`}>
                              {change.status === 'applied' ? 'Updated' : 'Failed'}
                            </span>
                            <span className="wb-watch-history-time">
                              {when(change.created_at)}
                            </span>
                          </div>
                          <p>{change.note}</p>
                          {change.error && (
                            <p className="wb-watch-error" role="alert">
                              {change.error}
                            </p>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
              )}

              {dirty && (
                <p className="wb-unsaved" role="status">
                  Unsaved text changes
                </p>
              )}
              {costPrompt && (
                <CostGuardPrompt
                  busy={busyAction !== null || domainBusy !== null}
                  message={costPrompt.message}
                  onCancel={() => setCostPrompt(null)}
                  onRunAnyway={() => {
                    const pending = costPrompt
                    setCostPrompt(null)
                    if (pending.action === 'domain') {
                      void connectDomain(pending.domain ?? domainInput.trim(), true)
                    } else if (pending.action === 'republish') {
                      void handleRepublish(true)
                    } else {
                      void handlePublishToggle(true)
                    }
                  }}
                />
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
              <h2 className="panel-title">
                {kind === 'app' ? 'Your app opens here' : 'Your site opens here'}
              </h2>
              <p className="wb-hint">
                Describe the {kind === 'app' ? 'app' : 'website'} above and choose{' '}
                {kind === 'app' ? 'Build app' : 'Build site'}, or open one of your saved
                sites and apps below. The preview runs in a sandbox, so generated code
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
              aria-label={selected.kind === 'app' ? 'App text editor' : 'Site text editor'}
              className={`panel wb-edit-panel${editOpen ? ' is-open' : ''}`}
            >
              <div className="wb-edit-head">
                <div>
                  <p className="eyebrow">Edit text</p>
                  <h2 className="panel-title">
                    {selected.kind === 'app' ? 'App copy' : 'Site copy'}
                  </h2>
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
            No sites yet. Describe a website or app above and choose Build site or Build
            app. Failed builds stay here as error cards so you can try them again.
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
                    <span className="wb-thumb-error">
                      {site.draft ? draftSourceLabel(site) : 'Build failed'}
                    </span>
                  </div>
                ) : (
                  <div
                    aria-hidden="true"
                    className={`wb-thumb${site.kind === 'app' ? ' is-app' : ''}`}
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
                    {site.kind === 'app' && (
                      <span className="wb-kind-badge is-app">App</span>
                    )}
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
                  {site.published && (
                    <div className="wb-site-live">
                      {site.worker_url && site.publish_status === 'live' ? (
                        <a
                          aria-label={`Open live Worker ${site.kind === 'app' ? 'app' : 'site'} for ${site.title}`}
                          className="wb-site-live-link"
                          href={site.worker_url}
                          rel="noreferrer"
                          target="_blank"
                        >
                          {site.worker_url}
                        </a>
                      ) : site.slug ? (
                        <a
                          aria-label={`Open published link for ${site.title}`}
                          className="wb-site-live-link"
                          href={builtSitePublicUrl(site.slug)}
                          rel="noreferrer"
                          target="_blank"
                        >
                          {builtSitePublicUrl(site.slug)}
                        </a>
                      ) : null}
                      {site.worker_url && site.publish_status === 'live' && site.slug && (
                        <a
                          aria-label={`Open Render fallback for ${site.title}`}
                          className="wb-site-fallback-link"
                          href={builtSitePublicUrl(site.slug)}
                          rel="noreferrer"
                          target="_blank"
                        >
                          Render fallback
                        </a>
                      )}
                      {site.custom_domain && site.domain_status === 'live' && (
                        <a
                          aria-label={`Open custom domain for ${site.title}`}
                          className="wb-site-live-link"
                          href={`https://${site.custom_domain}`}
                          rel="noreferrer"
                          target="_blank"
                        >
                          {site.custom_domain}
                        </a>
                      )}
                      {site.publish_status === 'failed' && site.publish_error && (
                        <p className="wb-site-error">{site.publish_error}</p>
                      )}
                    </div>
                  )}
                  {site.status === 'failed' && (
                    <p className="wb-site-error">
                      {site.error ||
                        `Nexus could not finish this ${site.kind === 'app' ? 'app' : 'site'}.`}
                    </p>
                  )}
                  {(site.source_quote_id || site.source_lead_id || site.source_thread_id) && (
                    <p className="wb-site-meta">
                      {site.source_quote_id && (
                        <a
                          className="inline-link"
                          href={`/business#quote-${site.source_quote_id}`}
                        >
                          Open quote
                        </a>
                      )}
                      {site.source_quote_id && (site.source_lead_id || site.source_thread_id)
                        ? ' · '
                        : ''}
                      {site.source_lead_id && (
                        <a
                          className="inline-link"
                          href={`/business#lead-${site.source_lead_id}`}
                        >
                          Open lead
                        </a>
                      )}
                      {site.source_lead_id && site.source_thread_id ? ' · ' : ''}
                      {site.source_thread_id && (
                        <a
                          className="inline-link"
                          href={`/email?thread=${encodeURIComponent(site.source_thread_id)}`}
                        >
                          Open email thread
                        </a>
                      )}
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
                      <>
                        {site.draft && (
                          <button
                            aria-label={`Open draft ${site.title}`}
                            className="wb-btn wb-btn-quiet"
                            disabled={openingId === site.id || building}
                            onClick={() => void openSite(site.id)}
                            type="button"
                          >
                            {openingId === site.id ? 'Opening…' : 'Open draft'}
                          </button>
                        )}
                        <button
                          aria-label={
                            site.draft
                              ? `Build ${site.title} from draft`
                              : `Try ${site.title} again`
                          }
                          className="wb-btn wb-btn-quiet"
                          disabled={busyAction !== null || building}
                          onClick={() =>
                            void runBuild(site.prompt, null, site.draft ? site.id : undefined)
                          }
                          type="button"
                        >
                          {site.draft
                            ? site.kind === 'app'
                              ? 'Build app'
                              : 'Build site'
                            : 'Try again'}
                        </button>
                      </>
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

