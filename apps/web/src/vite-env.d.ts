/// <reference types="vite/client" />

declare module 'three-holo' {
  export * from 'three'
}

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string
  readonly VITE_API_BASE_SAME_ORIGIN?: string
  readonly VITE_EXPECTED_BACKEND_ROUTES?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
