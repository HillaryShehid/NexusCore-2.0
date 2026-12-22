import type { ChatMessage } from '../../lib/api'
import NairReplyLine from '../NairReplyLine'
import { ATTACHMENT_MARKER } from './panelModel'

const IMAGE_MARKDOWN =
  /(!\[([^\]]*)\]\(((?:https?:\/\/|\/s\/assets\/)[^\s)]+)\))/g

function renderMessageBody(body: string) {
  const parts: React.ReactNode[] = []
  let last = 0
  let match: RegExpExecArray | null
  IMAGE_MARKDOWN.lastIndex = 0
  while ((match = IMAGE_MARKDOWN.exec(body)) !== null) {
    if (match.index > last) {
      parts.push(
        <span className="whitespace-pre-wrap" key={`text-${last}`}>
          {body.slice(last, match.index)}
        </span>,
      )
    }
    const alt = match[2] || 'Generated image'
    const src = match[3]
    parts.push(
      <a
        className="nx-bubble-image-link"
        href={src}
        key={`image-${match.index}`}
        rel="noreferrer noopener"
        target="_blank"
      >
        <img
          alt={alt}
          className="nx-bubble-image"
          loading="lazy"
          src={src}
        />
      </a>,
    )
    last = match.index + match[0].length
  }
  if (last === 0) {
    return <p className="whitespace-pre-wrap">{body}</p>
  }
  if (last < body.length) {
    parts.push(
      <span className="whitespace-pre-wrap" key={`text-${last}`}>
        {body.slice(last)}
      </span>,
    )
  }
  return <>{parts}</>
}

export default function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === 'user'
  const suffix = `\n\n${ATTACHMENT_MARKER}`
  const hasAttachment = isUser && message.content.endsWith(suffix)
  const body = hasAttachment ? message.content.slice(0, -suffix.length) : message.content
  const showNair = !isUser && Boolean(message.nair) && message.source !== 'reminder'

  const bubble = (
    <div
      className={`nx-bubble rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
        isUser ? 'max-w-[86%] nx-bubble-user' : 'nx-bubble-assistant'
      } ${
        isUser
          ? 'border border-teal/20 bg-teal/10 text-slate-100'
          : 'border border-line bg-ink/70 text-slate-300'
      }`}
    >
      {isUser || !body.includes('![') ? (
        <p className="whitespace-pre-wrap">{body}</p>
      ) : (
        renderMessageBody(body)
      )}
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
  )

  if (isUser) {
    return <div className="nx-message-row flex justify-end">{bubble}</div>
  }

  return (
    <div className="nx-message-row flex justify-start">
      <div className="nx-message-stack">
        {bubble}
        {showNair && message.nair && <NairReplyLine routing={message.nair} />}
      </div>
    </div>
  )
}
