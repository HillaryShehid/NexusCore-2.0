/// <reference types="vite/client" />

declare module 'three-holo' {
  export * from 'three'
}

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
