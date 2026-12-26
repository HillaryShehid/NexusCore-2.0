import { createElement, useMemo, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { ChatDocumentInfo, ChatMessage } from '../../lib/api'
import {
  parseInline,
  parseMessage,
  type InlineToken,
  type MessageBlock,
} from '../../lib/messageFormat'
import NairReplyLine from '../NairReplyLine'
import { ATTACHMENT_MARKER, DOCUMENT_MARKER } from './panelModel'

function formatBytes(size: number): string {
  if (!Number.isFinite(size) || size <= 0) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(1)} MB`
}

function documentMeta(doc: ChatDocumentInfo): string {
  if (doc.status !== 'ready') return 'Not read'
  const count =
    doc.count != null && doc.count_unit
      ? `${doc.count} ${doc.count_unit}`
      : ''
  return [formatBytes(doc.size_bytes), count].filter(Boolean).join(' · ')
}

function DocChip({ doc }: { doc: ChatDocumentInfo }) {
  const failed = doc.status !== 'ready'
  return (
    <span className={`nx-doc-chip${failed ? ' is-failed' : ''}`}>
      <svg aria-hidden="true" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
        <path d="M14 3v5h5" />
      </svg>
      <span className="nx-doc-chip-name">{doc.name}</span>
      <span className="nx-doc-chip-meta">{documentMeta(doc)}</span>
      {failed && doc.error && <span className="nx-doc-chip-error">{doc.error}</span>}
    </span>
  )
}

const IMAGE_MARKDOWN =
  /(!\[([^\]]*)\]\(((?:https?:\/\/|\/s\/assets\/)[^\s)]+)\))/g

function renderImage(alt: string, src: string, key: string): ReactNode {
  return (
    <a
      className="nx-bubble-image-link"
      href={src}
      key={key}
      rel="noreferrer noopener"
      target="_blank"
    >
      <img
        alt={alt || 'Generated image'}
        className="nx-bubble-image"
        loading="lazy"
        src={src}
      />
    </a>
  )
}

function renderInlineTokens(tokens: InlineToken[], keyPrefix: string): ReactNode[] {
  return tokens.map((token, index) => {
    const key = `${keyPrefix}-${index}`
    if (token.type === 'text') return token.text
    if (token.type === 'code') return <code key={key}>{token.text}</code>
    if (token.type === 'strong') {
      return <strong key={key}>{renderInlineTokens(parseInline(token.text), key)}</strong>
    }
    if (token.type === 'em') {
      return <em key={key}>{renderInlineTokens(parseInline(token.text), key)}</em>
    }
    if (token.type === 'del') {
      return <del key={key}>{renderInlineTokens(parseInline(token.text), key)}</del>
    }
    if (token.type === 'link') {
      const external = /^https?:\/\//i.test(token.href)
      return (
        <a
          href={token.href}
          key={key}
          rel={external ? 'noreferrer noopener' : undefined}
          target={external ? '_blank' : undefined}
        >
          {renderInlineTokens(parseInline(token.text), key)}
        </a>
      )
    }
    return renderImage(token.alt, token.src, key)
  })
}

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  return renderInlineTokens(parseInline(text), keyPrefix)
}

function renderBlocks(blocks: MessageBlock[]): ReactNode[] {
  return blocks.map((block, index) => {
    const key = `block-${index}`
    if (block.type === 'paragraph') {
      return <p key={key}>{renderInline(block.text, key)}</p>
    }
    if (block.type === 'heading') {
      const tag = `h${Math.min(6, Math.max(1, block.level))}`
      return createElement(
        tag,
        { className: `nx-md-heading nx-md-heading-${block.level}`, key },
        renderInline(block.text, key),
      )
    }
    if (block.type === 'list') {
      return createElement(
        block.ordered ? 'ol' : 'ul',
        { key },
        block.items.map((item, itemIndex) => (
          <li key={`${key}-item-${itemIndex}`}>
            {renderInline(item, `${key}-item-${itemIndex}`)}
          </li>
        )),
      )
    }
    if (block.type === 'code') {
      return (
        <pre key={key}>
          <code className={block.lang ? `language-${block.lang}` : undefined}>
            {block.text}
          </code>
        </pre>
      )
    }
    if (block.type === 'image') {
      return renderImage(block.alt, block.src, key)
    }
    return <hr key={key} />
  })
}

/** Plain user text, with the existing inline image markdown support. */
function renderUserBody(body: string) {
  if (!body.includes('![')) {
    return <p className="whitespace-pre-wrap">{body}</p>
  }
  const parts: ReactNode[] = []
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
    parts.push(renderImage(match[2] || 'Generated image', match[3], `image-${match.index}`))
    last = match.index + match[0].length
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
  const docSuffix = `\n\n${DOCUMENT_MARKER}`
  const hasDocMarker = isUser && message.content.endsWith(docSuffix)
  let body = hasDocMarker ? message.content.slice(0, -docSuffix.length) : message.content
  const suffix = `\n\n${ATTACHMENT_MARKER}`
  const hasAttachment = isUser && body.endsWith(suffix)
  if (hasAttachment) body = body.slice(0, -suffix.length)
  const documentInfo =
    isUser && (message.document || hasDocMarker)
      ? message.document ?? {
          name: 'Document',
          kind: '',
          size_bytes: 0,
          status: 'ready',
          error: '',
        }
      : null
  const showNair = !isUser && Boolean(message.nair) && message.source !== 'reminder'
  const pasteId = isUser ? message.paste_id ?? null : null
  const pasteShort = pasteId
    ? body.replace(/\s*·\s*open in Paste bin\s*$/i, '').trim()
    : body
  const blocks = useMemo(
    () => (isUser ? [] : parseMessage(body)),
    [body, isUser],
  )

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
      {isUser ? (
        pasteId ? (
          <p className="nx-paste-line">
            {pasteShort || 'Pasted text'} ·{' '}
            <Link
              className="nx-paste-open"
              to={`/paste-bin?paste=${encodeURIComponent(pasteId)}`}
            >
              open in Paste bin
            </Link>
          </p>
        ) : (
          renderUserBody(body)
        )
      ) : (
        <div className="nx-message-body">{renderBlocks(blocks)}</div>
      )}
      {documentInfo && (
        <div className="mt-1.5">
          <DocChip doc={documentInfo} />
        </div>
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
        {showNair && message.nair && (
          <div className="nx-message-nair">
            <NairReplyLine routing={message.nair} />
          </div>
        )}
      </div>
    </div>
  )
}
