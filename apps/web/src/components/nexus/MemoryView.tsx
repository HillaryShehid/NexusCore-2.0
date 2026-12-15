import type { Memory } from '../../lib/api'

type Props = {
  loading: boolean
  memories: Memory[]
  forgettingId: number | null
  error: string | null
  onForget: (id: number) => void
}

export default function MemoryView({ loading, memories, forgettingId, error, onForget }: Props) {
  return (
        <div className="flex-1 overflow-y-auto px-3 py-3">
          <p className="px-1 pb-2 text-[10px] leading-relaxed text-slate-500">
            Facts Nexus keeps between conversations. It saves one only when the model
            explicitly marks it, so mock replies never write memory.
          </p>

          {loading && (
            <p className="px-1 text-[11px] text-slate-500">Loading memories…</p>
          )}

          {!loading && memories.length === 0 && (
            <p className="px-1 text-[11px] leading-relaxed text-slate-500">
              Nothing remembered yet. Replies only mark a fact when a real model writes one,
              so add a key on the NexusRoute page and tell Nexus something durable — it should
              appear here.
            </p>
          )}

          <ul className="space-y-2">
            {memories.map((memory) => (
              <li
                className="flex items-start gap-2 rounded-xl border border-line bg-ink/50 px-3 py-2"
                key={memory.id}
              >
                <p className="flex-1 text-[11px] leading-relaxed text-slate-300">
                  {memory.fact}
                </p>
                <button
                  aria-label={`Forget ${memory.fact}`}
                  className="rounded-lg border border-line px-1.5 py-0.5 text-[10px] text-slate-500 transition hover:border-rose-400/40 hover:text-rose-200 disabled:opacity-40"
                  disabled={forgettingId === memory.id}
                  onClick={() => void onForget(memory.id)}
                  type="button"
                >
                  Forget
                </button>
              </li>
            ))}
          </ul>

          {error && (
            <p
              className="mt-2 rounded-lg border border-rose-500/20 bg-rose-500/10 px-3 py-2 text-[11px] leading-relaxed text-rose-200"
              role="alert"
            >
              {error}
            </p>
          )}
        </div>
  )
}
