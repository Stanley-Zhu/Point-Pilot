/// <reference types="vite/client" />

// Typed so a misspelled VITE_ variable is a compile error instead of a silent undefined.
interface ImportMetaEnv {
  /** API base URL. Defaults to /api, which the Vite dev and preview servers proxy. */
  readonly VITE_API_URL?: string
  /** "true" renders built-in sample data with no backend. */
  readonly VITE_USE_SAMPLE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
