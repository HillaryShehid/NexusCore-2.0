import type { ChangeEvent, FormEvent, RefObject } from 'react'

type Props = {
  error: string | null
  retryLeft: number
  image: string | null
  imageName: string | null
  imageError: string | null
  document: string | null
  documentName: string | null
  documentError: string | null
  speaking: boolean
  voiceError: string | null
  speechNote: string | null
  wakeWord: string
  wakeEnabled: boolean
  onToggleWake: () => void
  listening: boolean
  sending: boolean
  input: string
  speechRecognitionAvailable: boolean
  filePickerRef: RefObject<HTMLInputElement | null>
  documentPickerRef: RefObject<HTMLInputElement | null>
  composerInputRef: RefObject<HTMLInputElement | null>
  onPickImage: (event: ChangeEvent<HTMLInputElement>) => void
  onRemoveImage: () => void
  onPickDocument: (event: ChangeEvent<HTMLInputElement>) => void
  onRemoveDocument: () => void
  onStopSpeaking: () => void
  onToggleVoice: () => void
  onInputChange: (value: string) => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
}

export default function ChatComposer({
  error,
  retryLeft,
  image,
  imageName,
  imageError,
  document,
  documentName,
  documentError,
  speaking,
  voiceError,
  speechNote,
  wakeWord,
  wakeEnabled,
  onToggleWake,
  listening,
  sending,
  input,
  speechRecognitionAvailable,
  filePickerRef,
  documentPickerRef,
  composerInputRef,
  onPickImage,
  onRemoveImage,
  onPickDocument,
  onRemoveDocument,
  onStopSpeaking,
  onToggleVoice,
  onInputChange,
  onSubmit,
}: Props) {
  return (
    <>
            {error && (
              <p
                className="border-t border-rose-500/20 bg-rose-500/10 px-4 py-2.5 text-[11px] leading-relaxed text-rose-200"
                role="alert"
              >
                {error}
                {retryLeft > 0
                  ? ` Retry in ${retryLeft} second${retryLeft === 1 ? '' : 's'}.`
                  : ''}
              </p>
            )}

            {image && (
              <div className="flex items-center gap-2 border-t border-line px-3 py-2">
                <img
                  alt="Attached preview"
                  className="h-10 w-10 rounded-lg border border-line object-cover"
                  src={image}
                />
                <p className="min-w-0 flex-1 truncate text-[10px] text-slate-500">{imageName}</p>
                <button
                  aria-label="Remove image"
                  className="rounded-lg border border-line px-2 py-1 text-[10px] text-slate-400 hover:border-rose-400/40 hover:text-rose-200"
                  onClick={onRemoveImage}
                  type="button"
                >
                  Remove
                </button>
              </div>
            )}

            {imageError && (
              <p className="border-t border-amber-400/20 bg-amber-400/10 px-3 py-1.5 text-[10px] text-amber-200">
                {imageError}
              </p>
            )}

            {document && (
              <div className="nx-doc-row flex items-center gap-2 border-t border-line px-3 py-2">
                <span className="nx-doc-chip">
                  <svg aria-hidden="true" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
                    <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
                    <path d="M14 3v5h5" />
                  </svg>
                  <span className="nx-doc-chip-name">{documentName}</span>
                  <span className="nx-doc-chip-meta">Ready to send</span>
                </span>
                <button
                  aria-label="Remove document"
                  className="ml-auto rounded-lg border border-line px-2 py-1 text-[10px] text-slate-400 hover:border-rose-400/40 hover:text-rose-200"
                  onClick={onRemoveDocument}
                  type="button"
                >
                  Remove
                </button>
              </div>
            )}

            {documentError && (
              <p
                className="border-t border-amber-400/20 bg-amber-400/10 px-3 py-1.5 text-[10px] text-amber-200"
                role="alert"
              >
                {documentError}
              </p>
            )}

            {speaking && (
              <div className="flex items-center justify-between gap-2 border-t border-teal/15 bg-teal/[0.04] px-3 py-2">
                <p className="text-[10px] text-teal/80">Nexus is speaking…</p>
                <button
                  aria-label="Stop voice"
                  className="rounded-lg border border-teal/30 px-2 py-1 text-[10px] text-teal transition hover:bg-teal/10"
                  onClick={onStopSpeaking}
                  type="button"
                >
                  Stop voice
                </button>
              </div>
            )}

            {voiceError ? (
              <p
                className="border-t border-amber-400/20 bg-amber-400/10 px-3 py-1.5 text-[10px] text-amber-200"
                role="status"
              >
                {voiceError}
              </p>
            ) : speechNote ? (
              <p className="border-t border-line px-3 py-1.5 text-[10px] text-slate-500">
                {speechNote}
              </p>
            ) : null}

            <form
              className="nx-composer flex items-end gap-2 border-t border-line px-3 py-3"
              data-tour="chat-composer"
              onSubmit={onSubmit}
            >
              <input
                accept="image/png,image/jpeg,image/webp,image/gif"
                aria-label="Image file"
                className="sr-only"
                onChange={onPickImage}
                ref={filePickerRef}
                type="file"
              />
              <input
                accept=".pdf,.docx,.txt,.md,.csv,.json,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown,text/csv,application/json"
                aria-label="Document file"
                className="sr-only"
                onChange={onPickDocument}
                ref={documentPickerRef}
                type="file"
              />
              <button
                aria-label="Attach image"
                className="shrink-0 rounded-xl border border-line px-2.5 py-2 text-xs text-slate-400 transition hover:border-teal/30 hover:text-teal"
                onClick={() => filePickerRef.current?.click()}
                type="button"
              >
                Image
              </button>
              <button
                aria-label="Attach document"
                className="shrink-0 rounded-xl border border-line px-2.5 py-2 text-xs text-slate-400 transition hover:border-teal/30 hover:text-teal"
                title="PDF, DOCX, TXT, MD, CSV or JSON up to 5 MB"
                onClick={() => documentPickerRef.current?.click()}
                type="button"
              >
                File
              </button>
              <button
                aria-label={
                  wakeEnabled
                    ? `Turn off wake word ${wakeWord}`
                    : `Turn on wake word ${wakeWord}`
                }
                className={`shrink-0 rounded-xl border px-2 py-2 text-[10px] transition disabled:cursor-not-allowed disabled:opacity-40 ${
                  wakeEnabled
                    ? 'border-jade/50 bg-jade/15 text-jade'
                    : 'border-line text-slate-400 hover:border-jade/30 hover:text-jade'
                }`}
                disabled={!speechRecognitionAvailable || sending || retryLeft > 0}
                onClick={onToggleWake}
                title={`Browser mic listens for “${wakeWord}”. Audio stays in the browser until the wake word is heard.`}
                type="button"
              >
                {wakeEnabled ? 'Wake on' : 'Wake'}
              </button>
              <button
                aria-label={listening ? 'Stop voice input' : 'Start voice input'}
                className={`shrink-0 rounded-xl border px-2.5 py-2 text-[10px] transition disabled:cursor-not-allowed disabled:opacity-40 ${
                  listening
                    ? 'border-teal/40 bg-teal/15 text-teal'
                    : 'border-line text-slate-400 hover:border-teal/30 hover:text-teal'
                }`}
                disabled={!speechRecognitionAvailable || sending || retryLeft > 0}
                onClick={onToggleVoice}
                type="button"
              >
                {listening ? 'Stop' : 'Mic'}
              </button>
              <input
                aria-label="Message Nexus"
                className="nx-composer-input min-w-0 flex-1 rounded-xl border border-line bg-ink/70 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-teal/40 focus:outline-none"
                onChange={(event) => onInputChange(event.target.value)}
                placeholder="Message Nexus…"
                ref={composerInputRef}
                value={input}
              />
              <button
                className="shrink-0 rounded-xl border border-teal/30 bg-teal/10 px-3.5 py-2 text-xs font-medium text-teal transition hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-40"
                disabled={
                  sending || retryLeft > 0 || (input.trim().length === 0 && !image && !document)
                }
                type="submit"
              >
                Send
              </button>
            </form>
    </>
  )
}
