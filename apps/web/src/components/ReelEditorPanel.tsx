import { useCallback, useEffect, useMemo, useState, type ChangeEvent } from 'react'
import {
  ApiError,
  approveReelPreview,
  createReelJob,
  deleteReelJob,
  draftReelStyle,
  fetchReelFile,
  getReelRunnerSpec,
  getReelsOverview,
  previewReelClip,
  saveReelStyle,
  uploadReelFile,
  type ReelCandidate,
  type ReelJob,
  type ReelStyle,
  type ReelsOverview,
  type ReelUpload,
} from '../lib/api'
import Icon from './Icon'

type Props = {
  clientId?: string
  clientName?: string
  disabled?: boolean
}

const STATUS_TONE: Record<string, string> = {
  queued: 'busy',
  rendering: 'busy',
  approved: 'busy',
  candidates_ready: 'ok',
  preview_ready: 'warn',
  done: 'ok',
  failed: 'bad',
}

function causeText(cause: unknown, fallback: string): string {
  if (cause instanceof ApiError) return cause.message
  if (cause instanceof Error && cause.message) return cause.message
  return fallback
}

function fmtTime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—'
  const total = Math.max(0, Math.round(seconds))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

function fmtBytes(bytes: number | null | undefined): string {
  if (!bytes) return '—'
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function fmtDate(value: string | null | undefined): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function shortReason(reason: string): string {
  return reason.length > 180 ? `${reason.slice(0, 177)}…` : reason
}

function useReelBlob(url: string | undefined) {
  const [state, setState] = useState<{ url?: string; error?: string; loading: boolean }>({
    loading: Boolean(url),
  })
  useEffect(() => {
    if (!url) {
      setState({ loading: false })
      return
    }
    let cancelled = false
    let objectUrl = ''
    setState({ loading: true })
    fetchReelFile(url)
      .then((blob) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(blob)
        setState({ url: objectUrl, loading: false })
      })
      .catch((cause) => {
        if (cancelled) return
        setState({ loading: false, error: causeText(cause, 'The rendered file could not be loaded.') })
      })
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [url])
  return state
}

function ReelVideo({ url, label }: { url?: string; label: string }) {
  const { url: blobUrl, error, loading } = useReelBlob(url)
  if (!url) return null
  if (loading) return <p className="reel-media-note">Loading video…</p>
  if (error) return <p className="reel-media-note reel-error">{error}</p>
  if (!blobUrl) return null
  return <video aria-label={label} className="reel-video" controls playsInline preload="metadata" src={blobUrl} />
}

function ReelDownload({ url, filename, label }: { url?: string; filename: string; label: string }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (!url) return null
  async function download() {
    if (!url) return
    setBusy(true)
    setError('')
    try {
      const blob = await fetchReelFile(url)
      const href = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = href
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      window.setTimeout(() => URL.revokeObjectURL(href), 2000)
    } catch (cause) {
      setError(causeText(cause, 'Download failed.'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className="reel-download">
      <button className="button reel-btn-small" disabled={busy} onClick={download} type="button">
        <Icon name="download" size={14} /> {busy ? 'Preparing…' : label}
      </button>
      {error && <span className="reel-error" role="alert">{error}</span>}
    </span>
  )
}

function CandidateList({
  job,
  busy,
  onPreviewClip,
}: {
  job: ReelJob
  busy: string | null
  onPreviewClip: (job: ReelJob, candidate: ReelCandidate) => void
}) {
  const candidates = job.candidates ?? []
  if (candidates.length === 0) return null
  return (
    <div className="reel-candidates">
      <h4 className="reel-subtitle">Clip candidates ({candidates.length})</h4>
      <div className="reel-candidate-list">
        {candidates.map((candidate) => (
          <article className="reel-candidate" key={`${job.id}-${candidate.id}`}>
            <ReelVideo label={`Preview for clip candidate ${candidate.title}`} url={candidate.preview_url} />
            <div className="reel-candidate-body">
              <div className="reel-candidate-head">
                <strong>{candidate.title}</strong>
                <span className="reel-chip">
                  {fmtTime(candidate.start)} to {fmtTime(candidate.end)} · {candidate.duration.toFixed(1)}s
                </span>
              </div>
              <p className="reel-candidate-text">{candidate.text}</p>
              <div className="reel-reasons">
                {candidate.reasons.map((reason) => (
                  <span className="reel-reason" key={reason}>
                    {reason}
                  </span>
                ))}
                <span className="reel-reason reel-reason-score">score {candidate.score.toFixed(1)}</span>
              </div>
              <button
                className="button button-primary reel-btn-small"
                disabled={busy !== null}
                onClick={() => onPreviewClip(job, candidate)}
                type="button"
              >
                {busy === `clip-${job.id}-${candidate.id}` ? 'Starting…' : 'Make preview for this clip'}
              </button>
            </div>
          </article>
        ))}
      </div>
    </div>
  )
}

function JobFacts({ job }: { job: ReelJob }) {
  const result = job.result
  const facts: string[] = []
  if (result.duration) facts.push(`${Number(result.duration).toFixed(1)}s`)
  if (result.width && result.height) facts.push(`${result.width}x${result.height}`)
  if (result.fps) facts.push(`${Math.round(Number(result.fps))} fps`)
  if (result.loudness_lufs !== null && result.loudness_lufs !== undefined) facts.push(`${Number(result.loudness_lufs).toFixed(1)} LUFS`)
  else if (job.status === 'done') facts.push('loudness not measured')
  if (result.size_bytes) facts.push(fmtBytes(result.size_bytes))
  const renderer =
    result.renderer === 'hyperframes'
      ? 'HyperFrames'
      : result.renderer === 'builtin'
        ? 'built-in frame renderer'
        : ''
  const meta = [
    facts.join(' · '),
    result.captions_source ? `captions: ${result.captions_source}` : '',
    renderer ? `renderer: ${renderer}` : '',
  ].filter(Boolean)
  return (
    <div className="reel-facts">
      {meta.map((line) => (
        <p className="reel-fact" key={line}>{line}</p>
      ))}
      {result.renderer_note && <p className="reel-note">{result.renderer_note}</p>}
      {(result.warnings ?? []).map((warning) => (
        <p className="reel-note" key={warning}>{warning}</p>
      ))}
    </div>
  )
}

function ReelJobCard({
  job,
  busy,
  onApprove,
  onPreviewClip,
  onDelete,
  onSpec,
}: {
  job: ReelJob
  busy: string | null
  onApprove: (job: ReelJob) => void
  onPreviewClip: (job: ReelJob, candidate: ReelCandidate) => void
  onDelete: (job: ReelJob) => void
  onSpec: (job: ReelJob) => void
}) {
  const tone = STATUS_TONE[job.status] ?? 'idle'
  const urls = job.result.urls ?? {}
  const active = job.status === 'queued' || job.status === 'rendering' || job.status === 'approved'
  const local = Boolean(job.local) || job.source === 'local_runner'
  const previewRow = !local && job.status === 'preview_ready'
  const done = job.status === 'done'
  const showPreview = Boolean(urls.preview_video) && job.status !== 'done'
  return (
    <article className={`reel-job reel-job-${tone}`} key={job.id}>
      <header className="reel-job-head">
        <div>
          <h4 className="reel-job-title">{job.title || 'Untitled reel'}</h4>
          <p className="reel-job-meta">
            {job.series === 'stream_clip' ? 'Stream clip' : 'Client reel'} · {job.template}
            {job.parent_id ? ' · from a recording candidate' : ''}
            {local ? ' · finished on local runner' : ''}
          </p>
        </div>
        <span className={`reel-status reel-status-${tone}`}>
          {local ? 'Done (local runner)' : job.status_label || job.status}
        </span>
      </header>

      {active && (
        <div className="reel-progress" role="status">
          <div className="reel-progress-bar">
            <span style={{ width: `${Math.max(4, Math.min(100, job.progress || 4))}%` }} />
          </div>
          <p className="reel-progress-text">
            {job.stage_label || job.stage}
            {job.progress ? ` · ${job.progress}%` : ''}
            {job.phase === 'final' ? ' · final render' : ''}
          </p>
        </div>
      )}

      {job.error && (
        <p className="reel-error" role="alert">
          {job.error}
        </p>
      )}

      {job.status === 'candidates_ready' && (
        <CandidateList busy={busy} job={job} onPreviewClip={onPreviewClip} />
      )}

      {showPreview && (
        <div className="reel-media-block">
          <p className="reel-media-label">Preview for approval</p>
          <ReelVideo label={`Preview for ${job.title}`} url={urls.preview_video} />
        </div>
      )}

      {previewRow && (
        <div className="reel-approve">
          <p className="panel-note">
            Watch the low-quality preview first. The final 1080x1920 render starts only after you approve it.
          </p>
          <button
            className="button button-primary"
            disabled={busy !== null}
            onClick={() => onApprove(job)}
            type="button"
          >
            <Icon name="check" size={15} /> {busy === `approve-${job.id}` ? 'Starting final render…' : 'Approve and render final'}
          </button>
        </div>
      )}

      {done && (
        <>
          {urls.video && (
            <div className="reel-media-block">
              <p className="reel-media-label">Final render · 9:16</p>
              <ReelVideo label={`Final render for ${job.title}`} url={urls.video} />
            </div>
          )}
          <JobFacts job={job} />
          <div className="reel-downloads">
            <ReelDownload filename={`${job.title || 'reel'}.mp4`} label="Download MP4" url={urls.video} />
            <ReelDownload filename={`${job.title || 'reel'}.srt`} label="Download .srt" url={urls.srt} />
            <ReelDownload filename={`${job.title || 'reel'}-cover.jpg`} label="Download cover" url={urls.cover} />
            <ReelDownload filename={`${job.title || 'reel'}-composition.html`} label="HTML animation" url={urls.html_file} />
          </div>
        </>
      )}

      {job.kind === 'clips' && !local && job.status === 'candidates_ready' && (
        <p className="reel-note">
          Pick a moment above to make a preview. The selected clip stays between 20 and 40 seconds.
        </p>
      )}

      <footer className="reel-job-actions">
        {!local && (
          <button
            className="button reel-btn-small"
            disabled={busy !== null}
            onClick={() => onSpec(job)}
            type="button"
          >
            <Icon name="download" size={14} /> Runner spec
          </button>
        )}
        {!local && !active && (
          <button
            aria-label={`Delete ${job.title || 'reel job'}`}
            className="button reel-btn-small reel-btn-danger"
            disabled={busy !== null}
            onClick={() => onDelete(job)}
            type="button"
          >
            <Icon name="trash" size={14} /> Delete
          </button>
        )}
        <span className="reel-job-time">
          <Icon name="clock" size={13} /> {fmtDate(job.created_at)}
        </span>
      </footer>
    </article>
  )
}

export default function ReelEditorPanel({ clientId, clientName }: Props) {
  const [overview, setOverview] = useState<ReelsOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<string | null>(null)

  const [mode, setMode] = useState<'reel' | 'clips'>('reel')
  const [series, setSeries] = useState<'client_reel' | 'stream_clip'>('client_reel')
  const [sourceType, setSourceType] = useState<'topic' | 'script' | 'voice'>('topic')
  const [title, setTitle] = useState('')
  const [topic, setTopic] = useState('')
  const [script, setScript] = useState('')
  const [voiceName, setVoiceName] = useState('en-US-GuyNeural')
  const [template, setTemplate] = useState('clipper')
  const [styleId, setStyleId] = useState('')
  const [styleName, setStyleName] = useState('')
  const [styleDraft, setStyleDraft] = useState('')
  const [editingStyle, setEditingStyle] = useState(false)
  const [recordingUpload, setRecordingUpload] = useState<ReelUpload | null>(null)
  const [voiceUpload, setVoiceUpload] = useState<ReelUpload | null>(null)
  const [references, setReferences] = useState<ReelUpload[]>([])

  const refresh = useCallback(async (silent = false) => {
    try {
      const next = await getReelsOverview()
      setOverview(next)
      setLoadError('')
      // Keep a chosen style. An empty choice falls back to the brand's default
      // style (TZHHM for client reels, Hilal for stream clips).
      setStyleId((current) =>
        current && next.styles.some((style) => style.id === current) ? current : '',
      )
    } catch (cause) {
      if (!silent) setLoadError(causeText(cause, 'Could not read the reel editor.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const hasActive = useMemo(
    () =>
      Boolean(
        overview?.jobs.some(
          (job) => job.status === 'queued' || job.status === 'rendering' || job.status === 'approved',
        ),
      ),
    [overview],
  )

  useEffect(() => {
    if (!hasActive) return
    const timer = window.setInterval(() => {
      void refresh(true)
    }, 2500)
    return () => window.clearInterval(timer)
  }, [hasActive, refresh])

  const styles = overview?.styles ?? []
  const currentStyle = useMemo<ReelStyle | undefined>(() => {
    const byId = styles.find((style) => style.id === styleId)
    if (byId) return byId
    const brand = series === 'stream_clip' ? 'hilal' : 'tzhhm'
    return styles.find((style) => style.brand === brand) ?? styles[0]
  }, [styles, styleId, series])

  const effectiveStyleId = currentStyle?.id ?? ''
  const toolsState = overview?.tools
  const missingTools = useMemo(
    () => Object.values(toolsState?.tools ?? {}).filter((tool) => !tool.ok),
    [toolsState],
  )
  const jobs = useMemo(() => {
    if (!overview) return []
    const merged = [...overview.library.entries, ...overview.jobs]
    return merged.sort((a, b) => String(b.created_at ?? '').localeCompare(String(a.created_at ?? '')))
  }, [overview])

  const brand = series === 'client_reel' ? 'tzhhm' : 'hilal'

  async function run(action: string, label: string, work: () => Promise<string | void>) {
    setBusy(action)
    setNotice('')
    setError('')
    try {
      const message = await work()
      if (message) setNotice(message)
      await refresh(true)
    } catch (cause) {
      setError(causeText(cause, `${label} failed.`))
    } finally {
      setBusy(null)
    }
  }

  async function onSeriesChange(next: 'client_reel' | 'stream_clip') {
    setSeries(next)
    const wanted = next === 'stream_clip' ? 'hilal' : 'tzhhm'
    const match = styles.find((style) => style.brand === wanted)
    if (match) setStyleId(match.id)
  }

  async function uploadFile(kind: 'recording' | 'voice' | 'reference', event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    await run(`upload-${kind}`, `${kind} upload failed`, async () => {
      const uploaded = await uploadReelFile(file, kind)
      if (kind === 'recording') setRecordingUpload(uploaded)
      else if (kind === 'voice') setVoiceUpload(uploaded)
      else setReferences((current) => [...current, uploaded].slice(0, 3))
      return `${uploaded.filename} uploaded.${uploaded.note ? ` ${uploaded.note}` : ''}`
    })
  }

  async function onStart() {
    if (mode === 'clips') {
      if (!recordingUpload) {
        setError('Upload a long recording first.')
        setNotice('')
        return
      }
      await run('job', 'Could not queue the recording', async () => {
        const job = await createReelJob({
          client_id: series === 'client_reel' ? clientId : null,
          brand,
          series,
          mode: 'clips',
          source_type: 'recording',
          upload_id: recordingUpload.id,
          title: title.trim(),
          style_id: effectiveStyleId,
          template,
        })
        if (job.status === 'failed') throw new Error(job.error || 'The job failed.')
        if (job.status === 'candidates_ready') return 'Clip candidates are ready below.'
        return 'Recording queued. Clip candidates appear below when Whisper finishes.'
      })
      return
    }
    if (sourceType === 'topic' && !topic.trim() && !script.trim()) {
      setError('Give a topic or a script first.')
      setNotice('')
      return
    }
    if (sourceType === 'script' && !script.trim()) {
      setError('Write a script first.')
      setNotice('')
      return
    }
    if (sourceType === 'voice' && !voiceUpload) {
      setError('Upload your voice recording first, or choose the free edge-tts voice.')
      setNotice('')
      return
    }
    await run('job', 'Could not start the preview', async () => {
      const job = await createReelJob({
        client_id: series === 'client_reel' ? clientId : null,
        brand,
        series,
        mode: 'reel',
        source_type: sourceType,
        topic: sourceType === 'topic' ? topic.trim() : '',
        script: script.trim(),
        title: title.trim(),
        voice_name: voiceName,
        upload_id: '',
        voice_upload_id: sourceType === 'voice' ? voiceUpload?.id ?? '' : '',
        style_id: effectiveStyleId,
        template,
      })
      if (job.status === 'failed') throw new Error(job.error || 'The render failed.')
      if (job.status === 'preview_ready') return 'Preview is ready below. Watch it, then approve the final render.'
      return 'Preview queued. It appears below with honest status.'
    })
  }

  function startEditStyle() {
    if (!currentStyle) return
    setStyleName(currentStyle.name)
    setStyleDraft(currentStyle.content)
    setEditingStyle(true)
  }

  async function onSaveStyle() {
    if (!currentStyle) return
    await run('save-style', 'Could not save style.md', async () => {
      const saved = await saveReelStyle({
        brand: currentStyle.brand,
        name: styleName.trim() || currentStyle.name,
        content: styleDraft,
        style_id: currentStyle.id,
      })
      setStyleId(saved.id)
      setEditingStyle(false)
      return 'style.md saved. New renders use this style.'
    })
  }

  async function onDraftStyle() {
    if (references.length < 2) {
      setError('Add two or three reference reels to draft a style.md.')
      setNotice('')
      return
    }
    await run('draft-style', 'Could not draft style.md', async () => {
      const draft = await draftReelStyle({
        brand,
        name: `${brand === 'tzhhm' ? 'TZHHM clients' : 'Hilal'} draft`,
        client_name: series === 'client_reel' ? clientName ?? '' : '',
        reference_ids: references.map((item) => item.id),
      })
      setStyleId(draft.style.id)
      setStyleName(draft.style.name)
      setStyleDraft(draft.style.content)
      setEditingStyle(true)
      return `Draft style.md created from ${references.length} reference reels. Edit it and save. ${draft.notes.join(' ')}`
    })
  }

  async function onApprove(job: ReelJob) {
    await run(`approve-${job.id}`, 'Could not approve the preview', async () => {
      const next = await approveReelPreview(job.id)
      if (next.status === 'failed') throw new Error(next.error || 'The final render failed.')
      if (next.status === 'done') return 'Final render is done below.'
      return 'Approved. The final 1080x1920 render is running.'
    })
  }

  async function onPreviewClip(job: ReelJob, candidate: ReelCandidate) {
    await run(`clip-${job.id}-${candidate.id}`, 'Could not start the clip preview', async () => {
      const child = await previewReelClip(job.id, candidate.id)
      if (child.status === 'failed') throw new Error(child.error || 'The clip preview failed.')
      if (child.status === 'preview_ready') return 'Clip preview is ready below. Watch it, then approve the final render.'
      return 'Clip preview queued. It appears below when ready.'
    })
  }

  async function onDelete(job: ReelJob) {
    if (typeof window !== 'undefined' && !window.confirm(`Delete "${job.title || 'this reel'}" and its files?`)) return
    await run(`delete-${job.id}`, 'Could not delete the job', async () => {
      await deleteReelJob(job.id)
      return 'Job deleted.'
    })
  }

  async function onSpec(job: ReelJob) {
    setBusy(`spec-${job.id}`)
    setError('')
    try {
      const spec = await getReelRunnerSpec(job.id)
      const blob = new Blob([JSON.stringify(spec, null, 2)], { type: 'application/json' })
      const href = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = href
      anchor.download = `reel-runner-${job.id.slice(0, 8)}.json`
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      window.setTimeout(() => URL.revokeObjectURL(href), 2000)
      setNotice('Runner spec downloaded. Run scripts/reel_runner.py --spec <file> --out <library folder>.')
    } catch (cause) {
      setError(causeText(cause, 'Could not build the runner spec.'))
    } finally {
      setBusy(null)
    }
  }

  const tag = !overview
    ? 'Loading'
    : !toolsState?.ready.render
      ? 'Needs local runner'
      : missingTools.length > 0
        ? 'Some tools missing'
        : 'Ready'

  return (
    <section aria-labelledby="reels-addon" className="panel reel-panel" id="reel-editor">
      <div className="panel-head">
        <h2 className="panel-title" id="reels-addon">
          <Icon name="film" size={18} /> 6. Reel editor
        </h2>
        <span className="panel-tag">
          {tag}
          {currentStyle ? ` · ${currentStyle.brand_label}` : ''}
        </span>
      </div>
      <p className="panel-note">
        Short vertical reels for {clientName || 'this client'} or for the stream clip series. Script or topic, free
        voice or your own recording, captions, clipper template, preview, approval, then the final 1080x1920 MP4.
        Nothing is posted to Instagram or any other network.
      </p>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}
      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {notice && <p className="form-note">{notice}</p>}
      {loading && <p className="empty-state">Checking the reel tools on this server…</p>}

      {overview && toolsState && (
        <>
          <div className="reel-tools" aria-label="Tools on this server">
            {Object.entries(toolsState.tools).map(([key, tool]) => (
              <span
                className={`reel-tool ${tool.ok ? 'is-ok' : 'is-missing'}`}
                key={key}
                title={tool.ok ? `${tool.step}${tool.version ? ` · ${tool.version}` : ''}` : tool.reason}
              >
                <Icon name={tool.ok ? 'check' : 'x'} size={13} /> {tool.label}
              </span>
            ))}
            <span className={`reel-tool ${toolsState.renderer === 'none' ? 'is-missing' : 'is-ok'}`}>
              <Icon name="film" size={13} /> Renderer: {toolsState.renderer === 'hyperframes' ? 'HyperFrames' : toolsState.renderer === 'builtin' ? 'built-in frames' : 'none'}
            </span>
          </div>
          <p className="panel-note">{toolsState.render_note}</p>
          {missingTools.length > 0 && (
            <div className="reel-missing" role="status">
              <strong>Not ready on this server:</strong>
              <ul>
                {missingTools.map((tool) => (
                  <li key={tool.label}>
                    <strong>{tool.label}:</strong> {shortReason(tool.reason)}
                    {tool.install_hint ? ` ${tool.install_hint}` : ''}
                  </li>
                ))}
              </ul>
              <p className="panel-note">
                Steps with a missing tool stay unavailable here. Nothing is faked. Use the local runner below and
                point Nexus at the folder with the finished files.
              </p>
            </div>
          )}

          <details className="reel-runner">
            <summary>
              <Icon name="server" size={15} /> Local runner and library folder
            </summary>
            <p className="panel-note">{overview.library.instructions}</p>
            <p className="panel-note">
              Library folder: <code>{overview.library.dir}</code>
              {overview.library.exists ? ' (ready)' : ' (not created yet)'}
            </p>
            <p className="panel-note">
              Runner script: <code>{overview.library.runner}</code>. Set{' '}
              <code>NEXUS_REEL_LIBRARY_DIR</code> on the backend if the folder is somewhere else. Finished files
              and their .result.json manifest show up as real Done (local runner) renders.
            </p>
            {overview.library.entries.length > 0 && (
              <p className="panel-note">{overview.library.entries.length} finished local-runner render(s) listed.</p>
            )}
          </details>

          <div className="reel-form">
            <div className="reel-row">
              <label className="field" htmlFor="reel-series">
                <span>Series</span>
                <select
                  id="reel-series"
                  onChange={(event) => void onSeriesChange(event.target.value as 'client_reel' | 'stream_clip')}
                  value={series}
                >
                  <option value="client_reel">Client reel (TZHHM sites)</option>
                  <option value="stream_clip">Stream clip (Hilal series)</option>
                </select>
              </label>
              <label className="field" htmlFor="reel-style">
                <span>style.md</span>
                <select
                  id="reel-style"
                  onChange={(event) => {
                    setStyleId(event.target.value)
                    setEditingStyle(false)
                  }}
                  value={effectiveStyleId}
                >
                  {styles.map((style) => (
                    <option key={style.id} value={style.id}>
                      {style.brand_label} — {style.name}
                      {style.is_default ? ' (default)' : ''}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field" htmlFor="reel-template">
                <span>Template</span>
                <select id="reel-template" onChange={(event) => setTemplate(event.target.value)} value={template}>
                  {overview.templates.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                      {item.id === 'clipper' ? ' (default)' : ''}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <p className="panel-note">
              {(overview.templates.find((item) => item.id === template)?.detail) ??
                'Clipper layout with chip label, mock dashboard card, word-by-word captions and avatar frame.'}
            </p>

            <div className="reel-style-actions">
              <button className="button reel-btn-small" onClick={startEditStyle} type="button">
                <Icon name="settings" size={14} /> Edit style.md
              </button>
              {editingStyle && (
                <button
                  className="button button-primary reel-btn-small"
                  disabled={busy !== null}
                  onClick={() => void onSaveStyle()}
                  type="button"
                >
                  {busy === 'save-style' ? 'Saving…' : 'Save style.md'}
                </button>
              )}
              <span className="reel-style-name">
                {currentStyle ? `${currentStyle.name} · ${currentStyle.brand_label}` : ''}
              </span>
            </div>
            {editingStyle && currentStyle && (
              <div className="reel-style-editor">
                <label className="field" htmlFor="reel-style-name">
                  <span>Style name</span>
                  <input id="reel-style-name" onChange={(event) => setStyleName(event.target.value)} value={styleName} />
                </label>
                <label className="field field-wide" htmlFor="reel-style-content">
                  <span>style.md (fonts, colours, caption size and position, pacing, hook rules)</span>
                  <textarea
                    id="reel-style-content"
                    onChange={(event) => setStyleDraft(event.target.value)}
                    rows={10}
                    spellCheck={false}
                    value={styleDraft}
                  />
                </label>
              </div>
            )}

            <fieldset className="reel-fieldset">
              <legend>Reference reels for a style.md draft (two or three)</legend>
              <div className="reel-inline">
                <label className="button reel-btn-small reel-file">
                  <Icon name="upload" size={14} /> {busy === 'upload-reference' ? 'Uploading…' : 'Add reference reel'}
                  <input
                    accept="video/mp4,video/quicktime,video/webm,video/x-matroska"
                    disabled={busy !== null || references.length >= 3}
                    onChange={(event) => void uploadFile('reference', event)}
                    type="file"
                  />
                </label>
                <button
                  className="button reel-btn-small"
                  disabled={busy !== null || references.length < 2}
                  onClick={() => void onDraftStyle()}
                  type="button"
                >
                  {busy === 'draft-style' ? 'Measuring reels…' : 'Draft style.md from references'}
                </button>
              </div>
              {references.length > 0 && (
                <ul className="reel-upload-list">
                  {references.map((item) => (
                    <li key={item.id}>
                      <span>
                        <Icon name="film" size={13} /> {item.filename} · {fmtBytes(item.size_bytes)}
                      </span>
                      <button
                        aria-label={`Remove ${item.filename}`}
                        className="reel-link-button"
                        onClick={() => setReferences((current) => current.filter((row) => row.id !== item.id))}
                        type="button"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <p className="panel-note">
                Nexus measures length, cuts, loudness and colours from the reference reels and writes a first draft.
                Edit it before saving. Reference uploads are not posted anywhere.
              </p>
            </fieldset>

            <div className="reel-mode-tabs" role="tablist" aria-label="Reel input">
              <button
                aria-selected={mode === 'reel'}
                className={`reel-mode-tab ${mode === 'reel' ? 'is-active' : ''}`}
                onClick={() => setMode('reel')}
                role="tab"
                type="button"
              >
                Topic, script or voice
              </button>
              <button
                aria-selected={mode === 'clips'}
                className={`reel-mode-tab ${mode === 'clips' ? 'is-active' : ''}`}
                onClick={() => setMode('clips')}
                role="tab"
                type="button"
              >
                Long recording (clip candidates)
              </button>
            </div>

            {mode === 'reel' ? (
              <>
                <div className="reel-source-tabs" role="tablist" aria-label="Input type">
                  {(
                    [
                      ['topic', 'Topic'],
                      ['script', 'Script'],
                      ['voice', 'My voice'],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      aria-selected={sourceType === value}
                      className={`reel-source-tab ${sourceType === value ? 'is-active' : ''}`}
                      key={value}
                      onClick={() => setSourceType(value)}
                      role="tab"
                      type="button"
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div className="form-grid">
                  <label className="field field-wide" htmlFor="reel-title">
                    <span>Reel title (optional)</span>
                    <input
                      id="reel-title"
                      onChange={(event) => setTitle(event.target.value)}
                      placeholder="Three tools that save an hour"
                      value={title}
                    />
                  </label>
                  {(sourceType === 'topic' || sourceType === 'voice') && (
                    <label className="field field-wide" htmlFor="reel-topic">
                      <span>Topic{sourceType === 'voice' ? ' (optional with your voice)' : ''}</span>
                      <input
                        id="reel-topic"
                        onChange={(event) => setTopic(event.target.value)}
                        placeholder="Why local websites lose calls"
                        value={topic}
                      />
                    </label>
                  )}
                  {sourceType !== 'voice' && (
                    <label className="field field-wide" htmlFor="reel-script">
                      <span>
                        Script{sourceType === 'topic' ? ' (optional; Nexus writes one from the topic)' : ''}
                      </span>
                      <textarea
                        id="reel-script"
                        onChange={(event) => setScript(event.target.value)}
                        placeholder="Here is the simple truth about local websites…"
                        rows={4}
                        value={script}
                      />
                    </label>
                  )}
                  {sourceType !== 'voice' && (
                    <label className="field" htmlFor="reel-voice">
                      <span>Free voice (edge-tts)</span>
                      <select id="reel-voice" onChange={(event) => setVoiceName(event.target.value)} value={voiceName}>
                        {overview.voices.map((voice) => (
                          <option key={voice.id} value={voice.id}>
                            {voice.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {sourceType === 'voice' && (
                    <div className="field field-wide">
                      <span>Your recorded voice</span>
                      <div className="reel-inline">
                        <label className="button reel-btn-small reel-file">
                          <Icon name="upload" size={14} /> {busy === 'upload-voice' ? 'Uploading…' : 'Upload voice file'}
                          <input
                            accept="audio/mpeg,audio/wav,audio/mp4,audio/x-m4a,audio/aac,audio/ogg,video/mp4"
                            disabled={busy !== null}
                            onChange={(event) => void uploadFile('voice', event)}
                            type="file"
                          />
                        </label>
                        {voiceUpload && (
                          <span className="reel-upload-name">
                            {voiceUpload.filename} · {voiceUpload.duration ? `${voiceUpload.duration.toFixed(1)}s` : fmtBytes(voiceUpload.size_bytes)}
                          </span>
                        )}
                      </div>
                      <p className="panel-note">
                        Whisper writes the word timings from your recording. Leave the script empty and Nexus uses
                        what you said. Your voice stays on this server.
                      </p>
                    </div>
                  )}
                </div>
              </>
            ) : (
              <>
                <p className="panel-note">
                  Upload a long stream or video recording (at least 20 seconds). Nexus transcribes it, scores loud
                  moments, questions and punchlines, and shows a list of 20 to 40 second clip candidates with a
                  preview for each.
                </p>
                <div className="reel-inline">
                  <label className="button button-primary reel-file">
                    <Icon name="upload" size={15} /> {busy === 'upload-recording' ? 'Uploading…' : 'Upload long recording'}
                    <input
                      accept="video/mp4,video/quicktime,video/webm,video/x-matroska,video/x-m4v"
                      disabled={busy !== null}
                      onChange={(event) => void uploadFile('recording', event)}
                      type="file"
                    />
                  </label>
                  {recordingUpload && (
                    <span className="reel-upload-name">
                      {recordingUpload.filename} · {recordingUpload.duration ? `${recordingUpload.duration.toFixed(1)}s · ` : ''}
                      {fmtBytes(recordingUpload.size_bytes)}
                      {recordingUpload.note ? ` · ${recordingUpload.note}` : ''}
                    </span>
                  )}
                </div>
                <label className="field field-wide" htmlFor="reel-recording-title">
                  <span>Recording title (optional)</span>
                  <input
                    id="reel-recording-title"
                    onChange={(event) => setTitle(event.target.value)}
                    placeholder="Friday stream · build in public"
                    value={title}
                  />
                </label>
              </>
            )}

            <div className="form-actions">
              <button
                className="button button-primary"
                disabled={busy !== null || !toolsState.ready.render}
                onClick={() => void onStart()}
                type="button"
              >
                {mode === 'clips' ? (
                  <>
                    <Icon name="search" size={15} /> {busy === 'job' ? 'Starting…' : 'Find clip candidates'}
                  </>
                ) : (
                  <>
                    <Icon name="film" size={15} /> {busy === 'job' ? 'Starting preview…' : 'Render preview'}
                  </>
                )}
              </button>
              <span className="panel-note">
                {toolsState.ready.render
                  ? 'Preview runs in the background at 540x960. You approve it before the final 1080x1920 render.'
                  : 'The render step is not available on this server. Use the local runner and the library folder.'}
              </span>
            </div>
          </div>

          <section aria-labelledby="reel-jobs-title" className="reel-jobs-section">
            <div className="reel-jobs-head">
              <h3 className="panel-title" id="reel-jobs-title">
                Past renders
              </h3>
              <div className="reel-jobs-head-actions">
                <span className="panel-tag">{jobs.length} shown</span>
                <button
                  className="button reel-btn-small"
                  disabled={busy !== null}
                  onClick={() => void refresh(true)}
                  type="button"
                >
                  <Icon name="refresh" size={14} /> Refresh
                </button>
              </div>
            </div>
            {jobs.length === 0 ? (
              <p className="empty-state">
                No renders yet. Start a preview above, or let the local runner drop finished files in the library
                folder.
              </p>
            ) : (
              <div className="reel-job-list">
                {jobs.map((job) => (
                  <ReelJobCard
                    busy={busy}
                    job={job}
                    key={`${job.local ? 'local' : 'job'}-${job.id}`}
                    onApprove={(item) => void onApprove(item)}
                    onDelete={(item) => void onDelete(item)}
                    onPreviewClip={(item, candidate) => void onPreviewClip(item, candidate)}
                    onSpec={(item) => void onSpec(item)}
                  />
                ))}
              </div>
            )}
          </section>

          <p className="panel-note">
            This page does not connect to Instagram or any social account. No auto-post exists for reels.
          </p>
        </>
      )}
    </section>
  )
}
