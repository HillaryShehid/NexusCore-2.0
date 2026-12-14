/**
 * The real provider pages a person opens to make a free key.
 *
 * Change a URL here and every link in the app follows. A provider without a
 * known page is left out on purpose; do not add a guessed URL.
 */

export type ProviderKeyPage = {
  name: string
  keyUrl: string
  keyLabel: string
  signupUrl?: string
  signupLabel?: string
}

const OPENROUTER_KEYS_URL = 'https://openrouter.ai/keys'
const OPENROUTER_SIGNUP_URL = 'https://openrouter.ai/sign-up'

export const PROVIDER_KEY_PAGES: Record<string, ProviderKeyPage> = {
  gemini: {
    name: 'Google Gemini',
    keyUrl: 'https://aistudio.google.com/apikey',
    keyLabel: 'Open Google AI Studio',
  },
  groq: {
    name: 'Groq',
    keyUrl: 'https://console.groq.com/keys',
    keyLabel: 'Open Groq Console',
  },
  cerebras: {
    name: 'Cerebras',
    keyUrl: 'https://cloud.cerebras.ai/',
    keyLabel: 'Open the Cerebras console',
  },
  mistral: {
    name: 'Mistral',
    keyUrl: 'https://console.mistral.ai/api-keys',
    keyLabel: 'Open Mistral API keys',
  },
  openrouter: {
    name: 'OpenRouter',
    keyUrl: OPENROUTER_KEYS_URL,
    keyLabel: 'Open OpenRouter keys',
    signupUrl: OPENROUTER_SIGNUP_URL,
    signupLabel: 'Create a free OpenRouter account',
  },
}

export const ADD_KEY_STEPS: readonly string[] = [
  'Open the provider page from this form, then sign in or make a free account.',
  'Copy the API key the provider shows.',
  'Come back to NexusRoute and paste it in the API key field under Add a key.',
  'Pick the provider, add an owner label, then press Add to pool.',
]
