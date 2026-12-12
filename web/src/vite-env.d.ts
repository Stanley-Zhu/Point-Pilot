/// <reference types="vite/client" />

// strictImportMetaEnv drops Vite's catch-all `[key: string]: any` on import.meta.env, so reading
// a variable not declared below (a misspelled VITE_ name, say) is a compile error instead of a
// silent undefined.
interface ViteTypeOptions {
  strictImportMetaEnv: unknown
}

interface ImportMetaEnv {
  /** API base URL. Defaults to /api, which the Vite dev and preview servers proxy. */
  readonly VITE_API_URL?: string
  /** "true" renders built-in sample data with no backend. */
  readonly VITE_USE_SAMPLE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
