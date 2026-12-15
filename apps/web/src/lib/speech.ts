/** Thin wrappers around the browser's built-in speech APIs.
 *
 * No network service and no key: recognition and synthesis stay in the browser.
 * Firefox has no speech recognition, so support is checked before the mic is
 * enabled instead of failing silently.
 */

export type RecognitionResultEvent = {
  resultIndex: number
  results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>
}

export type RecognitionErrorEvent = { error?: string }

export type SpeechRecognitionLike = {
  continuous: boolean
  interimResults: boolean
  lang: string
  onresult: ((event: RecognitionResultEvent) => void) | null
  onerror: ((event: RecognitionErrorEvent) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

type RecognitionConstructor = new () => SpeechRecognitionLike

type SpeechScope = Window & {
  SpeechRecognition?: RecognitionConstructor
  webkitSpeechRecognition?: RecognitionConstructor
}

import { isDemoMode, isDemoPath } from './api'

export type SpeechSupport = { recognition: boolean; synthesis: boolean }

function voiceDisabled(): boolean {
  if (isDemoMode()) {
    return true
  }
  if (typeof window === 'undefined') {
    return true
  }
  return isDemoPath()
}

export function speechSupport(): SpeechSupport {
  if (voiceDisabled()) {
    return { recognition: false, synthesis: false }
  }
  const scope = window as SpeechScope
  return {
    recognition:
      typeof scope.SpeechRecognition === 'function' ||
      typeof scope.webkitSpeechRecognition === 'function',
    synthesis:
      typeof window.speechSynthesis?.speak === 'function' &&
      typeof window.SpeechSynthesisUtterance === 'function',
  }
}

export function createSpeechRecognition(): SpeechRecognitionLike | null {
  if (voiceDisabled()) {
    return null
  }
  const scope = window as SpeechScope
  const Constructor = scope.SpeechRecognition ?? scope.webkitSpeechRecognition
  return Constructor ? new Constructor() : null
}
