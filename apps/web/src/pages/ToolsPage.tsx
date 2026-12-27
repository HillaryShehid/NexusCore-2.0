import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  checkComfyHealth,
  checkOmniVoiceHealth,
  getComfyStatus,
  getOmniVoiceStatus,
  saveComfySettings,
  saveOmniVoiceSettings,
  type GpuToolStatus,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { toolsPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function stateLabel(state: string): string {
  if (state === 'connected') return 'Connected'
  if (state === 'unreachable') return 'Unreachable'
  if (state === 'not_set') return 'Not set'
  return 'Not checked'
}

function OmniVoiceCard() {
  const [status, setStatus] = useState<GpuToolStatus | null>(null)
  const [url, setUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const next = await getOmniVoiceStatus()
      setStatus(next)
      setUrl((current) => (current === '' ? next.url : current))
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not read the OmniVoice status.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy('save')
    setError(null)
    setNotice(null)
    try {
      const next = await saveOmniVoiceSettings(
        url.trim(),
        apiKey.trim() === '' ? undefined : apiKey.trim(),
      )
      setStatus(next)
      setApiKey('')
      setNotice(
        next.connected
          ? 'Saved. OmniVoice answered its health check.'
          : `Saved. ${next.message}`,
      )
    } catch (cause) {
      setError(message(cause, 'Could not save the OmniVoice settings.'))
    } finally {
      setBusy(null)
    }
  }

  async function check() {
    setBusy('check')
    setError(null)
    setNotice(null)
    try {
      const next = await checkOmniVoiceHealth()
      setStatus(next)
      setNotice(next.message)
    } catch (cause) {
      setError(message(cause, 'Could not check OmniVoice.'))
    } finally {
      setBusy(null)
    }
  }

  const state = status?.state ?? 'unchecked'
  return (
    <section className="panel tool-card" aria-labelledby="tool-omni-title">
      <div className="panel-head">
        <div>
          <h2 className="panel-title" id="tool-omni-title">
            OmniVoice
          </h2>
          <p className="panel-note">
            Free open-source voice cloner and speaker. Clones a voice from a few seconds of
            audio and speaks 600+ languages through your own server.
          </p>
        </div>
        <span className={`panel-tag tool-state tool-state--${state}`}>
          {loading ? 'Checking' : stateLabel(state)}
        </span>
      </div>
      <p className="panel-note">
        Needs your machine or a GPU host. Nexus cannot host OmniVoice, so it only works while
        your server is on and answers its health check. When it is not connected, Nexus falls
        back to the free edge-tts voice and says which one it used.
      </p>
      <p className="panel-note">
        Used by the voice receptionist voice slot (pick OmniVoice in{' '}
        <Link to="/client-addons">Client add-ons</Link>) and by reel voiceover. The assistant
        can call <code>voice_speak</code> and <code>voice_clone</code>.
      </p>
      {status && (
        <p className="panel-note" role="status">
          {status.message}
          {status.checked_url ? ` Checked: ${status.checked_url}` : ''}
        </p>
      )}
      <form className="form-grid" onSubmit={save}>
        <label className="field field-wide" htmlFor="omni-url">
          <span>OmniVoice server URL</span>
          <input
            id="omni-url"
            onChange={(event) => setUrl(event.target.value)}
            placeholder="http://192.168.1.20:8000 or https://voice.example.com"
            type="url"
            value={url}
          />
        </label>
        <label className="field field-wide" htmlFor="omni-key">
          <span>Optional API key {status?.key_set ? '(saved — leave empty to keep it)' : ''}</span>
          <input
            autoComplete="off"
            id="omni-key"
            onChange={(event) => setApiKey(event.target.value)}
            placeholder={status?.key_set ? 'Key is saved' : 'Optional key'}
            type="password"
            value={apiKey}
          />
        </label>
        <div className="form-actions">
          <button className="button button-primary" disabled={busy !== null} type="submit">
            {busy === 'save' ? 'Saving…' : 'Save'}
          </button>
          <button
            className="button"
            disabled={busy !== null || !status?.url}
            onClick={() => void check()}
            type="button"
          >
            {busy === 'check' ? 'Checking…' : 'Check connection'}
          </button>
        </div>
      </form>
      {notice && (
        <p className="panel-note" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="panel-note form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}

function ComfyCard() {
  const [status, setStatus] = useState<GpuToolStatus | null>(null)
  const [url, setUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const next = await getComfyStatus()
      setStatus(next)
      setUrl((current) => (current === '' ? next.url : current))
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not read the ComfyUI status.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy('save')
    setError(null)
    setNotice(null)
    try {
      const next = await saveComfySettings(
        url.trim(),
        apiKey.trim() === '' ? undefined : apiKey.trim(),
      )
      setStatus(next)
      setApiKey('')
      setNotice(next.connected ? 'Saved. ComfyUI answered its health check.' : `Saved. ${next.message}`)
    } catch (cause) {
      setError(message(cause, 'Could not save the ComfyUI settings.'))
    } finally {
      setBusy(null)
    }
  }

  async function check() {
    setBusy('check')
    setError(null)
    setNotice(null)
    try {
      const next = await checkComfyHealth()
      setStatus(next)
      setNotice(next.message)
    } catch (cause) {
      setError(message(cause, 'Could not check ComfyUI.'))
    } finally {
      setBusy(null)
    }
  }

  const state = status?.state ?? 'unchecked'
  return (
    <section className="panel tool-card" aria-labelledby="tool-comfy-title">
      <div className="panel-head">
        <div>
          <h2 className="panel-title" id="tool-comfy-title">
            ComfyUI
          </h2>
          <p className="panel-note">
            Free open-source image generation through a node workflow. The assistant tool{' '}
            <code>comfy_image</code> sends prompts to the ComfyUI <code>/prompt</code> API and
            returns the finished image.
          </p>
        </div>
        <span className={`panel-tag tool-state tool-state--${state}`}>
          {loading ? 'Checking' : stateLabel(state)}
        </span>
      </div>
      <p className="panel-note">
        Needs your machine or a GPU host. Nexus cannot host ComfyUI, so it only works while your
        server is on and answers its health check. When it is not connected, Nexus falls back to
        the existing free Pollinations pipeline (then AI Horde) and says which one produced the image.
      </p>
      <p className="panel-note">
        Workflow template: <code>backend/app/services/comfy_workflow.json</code>. Edit the
        checkpoint name, steps or size there to match your ComfyUI server.
      </p>
      {status && (
        <p className="panel-note" role="status">
          {status.message}
          {status.checked_url ? ` Checked: ${status.checked_url}` : ''}
        </p>
      )}
      <form className="form-grid" onSubmit={save}>
        <label className="field field-wide" htmlFor="comfy-url">
          <span>ComfyUI server URL</span>
          <input
            id="comfy-url"
            onChange={(event) => setUrl(event.target.value)}
            placeholder="http://192.168.1.20:8188 or https://comfy.example.com"
            type="url"
            value={url}
          />
        </label>
        <label className="field field-wide" htmlFor="comfy-key">
          <span>Optional API key {status?.key_set ? '(saved — leave empty to keep it)' : ''}</span>
          <input
            autoComplete="off"
            id="comfy-key"
            onChange={(event) => setApiKey(event.target.value)}
            placeholder={status?.key_set ? 'Key is saved' : 'Optional key'}
            type="password"
            value={apiKey}
          />
        </label>
        <div className="form-actions">
          <button className="button button-primary" disabled={busy !== null} type="submit">
            {busy === 'save' ? 'Saving…' : 'Save'}
          </button>
          <button
            className="button"
            disabled={busy !== null || !status?.url}
            onClick={() => void check()}
            type="button"
          >
            {busy === 'check' ? 'Checking…' : 'Check connection'}
          </button>
        </div>
      </form>
      {notice && (
        <p className="panel-note" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="panel-note form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}

function ToolsPage() {
  return (
    <div className="page tools-page">
      <header className="page-head">
        <div className="page-head-title">
          <PageHeaderIcon page={toolsPage} />
          <div>
            <h1>{toolsPage.label}</h1>
            <p>{toolsPage.description}</p>
          </div>
        </div>
      </header>
      <div className="tools-grid">
        <OmniVoiceCard />
        <ComfyCard />
        <section className="panel tool-card" aria-labelledby="tool-asset3d-title">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="tool-asset3d-title">
                3D assets
              </h2>
              <p className="panel-note">
                Turn a text prompt into a real GLB or GLTF file through your own free
                text-to-3D server. It reuses the same server-URL pattern as ComfyUI.
              </p>
            </div>
            <span className="panel-tag">GPU host</span>
          </div>
          <p className="panel-note">
            Needs your machine or a GPU host. Nexus cannot host Hunyuan3D, TRELLIS or a
            ComfyUI 3D workflow, and it never pretends a model exists.
          </p>
          <p className="panel-note">
            <Link className="button" to="/3d">
              Open 3D assets
            </Link>
          </p>
        </section>
        <section className="panel tool-card" aria-labelledby="tool-tour-title">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="tool-tour-title">
                Nexus launch tour
              </h2>
              <p className="panel-note">
                A 21-second vertical launch tour built from real Nexus screens, with
                kinetic type in the Haven palette. No invented numbers.
              </p>
            </div>
            <span className="panel-tag">Real footage</span>
          </div>
          <video
            controls
            playsInline
            poster="/reels/nexus-tour/nexus-launch-tour-cover.jpg"
            preload="metadata"
            style={{ borderRadius: 20, maxHeight: 520, width: '100%' }}
            src="/reels/nexus-tour/nexus-launch-tour.mp4"
          >
            Your browser cannot play the launch tour video.
          </video>
          <p className="panel-note">
            <a href="/reels/nexus-tour/nexus-launch-tour.mp4" rel="noreferrer" target="_blank">
              Open the MP4
            </a>{' '}
            ·{' '}
            <a href="/reels/nexus-tour/nexus-launch-tour.html" rel="noreferrer" target="_blank">
              HyperFrames composition
            </a>
          </p>
        </section>
      </div>
    </div>
  )
}

export default ToolsPage
