import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  addConnector,
  deleteConnector,
  googleSignInUrl,
  listConnectorApprovals,
  listConnectorCalls,
  listConnectors,
  listServiceConnections,
  runConnectorTool,
  setConnectorToolPolicy,
  testConnector,
  testServiceConnection,
  updateConnector,
  type ConnectorApproval,
  type ConnectorCall,
  type ConnectorRunResult,
  type ConnectorServer,
  type ConnectorTool,
  type ConnectorTransport,
  type ServiceConnection,
  type ServiceConnectionTest,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { connectorsPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function statusClass(status: string): string {
  if (status === 'connected') return 'rounded-full border border-teal/35 bg-teal/10 px-2.5 py-1 text-[11px] text-teal-200'
  if (status === 'error') return 'rounded-full border border-rose-400/35 bg-rose-400/10 px-2.5 py-1 text-[11px] text-rose-200'
  return 'rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-slate-400'
}

function connectionStatusClass(status: string): string {
  if (status === 'ready') return 'rounded-full border border-teal/35 bg-teal/10 px-2.5 py-1 text-[11px] text-teal-200'
  if (status === 'error') return 'rounded-full border border-rose-400/35 bg-rose-400/10 px-2.5 py-1 text-[11px] text-rose-200'
  return 'rounded-full border border-amber-400/35 bg-amber-400/10 px-2.5 py-1 text-[11px] text-amber-200'
}

function ConnectorsPage() {
  const [servers, setServers] = useState<ConnectorServer[]>([])
  const [calls, setCalls] = useState<ConnectorCall[]>([])
  const [approvals, setApprovals] = useState<ConnectorApproval[]>([])
  const [connections, setConnections] = useState<ServiceConnection[]>([])
  const [connectionTests, setConnectionTests] = useState<Record<string, ServiceConnectionTest>>({})
  const [connectionBusy, setConnectionBusy] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [editingId, setEditingId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [transport, setTransport] = useState<ConnectorTransport>('stdio')
  const [command, setCommand] = useState('')
  const [commandArgs, setCommandArgs] = useState('')
  const [url, setUrl] = useState('')
  const [timeoutSeconds, setTimeoutSeconds] = useState('15')
  const [saving, setSaving] = useState(false)

  const [selectedId, setSelectedId] = useState('')
  const [toolInputs, setToolInputs] = useState<Record<string, string>>({})
  const [outputs, setOutputs] = useState<Record<string, ConnectorRunResult>>({})
  const [runningTool, setRunningTool] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [listed, logged, approvalList, connectionList] = await Promise.all([
        listConnectors(),
        listConnectorCalls().catch(() => ({ calls: [] as ConnectorCall[] })),
        listConnectorApprovals().catch(() => ({ approvals: [] as ConnectorApproval[] })),
        listServiceConnections().catch(() => ({ connections: [] as ServiceConnection[] })),
      ])
      setServers(listed.servers ?? [])
      setCalls(logged.calls ?? [])
      setApprovals(approvalList.approvals ?? [])
      setConnections(connectionList.connections ?? [])
      setSelectedId((current) => {
        if (current && (listed.servers ?? []).some((item) => item.id === current)) return current
        return (listed.servers ?? [])[0]?.id ?? ''
      })
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not load connectors.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  function resetForm() {
    setEditingId(null)
    setName('')
    setTransport('stdio')
    setCommand('')
    setCommandArgs('')
    setUrl('')
    setTimeoutSeconds('15')
  }

  function startEdit(server: ConnectorServer) {
    setEditingId(server.id)
    setName(server.name)
    setTransport(server.transport)
    setCommand(server.config.command ?? '')
    setCommandArgs((server.config.args ?? []).join('\n'))
    setUrl(server.config.url ?? '')
    setTimeoutSeconds(String(server.config.timeout_seconds ?? 15))
    setNotice(null)
    setError(null)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const seconds = Number.parseInt(timeoutSeconds, 10) || 15
      const config =
        transport === 'stdio'
          ? { command, args: commandArgs.split(/\s+/).filter(Boolean), timeout_seconds: seconds }
          : { url, timeout_seconds: seconds }
      if (editingId) {
        await updateConnector(editingId, { name, transport, config })
        setNotice('Connector saved. It is off now. Test the connection, then turn it on.')
      } else {
        await addConnector({ name, transport, config })
        setNotice('Connector added. It is off by default. Test the connection, then turn it on.')
      }
      resetForm()
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not save the connector.'))
    } finally {
      setSaving(false)
    }
  }

  async function toggle(server: ConnectorServer) {
    setBusyId(server.id)
    setError(null)
    setNotice(null)
    try {
      const next = await updateConnector(server.id, { enabled: !server.enabled })
      setServers((current) => current.map((item) => (item.id === next.server.id ? next.server : item)))
      setNotice(`${next.server.name} is now ${next.server.enabled ? 'on' : 'off'}.`)
    } catch (cause) {
      setError(message(cause, 'Could not change the switch.'))
    } finally {
      setBusyId(null)
    }
  }

  async function testService(connection: ServiceConnection) {
    setConnectionBusy(connection.id)
    setError(null)
    setNotice(null)
    try {
      const result = await testServiceConnection(connection.id)
      setConnectionTests((current) => ({ ...current, [connection.id]: result }))
      await refresh()
    } catch (cause) {
      setConnectionTests((current) => ({
        ...current,
        [connection.id]: { ok: false, message: message(cause, 'Connection test failed.') },
      }))
    } finally {
      setConnectionBusy(null)
    }
  }

  async function test(server: ConnectorServer) {
    setBusyId(server.id)
    setError(null)
    setNotice(null)
    try {
      const result = await testConnector(server.id)
      if (result.status === 'queued') {
        setNotice(result.message ?? 'Test queued for your local runner. Start it on your PC to run the test.')
      } else {
        setNotice(`${server.name} connected. ${result.tool_count ?? 0} tool(s) found.`)
      }
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Connection test failed.'))
      await refresh()
    } finally {
      setBusyId(null)
    }
  }

  async function remove(server: ConnectorServer) {
    setBusyId(server.id)
    setError(null)
    setNotice(null)
    try {
      await deleteConnector(server.id)
      setNotice(`${server.name} removed.`)
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not remove the connector.'))
    } finally {
      setBusyId(null)
    }
  }

  async function changePolicy(server: ConnectorServer, tool: ConnectorTool, policy: { risky?: boolean; shell_enabled?: boolean }) {
    setBusyId(server.id)
    setError(null)
    setNotice(null)
    try {
      await setConnectorToolPolicy(server.id, tool.name, policy)
      await refresh()
      setNotice(`Saved tool permission for ${tool.name}.`)
    } catch (cause) {
      setError(message(cause, 'Could not save the tool permission.'))
    } finally {
      setBusyId(null)
    }
  }

  async function runTool(server: ConnectorServer, tool: ConnectorTool) {
    setError(null)
    setNotice(null)
    let args: Record<string, unknown> = {}
    const raw = (toolInputs[`${server.id}:${tool.name}`] ?? '').trim()
    if (raw) {
      try {
        const parsed = JSON.parse(raw)
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          setOutputs((current) => ({
            ...current,
            [`${server.id}:${tool.name}`]: { ok: false, status: 'error', error: 'Input must be a JSON object, for example {"path": "/docs"}.' },
          }))
          return
        }
        args = parsed as Record<string, unknown>
      } catch {
        setOutputs((current) => ({
          ...current,
          [`${server.id}:${tool.name}`]: { ok: false, status: 'error', error: 'Input is not valid JSON.' },
        }))
        return
      }
    }
    setRunningTool(`${server.id}:${tool.name}`)
    try {
      const result = await runConnectorTool(server.id, tool.name, args)
      setOutputs((current) => ({ ...current, [`${server.id}:${tool.name}`]: result }))
      await refresh()
    } catch (cause) {
      setOutputs((current) => ({
        ...current,
        [`${server.id}:${tool.name}`]: { ok: false, status: 'error', error: message(cause, 'The tool call failed.') },
      }))
    } finally {
      setRunningTool(null)
    }
  }

  const selected = servers.find((item) => item.id === selectedId) ?? null
  const pendingApprovals = approvals.filter((item) => item.status === 'pending')

  return (
    <section aria-labelledby="connectors-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={connectorsPage} />
        <p className="eyebrow">Tools</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="connectors-title">
            Connectors
          </h1>
          <span className="status-pill">MCP servers on your devices</span>
        </div>
        <p className="section-lede">
          Add an MCP server that runs on your PC (stdio, through the local runner) or one that
          answers over your network (http or sse). Every connector is off by default. Risky tools
          wait in the approvals list and never run until you approve. Every call is logged below.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {notice && <p className="form-note mb-3">{notice}</p>}

      <section className="panel mt-3 rounded-3xl border border-white/10" aria-labelledby="service-connections-title">
        <div className="panel-head">
          <div>
            <h2 className="panel-title" id="service-connections-title">
              Service connections
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Google, GitHub, Cloudflare and Turso on the running backend. Secrets stay in backend/.env or a local secret file and are never shown here.
            </p>
          </div>
          <button className="button button-quiet" onClick={() => void refresh()} type="button">
            Refresh
          </button>
        </div>
        {connections.length === 0 ? (
          <p className="mt-3 text-xs text-slate-400">
            {loading ? 'Loading connections...' : 'No service connections reported by the backend.'}
          </p>
        ) : (
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {connections.map((connection) => {
              const outcome = connectionTests[connection.id]
              return (
                <article className="rounded-2xl border border-white/10 bg-white/[0.02] p-3" key={connection.id}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-100">{connection.name}</h3>
                    <span className={connectionStatusClass(connection.status)}>
                      {connection.status === 'ready' ? 'Connected' : connection.status === 'error' ? 'Error' : 'Not set up'}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-slate-300">{connection.detail}</p>
                  {connection.next_step && <p className="mt-1 text-[11px] text-amber-200/85">{connection.next_step}</p>}
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <button
                      className="button button-quiet"
                      disabled={connectionBusy === connection.id}
                      onClick={() => void testService(connection)}
                      type="button"
                    >
                      {connectionBusy === connection.id ? 'Testing...' : 'Test connection'}
                    </button>
                    {connection.id === 'google' && connection.configured && (
                      <a className="button button-primary" href={googleSignInUrl()}>
                        Sign in with Google
                      </a>
                    )}
                  </div>
                  {outcome && (
                    <p className={outcome.ok ? 'mt-2 text-[11px] text-teal-200' : 'mt-2 text-[11px] text-rose-200'} role="status">
                      {outcome.message}
                    </p>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </section>

      <section className="panel mt-3 rounded-3xl border border-white/10" aria-labelledby="connector-form-title">
        <div className="panel-head">
          <div>
            <h2 className="panel-title" id="connector-form-title">
              {editingId ? 'Edit connector' : 'Add a connector'}
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              stdio servers start on your PC with the local runner. http/sse servers are called from the Nexus backend.
              Nexus never sends your saved secrets to a connector.
            </p>
          </div>
          {editingId && (
            <button className="button button-quiet" onClick={resetForm} type="button">
              Cancel edit
            </button>
          )}
        </div>
        <form className="mt-3 grid gap-3 md:grid-cols-2" onSubmit={submit}>
          <label className="text-xs text-slate-300">
            Name
            <input className="input mt-1 w-full" maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="My PC files" required value={name} />
          </label>
          <label className="text-xs text-slate-300">
            Transport
            <select className="input mt-1 w-full" onChange={(e) => setTransport(e.target.value as ConnectorTransport)} value={transport}>
              <option value="stdio">stdio (runs on your PC via local runner)</option>
              <option value="http">http (network MCP server)</option>
              <option value="sse">sse (network MCP server)</option>
            </select>
          </label>
          {transport === 'stdio' ? (
            <>
              <label className="text-xs text-slate-300">
                Command
                <input className="input mt-1 w-full font-mono" onChange={(e) => setCommand(e.target.value)} placeholder="npx" required value={command} />
              </label>
              <label className="text-xs text-slate-300">
                Arguments (space separated or one per line)
                <textarea className="input mt-1 w-full font-mono text-xs" onChange={(e) => setCommandArgs(e.target.value)} placeholder={'-y\n@modelcontextprotocol/server-filesystem\nC:\\Users\\Hilal\\Docs'} rows={3} value={commandArgs} />
              </label>
            </>
          ) : (
            <label className="text-xs text-slate-300 md:col-span-2">
              Server URL
              <input className="input mt-1 w-full font-mono" onChange={(e) => setUrl(e.target.value)} placeholder="http://192.168.1.20:8765/mcp" required type="url" value={url} />
            </label>
          )}
          <label className="text-xs text-slate-300">
            Timeout (seconds, 3 to 60)
            <input className="input mt-1 w-full" max={60} min={3} onChange={(e) => setTimeoutSeconds(e.target.value)} type="number" value={timeoutSeconds} />
          </label>
          <div className="flex items-end gap-2 md:justify-end">
            <button className="button button-primary" disabled={saving} type="submit">
              {saving ? 'Saving...' : editingId ? 'Save changes' : 'Add connector'}
            </button>
          </div>
        </form>
        <p className="mt-3 text-[11px] text-slate-500">
          For stdio: pair your PC in <Link className="text-teal-300 hover:text-teal-200" to="/local-runner">Local runner</Link>, then run{' '}
          <code>python scripts/nexus_local_runner.py --token &lt;your token&gt; --watch</code>. Test and tool calls queue for it.
        </p>
      </section>

      <section className="panel mt-5 rounded-3xl border border-white/10" aria-labelledby="connector-list-title">
        <div className="panel-head">
          <div>
            <h2 className="panel-title" id="connector-list-title">
              Your connectors
            </h2>
            <p className="mt-1 text-xs text-slate-400">{servers.length} connector(s). Off by default.</p>
          </div>
          <button className="button button-quiet" onClick={() => void refresh()} type="button">
            Refresh
          </button>
        </div>
        {loading ? (
          <p className="mt-3 text-xs text-slate-400">Loading connectors...</p>
        ) : servers.length === 0 ? (
          <p className="mt-3 text-xs text-slate-400">No connectors yet. Add one above to reach a device or app.</p>
        ) : (
          <div className="mt-3 grid gap-3">
            {servers.map((server) => (
              <article className="rounded-2xl border border-white/10 bg-white/[0.02] p-3" key={server.id}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="truncate text-sm font-semibold text-slate-100">{server.name}</h3>
                      <span className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[10px] uppercase text-slate-400">{server.transport}</span>
                      <span className={statusClass(server.status)}>{server.status}</span>
                    </div>
                    <p className="mt-1 break-all font-mono text-[11px] text-slate-500">
                      {server.transport === 'stdio' ? [server.config.command, ...(server.config.args ?? [])].join(' ') : server.config.url}
                    </p>
                    <p className="mt-1 text-[11px] text-slate-400">
                      {server.tool_count} tool(s) · Last used: {server.last_used_at ? new Date(server.last_used_at).toLocaleString() : 'never'}
                    </p>
                    {server.status_detail && <p className="mt-1 text-[11px] text-amber-200/85">{server.status_detail}</p>}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      aria-pressed={server.enabled}
                      className={server.enabled ? 'button button-primary' : 'button button-quiet'}
                      disabled={busyId === server.id}
                      onClick={() => void toggle(server)}
                      type="button"
                    >
                      {server.enabled ? 'On' : 'Off'}
                    </button>
                    <button className="button button-quiet" disabled={busyId === server.id} onClick={() => void test(server)} type="button">
                      {busyId === server.id ? 'Working...' : 'Test connection'}
                    </button>
                    <button className="button button-quiet" disabled={busyId === server.id} onClick={() => startEdit(server)} type="button">
                      Edit
                    </button>
                    <button className="button button-quiet" disabled={busyId === server.id} onClick={() => void remove(server)} type="button">
                      Remove
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="panel mt-5 rounded-3xl border border-teal/20" aria-labelledby="tool-browser-title">
        <div className="panel-head">
          <div>
            <h2 className="panel-title" id="tool-browser-title">
              Tool browser
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Pick a connected server, read its tool schemas, and run one tool by hand with JSON input. The real result or real error shows below the tool.
            </p>
          </div>
          <select
            className="input max-w-[260px]"
            onChange={(e) => setSelectedId(e.target.value)}
            value={selectedId}
            aria-label="Pick a connector"
          >
            <option value="">Pick a connector</option>
            {servers.map((server) => (
              <option key={server.id} value={server.id}>
                {server.name} ({server.status}, {server.tool_count} tools)
              </option>
            ))}
          </select>
        </div>
        {!selected ? (
          <p className="mt-3 text-xs text-slate-400">Add a connector and test its connection first.</p>
        ) : selected.status !== 'connected' ? (
          <p className="mt-3 text-xs text-amber-200/85">
            {selected.name} is {selected.status}. {selected.transport === 'stdio' ? 'Start the local runner on your PC and run Test connection.' : 'Run Test connection to load its tools.'}
          </p>
        ) : selected.tools.length === 0 ? (
          <p className="mt-3 text-xs text-slate-400">This server reported no tools.</p>
        ) : (
          <div className="mt-3 grid gap-3">
            {!selected.enabled && (
              <p className="text-[11px] text-amber-200/85">This connector is off. Turn it on in the list above before running a tool.</p>
            )}
            {selected.tools.map((tool) => {
              const key = `${selected.id}:${tool.name}`
              const output = outputs[key]
              return (
                <article className="rounded-2xl border border-white/10 bg-white/[0.02] p-3" key={key}>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-mono text-xs font-semibold text-teal-200">{tool.name}</h3>
                    {tool.risky ? (
                      <span className="rounded-full border border-amber-400/35 bg-amber-400/10 px-2 py-0.5 text-[10px] text-amber-200">Needs approval</span>
                    ) : (
                      <span className="rounded-full border border-teal/25 bg-teal/[0.06] px-2 py-0.5 text-[10px] text-teal-200">Safe to run</span>
                    )}
                    {tool.shell && (
                      <span className="rounded-full border border-rose-400/35 bg-rose-400/10 px-2 py-0.5 text-[10px] text-rose-200">
                        Shell {tool.shell_enabled ? 'enabled' : 'disabled'}
                      </span>
                    )}
                  </div>
                  {tool.description && <p className="mt-1 text-xs text-slate-300">{tool.description}</p>}
                  <details className="mt-2">
                    <summary className="cursor-pointer text-[11px] text-slate-400">Input schema</summary>
                    <pre className="mt-1 max-h-48 overflow-auto rounded-xl bg-black/30 p-2 font-mono text-[10px] text-slate-300">{JSON.stringify(tool.input_schema ?? {}, null, 2)}</pre>
                  </details>
                  <textarea
                    className="input mt-2 w-full font-mono text-xs"
                    onChange={(e) => setToolInputs((current) => ({ ...current, [key]: e.target.value }))}
                    placeholder='JSON input, for example {"path": "/docs"}'
                    rows={2}
                    value={toolInputs[key] ?? ''}
                  />
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <button
                      className="button button-primary"
                      disabled={!selected.enabled || runningTool === key || busyId === selected.id}
                      onClick={() => void runTool(selected, tool)}
                      type="button"
                    >
                      {runningTool === key ? 'Running...' : 'Run tool'}
                    </button>
                    <button className="button button-quiet" disabled={busyId === selected.id} onClick={() => void changePolicy(selected, tool, { risky: !tool.risky })} type="button">
                      {tool.risky ? 'Mark as safe' : 'Mark as risky'}
                    </button>
                    {tool.shell && (
                      <button className="button button-quiet" disabled={busyId === selected.id} onClick={() => void changePolicy(selected, tool, { shell_enabled: !tool.shell_enabled })} type="button">
                        {tool.shell_enabled ? 'Disable shell tool' : 'Enable shell tool'}
                      </button>
                    )}
                  </div>
                  {output && (
                    <div className="mt-2 rounded-xl border border-white/10 bg-black/30 p-2 text-[11px]">
                      {output.status === 'pending_approval' ? (
                        <p className="text-amber-200/90">
                          {output.message ?? 'Waiting for your approval.'} Approve it in the approvals list (Settings → Approvals).
                        </p>
                      ) : output.ok ? (
                        <>
                          <p className="font-semibold text-teal-200">
                            Result{output.status === 'queued' ? ' (queued on local runner)' : ''}
                          </p>
                          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] text-slate-200">{output.result ?? output.message ?? ''}</pre>
                        </>
                      ) : (
                        <>
                          <p className="font-semibold text-rose-200">Error ({output.status ?? 'failed'})</p>
                          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] text-rose-100">{output.error ?? output.message ?? 'The tool call failed.'}</pre>
                        </>
                      )}
                    </div>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </section>

      <section className="panel mt-5 rounded-3xl border border-white/10" aria-labelledby="connector-approvals-title">
        <div className="panel-head">
          <div>
            <h2 className="panel-title" id="connector-approvals-title">
              Approvals
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Risky tool calls wait in the existing approvals list. Nothing risky runs until you approve it.
            </p>
          </div>
          <span className="status-pill">{pendingApprovals.length} pending</span>
        </div>
        <p className="mt-3 text-xs text-slate-300">
          Open <Link className="font-semibold text-teal-300 hover:text-teal-200" to="/settings">Settings</Link> and find the Approvals list to approve or reject a pending call. After approval, Nexus runs that one tool call once and logs it below.
        </p>
        {pendingApprovals.length > 0 && (
          <ul className="mt-2 grid gap-1 text-[11px] text-slate-400">
            {pendingApprovals.map((item) => (
              <li key={item.id}>
                {item.server_name} / <span className="font-mono text-slate-300">{item.tool_name}</span> — {item.arguments_json.slice(0, 180)}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel mt-5 rounded-3xl border border-white/10" aria-labelledby="connector-log-title">
        <div className="panel-head">
          <div>
            <h2 className="panel-title" id="connector-log-title">
              Tool call log
            </h2>
            <p className="mt-1 text-xs text-slate-400">Every tool call: server, tool, input summary, ok or fail. Secret-looking input values are hidden.</p>
          </div>
          <button className="button button-quiet" onClick={() => void refresh()} type="button">
            Refresh log
          </button>
        </div>
        {calls.length === 0 ? (
          <p className="mt-3 text-xs text-slate-400">No tool calls yet.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-[11px]">
              <thead className="text-slate-500">
                <tr>
                  <th className="py-1 pr-3">Time</th>
                  <th className="py-1 pr-3">Server</th>
                  <th className="py-1 pr-3">Tool</th>
                  <th className="py-1 pr-3">Input</th>
                  <th className="py-1 pr-3">Status</th>
                  <th className="py-1 pr-3">OK</th>
                  <th className="py-1">Error</th>
                </tr>
              </thead>
              <tbody>
                {calls.map((call) => (
                  <tr className="border-t border-white/[0.06] align-top text-slate-300" key={call.id}>
                    <td className="whitespace-nowrap py-1.5 pr-3">{new Date(call.created_at).toLocaleString()}</td>
                    <td className="py-1.5 pr-3">{call.server_name}</td>
                    <td className="py-1.5 pr-3 font-mono text-teal-200">{call.tool_name}</td>
                    <td className="max-w-[260px] break-words py-1.5 pr-3 font-mono text-[10px] text-slate-400">{call.input_summary}</td>
                    <td className="py-1.5 pr-3">{call.status}</td>
                    <td className={call.ok ? 'py-1.5 pr-3 text-teal-200' : 'py-1.5 pr-3 text-rose-200'}>{call.ok ? 'ok' : 'fail'}</td>
                    <td className="max-w-[240px] break-words py-1.5 text-rose-200/90">{call.error}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </section>
  )
}

export default ConnectorsPage
