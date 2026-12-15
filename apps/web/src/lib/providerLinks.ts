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
  /** API endpoint the provider expects, used to prefill the key form. */
  baseUrl: string
  signupUrl?: string
  signupLabel?: string
}

export type FreeProviderEntry = {
  id: string
  name: string
  description: string
  /** Value used by the Add a key provider field. */
  provider: string
  baseUrl: string
  keyUrl?: string
  /** Plain words shown instead of a link when no web signup page exists. */
  noSignupNote?: string
  /** Provider option label shown in the Add a key dialog for local endpoints. */
  dialogProviderLabel?: string
  /** Plain-words hint shown in the Add a key dialog for local endpoints. */
  dialogHint?: string
}

const OPENROUTER_KEYS_URL = 'https://openrouter.ai/keys'
const OPENROUTER_SIGNUP_URL = 'https://openrouter.ai/sign-up'

export const PROVIDER_KEY_PAGES: Record<string, ProviderKeyPage> = {
  gemini: {
    name: 'Google Gemini',
    keyUrl: 'https://aistudio.google.com/apikey',
    keyLabel: 'Open Google AI Studio',
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai',
  },
  groq: {
    name: 'Groq',
    keyUrl: 'https://console.groq.com/keys',
    keyLabel: 'Open Groq Console',
    baseUrl: 'https://api.groq.com/openai/v1',
  },
  cerebras: {
    name: 'Cerebras',
    keyUrl: 'https://cloud.cerebras.ai/',
    keyLabel: 'Open the Cerebras console',
    baseUrl: 'https://api.cerebras.ai/v1',
  },
  mistral: {
    name: 'Mistral',
    keyUrl: 'https://console.mistral.ai/api-keys',
    keyLabel: 'Open Mistral API keys',
    baseUrl: 'https://api.mistral.ai/v1',
  },
  openrouter: {
    name: 'OpenRouter',
    keyUrl: OPENROUTER_KEYS_URL,
    keyLabel: 'Open OpenRouter keys',
    baseUrl: 'https://openrouter.ai/api/v1',
    signupUrl: OPENROUTER_SIGNUP_URL,
    signupLabel: 'Create a free OpenRouter account',
  },
}

const CLOUD_FREE_PROVIDERS: readonly { id: string; description: string }[] = [
  { id: 'groq', description: 'Free-tier key for fast chat models.' },
  { id: 'cerebras', description: 'Free-tier key for fast open models.' },
  { id: 'gemini', description: 'Free key from Google AI Studio.' },
  { id: 'mistral', description: 'Free-tier key from the Mistral console.' },
  { id: 'openrouter', description: 'Free key for the free OpenRouter models.' },
]

/**
 * Providers shown in the free-provider finder on NexusRoute.
 *
 * Cloud providers carry their real key page. Local providers have no signup
 * page, so they carry plain words instead of a link.
 */
export const FREE_PROVIDERS: readonly FreeProviderEntry[] = [
  ...CLOUD_FREE_PROVIDERS.flatMap(({ id, description }) => {
    const page = PROVIDER_KEY_PAGES[id]
    return page
      ? [
          {
            id,
            name: page.name,
            description,
            provider: id,
            baseUrl: page.baseUrl,
            keyUrl: page.keyUrl,
          },
        ]
      : []
  }),
  {
    id: 'ollama',
    name: 'Ollama',
    description: 'Run open models on your own computer.',
    provider: 'custom',
    baseUrl: 'http://127.0.0.1:11434/v1',
    noSignupNote: 'No signup page — runs on your computer.',
    dialogProviderLabel: 'Ollama (local endpoint)',
    dialogHint:
      'No signup page for Ollama. Type any key of 8 or more characters, then add the model name your Ollama server uses.',
  },
  {
    id: 'lmstudio',
    name: 'LM Studio',
    description: 'Serve local models from the LM Studio app.',
    provider: 'custom',
    baseUrl: 'http://127.0.0.1:1234/v1',
    noSignupNote: 'No signup page — runs on your computer.',
    dialogProviderLabel: 'LM Studio (local endpoint)',
    dialogHint:
      'No signup page for LM Studio. Type any key of 8 or more characters, then add the model name your LM Studio server uses.',
  },
]

export const ADD_KEY_STEPS: readonly string[] = [
  'Open the provider page from this form, then sign in or make a free account.',
  'Copy the API key the provider shows.',
  'Come back to NexusRoute and paste it in the API key field under Add a key.',
  'Pick the provider, add an owner label, then press Add to pool.',
]
