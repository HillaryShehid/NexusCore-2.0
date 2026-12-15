import type { ChatMessage } from '../../lib/api'
import { ATTACHMENT_MARKER } from './panelModel'

export default function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === 'user'
  const suffix = `\n\n${ATTACHMENT_MARKER}`
  const hasAttachment = isUser && message.content.endsWith(suffix)
  const body = hasAttachment ? message.content.slice(0, -suffix.length) : message.content
  return (
    <div className={`nx-message-row flex ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`nx-bubble max-w-[86%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
          isUser ? 'nx-bubble-user' : 'nx-bubble-assistant'
        } ${
          isUser
            ? 'border border-teal/20 bg-teal/10 text-slate-100'
            : 'border border-line bg-ink/70 text-slate-300'
        }`}
      >
        <p className="whitespace-pre-wrap">{body}</p>
        {hasAttachment && (
          <p className="mt-1 text-[9px] uppercase tracking-[0.14em] text-teal/60">
            Image attached
          </p>
        )}
        {message.unread && message.source === 'reminder' && (
          <p className="mt-1 text-[9px] uppercase tracking-[0.14em] text-teal/70">
            New reminder
          </p>
        )}
      </div>
    </div>
  )
}

