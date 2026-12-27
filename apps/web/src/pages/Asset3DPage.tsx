import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  checkAsset3DHealth,
  generateAsset3D,
  getAsset3DStatus,
  listAsset3DAssets,
  saveAsset3DSettings,
  type Asset3DStatus,
  type GeneratedAsset3D,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { asset3DPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function stateLabel(state: string): string {
  if (state === 'connected') return 'Connected'
  if (state === 'unreachable') return 'Unreachable'
  if (state === 'not_set') return 'Not set'
  return 'Not checked'
}

function Asset3DPage() {
  const [status, setStatus] = useState<Asset3DStatus | null>(null)
  const [assets, setAssets] = useState<GeneratedAsset3D[]>([])
  const [url, setUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [prompt, setPrompt] = useState('')
  const [format, setFormat] = useState('glb')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [result, setResult] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [nextStatus, listed] = await Promise.all([getAsset3DStatus(), listAsset3DAssets()])
      setStatus(nextStatus)
      setUrl((current) => (current === '' ? nextStatus.url : current))
      setAssets(listed.items ?? [])
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not read the 3D asset tool.'))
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
      const next = await saveAsset3DSettings(
        url.trim(),
        apiKey.trim() === '' ? undefined : apiKey.trim(),
      )
      setStatus(next)
      setApiKey('')
      setNotice(next.connected ? 'Saved. Your 3D server answered its health check.' : `Saved. ${next.message}`)
    } catch (cause) {
      setError(message(cause, 'Could not save the 3D server settings.'))
    } finally {
      setBusy(null)
    }
  }

  async function check() {
    setBusy('check')
    setError(null)
    setNotice(null)
    try {
      const next = await checkAsset3DHealth()
      setStatus(next)
      setNotice(next.message)
    } catch (cause) {
      setError(message(cause, 'Could not check the 3D server.'))
    } finally {
      setBusy(null)
    }
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!prompt.trim()) return
    setBusy('generate')
    setError(null)
    setNotice(null)
    setResult(null)
    try {
      const created = await generateAsset3D(prompt.trim(), format)
      setResult(created.message)
      if (created.ok && created.asset) {
        setAssets((current) => [created.asset as GeneratedAsset3D, ...current])
        setNotice(`Generated ${created.asset.format.toUpperCase()} · ${created.asset.bytes.toLocaleString()} bytes.`)
        setPrompt('')
      }
    } catch (cause) {
      setError(message(cause, 'Could not generate the 3D asset.'))
    } finally {
      setBusy(null)
    }
  }

  const state = status?.state ?? 'unchecked'
  return (
    <section aria-labelledby="asset3d-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={asset3DPage} />
        <p className="eyebrow">Tools</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="asset3d-title">
            3D assets
          </h1>
          <span className={`panel-tag tool-state tool-state--${state}`}>
            {loading ? 'Checking' : stateLabel(state)}
          </span>
        </div>
        <p className="section-lede">
          Turn a text prompt into a real GLB or GLTF file through your own free text-to-3D
          server. Nexus reuses the ComfyUI server-URL pattern: save the URL, check it for real,
          then generate. It uses the same GPU host as your other self-hosted tools.
        </p>
      </header>

      <div className="tools-grid">
        <section className="panel tool-card" aria-labelledby="asset3d-server-title">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="asset3d-server-title">
                3D server
              </h2>
              <p className="panel-note">{status?.pipeline || 'Free open-source text-to-3D runs on your GPU host.'}</p>
            </div>
            <span className={`panel-tag tool-state tool-state--${state}`}>{stateLabel(state)}</span>
          </div>
          <p className="panel-note">
            Needs your machine or a GPU host. Nexus cannot host Hunyuan3D, TRELLIS or a ComfyUI
            3D workflow, so it never pretends a model exists. Without a reachable server, no
            asset is generated.
          </p>
          {status?.message && (
            <p className="panel-note" role="status">
              {status.message}
            </p>
          )}
          <form className="form-grid" onSubmit={save}>
            <label className="field field-wide" htmlFor="asset3d-url">
              <span>3D server URL</span>
              <input
                id="asset3d-url"
                onChange={(event) => setUrl(event.target.value)}
                placeholder="http://192.168.1.20:8080 or https://3d.example.com"
                type="url"
                value={url}
              />
            </label>
            <label className="field field-wide" htmlFor="asset3d-key">
              <span>Optional API key {status?.key_set ? '(saved — leave empty to keep it)' : ''}</span>
              <input
                autoComplete="off"
                id="asset3d-key"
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
          <p className="panel-note">
            Server contract: <code>GET /health</code> returns 200, and <code>POST /generate</code>{' '}
            accepts <code>{'{ prompt, format }'}</code> and returns a GLB/GLTF file or{' '}
            <code>glb_base64</code>/<code>gltf_base64</code>. Other GPU tools live on{' '}
            <Link to="/tools">Tools</Link>.
          </p>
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

        <section className="panel tool-card" aria-labelledby="asset3d-make-title">
          <div className="panel-head">
            <div>
              <h2 className="panel-title" id="asset3d-make-title">
                Make an asset
              </h2>
              <p className="panel-note">A prompt becomes a downloadable GLB or GLTF file.</p>
            </div>
          </div>
          <form className="form-grid" onSubmit={generate}>
            <label className="field field-wide" htmlFor="asset3d-prompt">
              <span>Describe the 3D asset</span>
              <textarea
                id="asset3d-prompt"
                maxLength={1200}
                onChange={(event) => setPrompt(event.target.value)}
                placeholder="A rounded brass desk lamp with a dark green shade, game-ready, low poly."
                rows={5}
                value={prompt}
              />
            </label>
            <label className="field" htmlFor="asset3d-format">
              <span>Format</span>
              <select id="asset3d-format" onChange={(event) => setFormat(event.target.value)} value={format}>
                <option value="glb">GLB</option>
                <option value="gltf">GLTF</option>
              </select>
            </label>
            <div className="form-actions">
              <button
                className="button button-primary"
                disabled={busy !== null || !prompt.trim()}
                type="submit"
              >
                {busy === 'generate' ? 'Generating…' : 'Generate 3D asset'}
              </button>
            </div>
          </form>
          {result && (
            <p className="panel-note" role="status">
              {result}
            </p>
          )}
        </section>
      </div>

      <section className="panel" aria-labelledby="asset3d-assets-title">
        <div className="panel-head">
          <h2 className="panel-title" id="asset3d-assets-title">
            Generated assets
          </h2>
          <span className="panel-tag">{assets.length}</span>
        </div>
        {assets.length === 0 ? (
          <p className="panel-note">
            No 3D assets yet. When your GPU server returns a real file, it is saved here.
          </p>
        ) : (
          <ul className="plain-list">
            {assets.map((asset) => (
              <li key={asset.id}>
                <strong>{asset.title}</strong> · {asset.format.toUpperCase()} ·{' '}
                {asset.bytes.toLocaleString()} bytes · {asset.created_at}{' '}
                <a className="inline-link" href={asset.download_url} download>
                  Download
                </a>
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  )
}

export default Asset3DPage
