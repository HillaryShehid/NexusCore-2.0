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
  nvidia: {
    name: 'NVIDIA NIM',
    keyUrl: 'https://build.nvidia.com/settings/api-keys',
    keyLabel: 'Open NVIDIA API keys',
    baseUrl: 'https://integrate.api.nvidia.com/v1',
  },
  cohere: {
    name: 'Cohere',
    keyUrl: 'https://dashboard.cohere.com/api-keys',
    keyLabel: 'Open Cohere API keys',
    baseUrl: 'https://api.cohere.com/compatibility/v1',
  },
  sambanova: {
    name: 'SambaNova',
    keyUrl: 'https://cloud.sambanova.ai/apis',
    keyLabel: 'Open SambaNova API keys',
    baseUrl: 'https://api.sambanova.ai/v1',
  },
  siliconflow: {
    name: 'SiliconFlow',
    keyUrl: 'https://cloud.siliconflow.com/account/ak',
    keyLabel: 'Open SiliconFlow API keys',
    baseUrl: 'https://api.siliconflow.com/v1',
  },
  deepinfra: {
    name: 'DeepInfra',
    keyUrl: 'https://deepinfra.com/dash/keys',
    keyLabel: 'Open DeepInfra API keys',
    baseUrl: 'https://api.deepinfra.com/v1/openai',
  },
  zai: {
    name: 'Z.ai (GLM)',
    keyUrl: 'https://z.ai/manage-apikey/apikey-list',
    keyLabel: 'Open Z.ai API keys',
    baseUrl: 'https://api.z.ai/api/paas/v4',
  },
  cloudflare: {
    name: 'Cloudflare Workers AI',
    keyUrl: 'https://dash.cloudflare.com/profile/api-tokens',
    keyLabel: 'Open Cloudflare API tokens',
    baseUrl: 'https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1',
  },
  freellmapi: {
    name: 'FreeLLMAPI',
    keyUrl: 'https://freellmapi.co/',
    keyLabel: 'Open FreeLLMAPI',
    baseUrl: 'https://freellmapi.co/v1',
  },
}

const CLOUD_FREE_PROVIDERS: readonly { id: string; description: string }[] = [
  { id: 'groq', description: 'Free-tier key for fast chat models.' },
  { id: 'cerebras', description: 'Free-tier key for fast open models.' },
  { id: 'gemini', description: 'Free key from Google AI Studio.' },
  { id: 'openrouter', description: 'Free key for the free OpenRouter models.' },
  { id: 'nvidia', description: 'Free developer key for Kimi, GLM and Nemotron coding models.' },
  { id: 'cohere', description: 'Free trial key for Command models.' },
  { id: 'sambanova', description: 'Free signup credits for GLM, MiniMax and GPT-OSS.' },
  { id: 'siliconflow', description: 'Free credits and $0 open models.' },
  { id: 'deepinfra', description: 'Free signup credits for Qwen Coder and DeepSeek.' },
  { id: 'zai', description: 'Free GLM Flash coding models.' },
  { id: 'cloudflare', description: 'Free daily Workers AI allowance.' },
  { id: 'freellmapi', description: 'Self-hosted router: one key for hundreds of free models.' },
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
